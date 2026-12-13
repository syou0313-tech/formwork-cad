"""開発用の読み取り記録に保存した表示用のまとめと、その根拠。"""

import asyncio
import json
import math
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from PIL import ImageDraw
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask as CloseFile

from src.api.deps import get_current_org_id, get_db, require_member_role, require_project_editable
from src.api.export import require_export_permission
from src.api.reading_v2_pilot import ReadingSummaryNotReady, _candidate, _dispatch, _latest, _project
from src.core.exceptions import AppError
from src.db.models import BackgroundTask, TaskStatus, User
from src.tasks.reading_v2_pilot_tasks import run_rerun_task, run_saved_task
from src.services.drawing_service import DrawingService
from src.services.harness_v2 import q8_view, rerun, saved_run, ui_pilot
from src.services.harness_v2.pipeline_view import spread_bundled_answers
from src.services.harness_v2.view_answers import convert_view_answers, with_answer_fields
from src.services.harness_v2.s10_questions import OPEN_QUESTION_STATES

router = APIRouter(prefix="/projects/{project_id}/reading-v2-view")
FREE_CHOICES = {"どれでもない", "どれでもない（入力する）"}


_Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
_PaperPoint = Annotated[list[float], Field(min_length=2, max_length=2)]


class AnswerFields(BaseModel):
    """入力の型ごとの欄。I6 は選んだ（直す／このままでよい）と理由、I3 の自由記入は選んだと文字（図面の原文）、
    I1 は文字（数値）、第8段の線の対は選んだと部材の番号か文字（対象外の理由）、
    第11段の手拾い（I7）は数量・単位・図番・計算式と、記録に無ければ通り・切り出し、
    第9段の小口の辺は選んだ・辺（候補の番号）・接する部材、読み直した値は候補の番号、
    第2段の複数階の高さは階ごと（階の名前と mm の文字）。
    第5段・第6段の図の上で指す問い（I2）は点_紙pt・辺_紙pt・外周_紙pt（切り出しの画素から直した紙の pt）と、
    原線（候補の番号）・周長_mm・確かめた（交点から遠い点を確かめた時の「はい」）。"""
    model_config = ConfigDict(extra="forbid")
    選んだ: _Text | None = None
    理由: _Text | None = None
    文字: _Text | None = None
    部材の番号: _Text | None = None
    数量: _Text | None = None
    単位: _Text | None = None
    図番: _Text | None = None
    計算式: _Text | None = None
    通り: _Text | None = None
    切り出し: _Text | None = None
    辺: _Text | None = None
    接する部材: _Text | None = None
    候補の番号: _Text | None = None
    階ごと: dict[Annotated[str, StringConstraints(max_length=40)], _Text] | None = Field(default=None, max_length=50)
    点_紙pt: _PaperPoint | None = None
    辺_紙pt: list[_PaperPoint] | None = Field(default=None, max_length=2)
    外周_紙pt: list[_PaperPoint] | None = Field(default=None, max_length=200)
    原線: _Text | None = None
    周長_mm: _Text | None = None
    確かめた: _Text | None = None


class Answer(BaseModel):
    """answer（一欄の文字）か fields（型ごとの欄）のどちらか一方。"""
    model_config = ConfigDict(extra="forbid")
    fingerprint: str
    revision: int = Field(ge=1)
    answer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)] | None = None
    fields: AnswerFields | None = None

    @model_validator(mode="after")
    def _one_of(self):
        if (self.answer is None) == (self.fields is None):
            raise ValueError("answer か fields のどちらか一方を指定してください")
        if self.fields is not None and not any(self.fields.model_dump(exclude_none=True).values()):
            raise ValueError("答えの欄がすべて空です")
        return self


class Connect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    drawing_id: UUID


class Version(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: str
    revision: int = Field(ge=1)


def _connection(task):
    if task is None:
        return {"status": "idle", "drawing_id": None, "message": "保存結果はまだ接続されていません"}
    status = task.status
    result = task.result or {}
    message = {
        TaskStatus.PENDING: "照合を待っています。画面を閉じても処理は続きます。",
        TaskStatus.RUNNING: (result.get("step") or "原図と保存結果を照合しています")
                            + "。大きな図面では数分以上かかることがあります。画面を閉じても処理は続きます。",
        TaskStatus.FAILED: result.get("message") or "接続できませんでした。もう一度お試しください",
        TaskStatus.COMPLETED: "保存結果を社内確認用に接続しました",
    }
    return {"status": status.value.lower(), "drawing_id": (result.get("pilot") or {}).get("drawing_id"),
            "message": message[status]}


async def _saved_drawing(db, project_id, pilot):
    drawing = await DrawingService.get_for_project(db, UUID(pilot["drawing_id"]), project_id)
    if not drawing or drawing.mime != "application/pdf" or drawing.content_sha256 != pilot["sha256"]:
        raise HTTPException(409, saved_run.WRONG_FILE)
    try:
        await asyncio.to_thread(saved_run.verify_pdf, drawing, pilot["sha256"])
    except (OSError, saved_run.Rejected) as exc:
        raise HTTPException(409, saved_run.WRONG_FILE) from exc


@router.get("/connection")
async def connection(project_id: UUID, db: AsyncSession = Depends(get_db), org_id: UUID = Depends(get_current_org_id)):
    await _project(db, project_id, org_id, saved=True)
    return _connection(await _latest(db, org_id, f"{saved_run.PREFIX}{project_id}"))


@router.post("/connect", status_code=202, dependencies=[Depends(require_project_editable)])
async def connect(project_id: UUID, body: Connect, db: AsyncSession = Depends(get_db),
                  org_id: UUID = Depends(get_current_org_id), user: User = Depends(require_member_role)):
    await _project(db, project_id, org_id, write=True, saved=True)
    name = f"{saved_run.PREFIX}{project_id}"
    task = await _latest(db, org_id, name)
    if task and task.status != TaskStatus.FAILED:
        current = _connection(task)
        if current["drawing_id"] != str(body.drawing_id):
            raise HTTPException(409, "この案件では別の原図を照合中または接続済みです")
        if task.status == TaskStatus.COMPLETED:
            await _saved_drawing(db, project_id, task.result["pilot"])
        return current
    drawing = await DrawingService.get_for_project(db, body.drawing_id, project_id)
    if not drawing:
        raise HTTPException(404, "この案件に保管した図面を選んでください")
    if drawing.mime != "application/pdf" or not drawing.content_sha256:
        raise HTTPException(422, "原図の指紋があるPDFを選んでください")
    pilot = {"drawing_id": str(drawing.id), "sha256": drawing.content_sha256}
    await _dispatch(db, org_id, name, project_id, worker=run_saved_task,
                    result={"pilot": pilot, "requested_by": str(user.id)})
    return _connection(await _latest(db, org_id, name))


async def _current(db, project_id, org_id, *, write=False):
    # 案件をロックしてから直近の読取を引く。保存結果の接続中・失敗時は柱のまとめへ戻さない。
    if ui_pilot.saved_enabled(project_id):
        await _project(db, project_id, org_id, write=write, saved=True)
        task = await _latest(db, org_id, f"{saved_run.PREFIX}{project_id}")
        if not task or task.status != TaskStatus.COMPLETED or saved_run.KEY not in task.result:
            raise ReadingSummaryNotReady("図面取込から保存結果を接続してください")
        if write:
            task = await _lock_task(db, task)
        pilot = task.result["pilot"]
        await _saved_drawing(db, project_id, pilot)
    else:
        await _project(db, project_id, org_id, write=write)
        task, pilot = await _candidate(db, org_id, project_id)
    summary = task.result.get("view_summary")
    if summary is None:
        raise ReadingSummaryNotReady("この読み取りの表示用のまとめはまだありません")
    if not pilot.get("sha256") or pilot["sha256"] != summary.get("原本の指紋"):
        raise HTTPException(409, "表示用のまとめと図面の指紋が一致しません")
    return task, pilot, summary


def _check_version(summary, fingerprint, revision):
    if summary["原本の指紋"] != fingerprint or summary["版"] != revision:
        raise HTTPException(409, "図面または確認内容が更新されました。読み直してください")


def _item(summary, key, number):
    for item in summary[key]:
        if item["番号"] == number:
            return item
    raise HTTPException(404, "選んだ番号はこのまとめにありません")


async def _drawing_bytes(db, project_id, pilot):
    drawing = await DrawingService.get_for_project(db, UUID(pilot["drawing_id"]), project_id)
    if drawing is None or drawing.mime != "application/pdf":
        raise HTTPException(409, "この案件で根拠の原図を確認できません")

    def read():
        content = DrawingService.read_bytes(drawing)
        if sha256(content).hexdigest() != pilot["sha256"]:
            raise HTTPException(409, "保管中の原図が更新されました。読み直してください")
        return content

    try:
        return await asyncio.to_thread(read)
    except OSError as exc:
        raise HTTPException(409, "保管中の原図を読めません") from exc


def _rect(box):
    if (not isinstance(box, (list, tuple)) or len(box) != 4
            or not all(type(v) in (float, int) and math.isfinite(v) for v in box)
            or box[0] >= box[2] or box[1] >= box[3]):
        raise ValueError("原図の位置が未確認です")
    return box


def _png(content, kind, item):
    place = (item.get("場所") if kind == "rows" else item.get("見せる図")) or {}
    page = place.get("頁")
    pages = PdfReader(BytesIO(content)).pages
    if type(page) is not int or not 1 <= page <= len(pages):
        raise ValueError("原図の頁が未確認です")
    pdf_page = pages[page - 1]
    width, height = float(pdf_page.mediabox.width), float(pdf_page.mediabox.height)
    if pdf_page.rotation % 180 == 90:
        width, height = height, width
    if kind == "rows":
        marks = [_rect(place.get("bbox_紙pt"))]
        box = q8_view.square(marks[0], (width, height))
        box = [box[0], box[1], min(box[2], width), min(box[3], height)]
    else:
        box = _rect(place.get("範囲_紙pt"))
        marks = [_rect(mark) for mark in place.get("印") or []]
    # 周辺を示す余白だけが紙からはみ出した時は紙端までを描く。印は切らない。
    x, y, right, bottom = max(0, box[0]), max(0, box[1]), min(width, box[2]), min(height, box[3])
    if not (x < right and y < bottom):
        raise ValueError("切り出しの範囲が紙面に収まりません")
    if not marks or any(not (x <= a < c <= right and y <= b < d <= bottom) for a, b, c, d in marks):
        raise ValueError("対象の印を切り出しの中に示せません")
    frame = q8_view.crop_frame((x, y, right, bottom), q8_view.SIDE_PX)
    image = q8_view.render_region(content, page, (x, y, right, bottom), q8_view.SIDE_PX)
    sx, sy = image.width / (right - x), image.height / (bottom - y)
    pen = ImageDraw.Draw(image)
    for a, b, c, d in marks:
        pen.rectangle(((a - x) * sx, (b - y) * sy,
                       min(image.width - 1, (c - x) * sx), min(image.height - 1, (d - y) * sy)),
                      outline="red", width=q8_view.FRAME_WIDTH_PX)
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue(), frame


def _display(task, pilot, summary):
    shown = with_answer_fields(summary)
    if saved_run.KEY in task.result:
        return {**shown, "原図": {"図面の番号": pilot["drawing_id"], "ファイル名": pilot["filename"]},
                "社内帳票": saved_run.availability(task.result)}
    return shown


@router.get("/report/{format}")
async def report(project_id: UUID, format: Literal["xlsx", "pdf"], fingerprint: str, revision: int,
                 db: AsyncSession = Depends(get_db), org_id: UUID = Depends(get_current_org_id),
                 _user: User = Depends(require_export_permission)):
    if not ui_pilot.saved_enabled(project_id):
        raise HTTPException(404, "この案件では社内帳票を取得できません")
    task, _, _ = await _current(db, project_id, org_id)
    task = await _lock_task(db, task)
    _check_version(task.result["view_summary"], fingerprint, revision)
    if not saved_run.availability(task.result)["取得可能"]:
        raise HTTPException(409, saved_run.PENDING)
    try:
        stream = await asyncio.to_thread(saved_run.open_report, task.result, task.id, format)
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(409, saved_run.INVALID) from exc

    def chunks():
        with stream:
            while block := stream.read(256 * 1024):
                yield block

    return StreamingResponse(
        chunks(), media_type=("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                              if format == "xlsx" else "application/pdf"),
        headers={"Content-Disposition": f'attachment; filename="reading-v2-internal-{revision}.{format}"',
                 "Cache-Control": "private, no-store"}, background=CloseFile(stream.close),
    )


@router.get("")
async def get_summary(project_id: UUID, db: AsyncSession = Depends(get_db),
                      org_id: UUID = Depends(get_current_org_id)):
    task, pilot, summary = await _current(db, project_id, org_id)
    # 数値・手拾い・線の対の行き先の問いには、画面の欄（単位・候補・要る欄）を付けて返す。保存した記録は変えない。
    return _display(task, pilot, summary)


@router.get("/{kind}/{number}/crop")
async def get_crop(project_id: UUID, kind: Literal["rows", "questions"], number: str,
                   fingerprint: str, revision: int, db: AsyncSession = Depends(get_db),
                   org_id: UUID = Depends(get_current_org_id)):
    _, pilot, summary = await _current(db, project_id, org_id)
    _check_version(summary, fingerprint, revision)
    item = _item(summary, "行" if kind == "rows" else "問い", number)
    content = await _drawing_bytes(db, project_id, pilot)
    try:
        image, frame = await asyncio.to_thread(_png, content, kind, item)
    except (ValueError, PdfReadError, OSError) as exc:
        raise HTTPException(422, "原図の頁・範囲・印を確認できません") from exc
    # 画面が図の上で指した画素を紙の pt に直す材料（q8_view.crop_frame と同じ式）。
    return Response(image, media_type="image/png", headers={
        "Cache-Control": "private, no-store", "X-Crop-Frame": json.dumps(frame),
        "Access-Control-Expose-Headers": "X-Crop-Frame"})


def _given(question, body):
    """画面の答えを、保存する「入力」の欄にする。fields はそのまま、一欄の文字は型に合わせて欄に置く。"""
    if body.fields is not None:
        return {key: value for key, value in body.fields.model_dump(exclude_none=True).items() if value}
    if question.get("入力の型") != "I3":
        return {"文字": body.answer}
    choices = question.get("候補") or []
    if body.answer in FREE_CHOICES:
        raise HTTPException(422, "候補を選ぶか、自由記入の内容を入力してください")
    if body.answer in choices:
        return {"選んだ": body.answer}
    free = [c for c in choices if isinstance(c, str) and c in FREE_CHOICES]
    # 以前の画面は自由記入の文だけを送る。候補に無い文は「どれでもない」と原文の組として変換に渡す。
    return {"選んだ": free[0], "文字": body.answer} if free else {"選んだ": body.answer}


def _answer_targets(question):
    # 代表への答えは、流し直すときに束の各番号へも配る。
    return 1 + len(question.get("束ねた問い") or ())


def _closed_roots(questions, question):
    """共通回答を別々に表示した親は、非表示の子を含めて最後の回答がそろった時だけ閉じる。"""
    closed = _answer_targets(question)
    if parts := question.get("分けた問いの内訳"):
        answered = Counter()
        for previous in questions:
            if previous["状態"] == "回答済み":
                for part in previous.get("分けた問いの内訳", ()):
                    answered[part["親"]] += part["この回答で受け持つ数"]
        for part in parts:
            n = part["この回答で受け持つ数"]
            closed -= n
            if answered[part["親"]] + n == part["全体"]:
                closed += 1
    return closed


def _counts_after_answer(summary, question):
    """一覧は回答済みも残す。上限・後回し・上流待ちで載らない問いは、流し直すまで元の数を保つ。"""
    counts = dict(summary["数"])
    # 第10段ですでに共通回答にした問いは、回答待ちでは1件、個別の集計では複数件。
    counts["開いている問い"] = max(0, counts["開いている問い"] - _closed_roots(summary["問い"], question))
    split = dict(counts.get("絞り方") or {})
    represented = question.get("受け持つ問いの件数", _answer_targets(question))
    listed = split.get("一覧の問いが受け持つ問い")
    if listed is not None:
        remaining = [q for q in summary["問い"] if q["状態"] in OPEN_QUESTION_STATES]
        known = sum(q.get("受け持つ問いの件数", _answer_targets(q)) for q in remaining)
        if known != listed:
            # 旧形式では複数の共通回答が受け持つ内訳を復元できない。推定した残数を表示しない。
            for key in ("今答えられる問い", "束ねる前の開いている問い", "今答えられる段ごとの件数",
                        "今答えられる問いの段・型・状態ごとの件数"):
                counts.pop(key, None)
            counts["絞り方"] = {k: v for k, v in split.items() if k not in ("今答えられる問い", "一覧の問いが受け持つ問い")}
            return counts

    def subtract(values, key):
        if key in values:
            values[key] = max(0, values[key] - represented)

    subtract(counts, "今答えられる問い")
    subtract(counts, "束ねる前の開いている問い")
    if split:
        subtract(split, "今答えられる問い")
        subtract(split, "一覧の問いが受け持つ問い")
        counts["絞り方"] = split
    if "今答えられる段ごとの件数" in counts:
        stages = dict(counts["今答えられる段ごとの件数"])
        subtract(stages, question["段"])
        counts["今答えられる段ごとの件数"] = stages
    forms = "今答えられる問いの段・型・状態ごとの件数"
    if forms in counts:
        counts[forms] = [dict(row) for row in counts[forms]]
        for row in counts[forms]:
            if (row["段"] == question["段"] and row["入力の型"] == (question.get("入力の型") or "不明")
                    and row["状態"] == question["状態"]):
                subtract(row, "件数")
    return counts


@router.post("/questions/{number}/answer", dependencies=[Depends(require_project_editable)])
async def save_answer(project_id: UUID, number: str, body: Answer, db: AsyncSession = Depends(get_db),
                      org_id: UUID = Depends(get_current_org_id), user: User = Depends(require_member_role)):
    task, pilot, summary = await _current(db, project_id, org_id, write=True)
    _check_version(summary, body.fingerprint, body.revision)
    question = _item(summary, "問い", number)
    if question["状態"] not in OPEN_QUESTION_STATES:
        raise HTTPException(409, "この問いは回答待ちではありません")
    if rerun.is_running(task.result):
        raise HTTPException(409, "流し直し中は答えを保存できません。終わってからお試しください")
    if question.get("宛て") == "管理":
        # 門で止まった段の判断などは管理者宛て。画面の保存で閉じると、門が止まったまま開いた問いが消える。
        raise HTTPException(403, "この問いは管理者宛てです。管理者の確認を待ってください")
    given = _given(question, body)
    # 一欄の文字（I1 など）は文字列のまま、欄で受けた答えは欄の辞書のまま変換する。流し直しも同じ形で渡す。
    single = body.answer is not None and given == {"文字": body.answer}
    raw = body.answer if single else given
    existing = None
    if saved_run.KEY in task.result:
        try:
            existing = await asyncio.to_thread(saved_run.original_answers, task.result, task.id)
        except (OSError, ValueError, KeyError) as exc:
            raise HTTPException(409, saved_run.INVALID) from exc
    # 保存する入力と通しへ渡す答えを同じ変換で作る。直せない形は保存せず、理由を返して問いを開いたままにする。
    try:
        converted = convert_view_answers(summary, {number: raw}, existing_answers=existing)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if converted["直せなかった答え"]:
        raise HTTPException(422, converted["直せなかった答え"][0]["理由"])
    if existing and question.get("束ねた問い"):
        # 代表だけでなく、流し直しで同じ答えが配られる番号も保存前に確かめる。
        _, conflicts = spread_bundled_answers({"問い": [question]}, converted["答え"])
        if conflicts:
            raise HTTPException(422, "まとめて回答する問いに、内容の異なる既存の答えがあります")
    if saved_run.KEY not in task.result:
        await _drawing_bytes(db, project_id, pilot)
    shown = body.answer if body.answer is not None else given
    answered = {**question, "状態": "回答済み", "答え": shown}
    questions = [answered if q is question else q for q in summary["問い"]]
    updated = {**summary, "版": body.revision + 1, "問い": questions,
               "数": _counts_after_answer(summary, question)}
    # 再計算の入力用。人の答えをどの原本・版のどの問いで得たかを保持する。
    entry = {"番号": number, "原本の指紋": body.fingerprint, "版": body.revision,
             "答えた人": str(user.id), "時刻": datetime.now(timezone.utc).isoformat(),
             "入力": given, "入力の形": "一欄" if single else "欄", "通しの答え": converted["答え"][number]}
    task.result = {**task.result, "view_summary": updated, "view_answers": [*task.result.get("view_answers", []), entry]}
    await db.commit()
    return _display(task, pilot, updated)


async def _lock_task(db, task):
    locked = await db.scalar(select(BackgroundTask).where(BackgroundTask.id == task.id)
                             .with_for_update().execution_options(populate_existing=True))
    if locked is None:
        raise HTTPException(409, "読取の記録を確認できません。読み直してください")
    return locked


def _rerun_body(task):
    # 流し直しの元が消えた・書かれていない時も、押す前に理由を画面へ出す。
    state = rerun.state_of(task.result)
    # 中断後に再試行できる時は画面の待機も解除する。保存中の回・回答には触れない。
    if state["状態"] == rerun.RUNNING and not rerun.is_running(task.result):
        state = {**state, "状態": rerun.FAILED,
                 "理由": "待機時間を過ぎても完了を確認できませんでした。保存した回答でもう一度流し直せます"}
    return {"流し直し": state, "流し直しの元": rerun.source_status(task.result)}


@router.get("/rerun")
async def get_rerun(project_id: UUID, db: AsyncSession = Depends(get_db),
                    org_id: UUID = Depends(get_current_org_id)):
    task, _, _ = await _current(db, project_id, org_id)
    return _rerun_body(task)


@router.post("/rerun", status_code=202, dependencies=[Depends(require_project_editable)])
async def start_rerun(project_id: UUID, body: Version | None = None, db: AsyncSession = Depends(get_db),
                      org_id: UUID = Depends(get_current_org_id), user: User = Depends(require_member_role)):
    # 案件の行ロックの中で状態を見て書くので、同じ案件で流し直しが二重に始まらない。
    task, pilot, summary = await _current(db, project_id, org_id, write=True)
    # 読取の記録の行も鍵を取って読み直す（付ける命令が同時に書いた流し直しの元を、古い辞書で消さない）。
    if saved_run.KEY in task.result:
        if body is None:
            raise HTTPException(422, "原図の指紋と確認中の版を指定してください")
        _check_version(summary, body.fingerprint, body.revision)
    else:
        task = await _lock_task(db, task)
        summary = task.result.get("view_summary") or summary
    if rerun.is_running(task.result):
        raise AppError("この案件は流し直し中です", code="READING_RERUN_REFUSED",
                       status_code=409, details=_rerun_body(task))
    try:
        # 再生元の段の記録（大きい物は数百 MB）から答える相手を読むので、別の糸で確かめる。
        if saved_run.KEY in task.result:
            try:
                await asyncio.to_thread(saved_run.check_inputs, task.result, task.id)
            except (OSError, ValueError, KeyError) as exc:
                raise HTTPException(409, saved_run.INVALID) from exc
        _, converted, _ = await asyncio.to_thread(rerun.prepare, task.result, summary)
    except rerun.Refused as refused:
        raise AppError(refused.reason, code="READING_RERUN_REFUSED",
                       status_code=refused.status, details=refused.extra) from refused
    state = rerun.start_state(converted)
    task.result = {**task.result, rerun.KEY: {**state, "始めた人": str(user.id)}}
    await db.commit()
    try:
        run_rerun_task.apply_async(args=(str(task.id), str(project_id), state["回"]))
    except Exception as exc:
        failed = {**state, "状態": rerun.FAILED, "終えた時刻": rerun.now_text(),
                  "理由": "流し直しを開始できませんでした。時間をおいてもう一度お試しください"}
        task = await _lock_task(db, task)
        if not rerun.owns(task.result, state["回"]) or rerun.state_of(task.result).get("処理を始めた時刻"):
            return _rerun_body(task)
        task.result = {**task.result, rerun.KEY: failed}
        await db.commit()
        raise HTTPException(503, failed["理由"]) from exc
    return _rerun_body(task)
