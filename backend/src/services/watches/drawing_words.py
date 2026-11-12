"""図面の文字の手がかり（計画の追記 9 の段 2・2026-11-12）。

頁の文字の全文は残していない（取込は読んだら捨てる）。見張りが「階段・パラペット・設備基礎・EV・デッキ…」が
図面に描かれているかを判断できるように、図面を保管した時（と、画面の「図面の文字を読む」）に、頁ごとの
手がかりの言葉の有無・図名・階の高さの注記だけを、案件の設定の保護するキー drawing_words に残す（小さく保つ）。
- AI を使わない（PDF の文字の層だけ・費用 0）。文字の層の無い頁（画像の図面）は「読めない頁」として残す
- 図面ごとに中身の指紋（sha256）を持つ。図面が差し替わったら古い記録は使わない（見張りは「未読」として扱う）
- 全文・座標は残さない。残すのは、手がかりの種類の名前・図名（図枠の欄）・「2FL=1FL+5,000」の注記
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import re
import unicodedata
from typing import Any

SETTING_WORDS = "drawing_words"
WORDS_VERSION = 1
TASK_NAME_PREFIX = "watch-words-"
MAX_TITLE = 40
MAX_LEVELS = 30
STUCK_MINUTES = 15


@dataclass(frozen=True)
class Cue:
    """手がかりの言葉の種類"""
    key: str
    label: str
    pattern: re.Pattern


# 文字は NFKC にそろえてから探す（全角の「ＥＶ」も EV になる）。EV は英字に挟まれたもの（ELEVATION など）を除く
CUES: tuple[Cue, ...] = (
    Cue("stairs", "階段", re.compile(r"階段")),
    Cue("parapet", "パラペット", re.compile(r"パラペット")),
    Cue("upstand", "立上り", re.compile(r"立ち?上が?り")),
    Cue("elevator", "エレベーター", re.compile(r"(?<![A-Za-z])E\.?V(?![A-Za-z])|エレベータ|昇降機")),
    Cue("equipment_base", "設備基礎", re.compile(r"(?:設備|機械|機器|架台)基礎")),
    Cue("deck", "デッキ", re.compile(r"デッキ")),
    Cue("insulation_form", "断熱兼用型枠", re.compile(r"断熱.{0,6}型枠|型枠.{0,6}断熱|打込.{0,3}断熱|ピットワーク")),
    Cue("exposed", "打放", re.compile(r"(?<!化粧)打ち?放し?")),
    Cue("decorative", "化粧打放", re.compile(r"化粧打ち?放")),
    Cue("box_out", "箱抜", re.compile(r"箱抜")),
    Cue("slit", "構造スリット", re.compile(r"スリット")),
)
CUE_LABELS = {cue.key: cue.label for cue in CUES}


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def page_record(words: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """1 頁の手がかり。文字の層が無い頁は None（読めない頁）"""
    from src.services.drawing_text_reading import _lines, _tokens, level_notes, page_title

    if not words:
        return None
    lines = [_norm(line).replace(" ", "") for line in _lines(_tokens(words))]
    text = "\n".join(lines)
    cues = [cue.key for cue in CUES if cue.pattern.search(text)]
    title = page_title(words)
    levels = {label: note for label, (_lower, _offset, note) in level_notes(words).items()}
    record: dict[str, Any] = {}
    if cues:
        record["cues"] = cues
    if title:
        record["title"] = _norm(title)[:MAX_TITLE]
    if levels:
        record["levels"] = dict(list(levels.items())[:MAX_LEVELS])
    return record


def read_drawing(content: bytes, page_count: int) -> dict[str, Any]:
    """図面の全頁を読み、記録を作る（同期・処理担当の中で呼ぶ）"""
    from src.services.import_pipeline_service import ImportPipelineService

    pages: dict[str, Any] = {}
    unreadable: list[int] = []
    for page in range(1, int(page_count) + 1):
        words = ImportPipelineService._extract_pdf_text_evidence(content, page, True)
        record = page_record(words)
        if record is None:
            unreadable.append(page)
        elif record:
            pages[str(page)] = record
    return {"pages": pages, "unreadable": unreadable}


def saved_words(settings: dict | None) -> dict[str, dict]:
    raw = (settings or {}).get(SETTING_WORDS)
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(raw, dict) else {}


def current_records(drawings: list[dict], settings: dict | None) -> tuple[dict[str, dict], list[dict], list[dict]]:
    """図面ごとの今の記録（中身の指紋が今の図面と同じもの）・未読の図面・読めなかった図面"""
    saved = saved_words(settings)
    current, unread, failed = {}, [], []
    for drawing in drawings:
        record = saved.get(str(drawing["id"]))
        if not record or record.get("version") != WORDS_VERSION or (
                drawing.get("content_sha256") and record.get("sha256") != drawing.get("content_sha256")):
            unread.append(drawing)
        elif record.get("error"):
            failed.append({**drawing, "error": record["error"]})
        else:
            current[str(drawing["id"])] = record
    return current, unread, failed


def cue_pages(records: dict[str, dict], drawings: list[dict]) -> dict[str, list[tuple[str, int]]]:
    """手がかりの種類 → [(図面の名前, 頁)]"""
    names = {str(d["id"]): str(d.get("filename") or "") for d in drawings}
    found: dict[str, list[tuple[str, int]]] = {}
    for drawing_id, record in records.items():
        for page, entry in (record.get("pages") or {}).items():
            for key in entry.get("cues") or []:
                found.setdefault(key, []).append((names.get(drawing_id, ""), int(page)))
    return {k: sorted(v, key=lambda item: (item[0], item[1])) for k, v in found.items()}


def pages_text(places: list[tuple[str, int]], limit: int = 4) -> str:
    """「図面 A の 3・5 頁ほか 2 か所」"""
    shown = places[:limit]
    by_name: dict[str, list[int]] = {}
    for name, page in shown:
        by_name.setdefault(name, []).append(page)
    text = "・".join(f"{name or '図面'} の {'・'.join(str(p) for p in pages)} 頁" for name, pages in by_name.items())
    return text + (f" ほか {len(places) - limit} か所" if len(places) > limit else "")


async def record_drawing(db, project_id, drawing_id, sha256: str | None, record: dict[str, Any]) -> None:
    """図面 1 件の記録を案件の設定に残す（行の鍵を取って読み直す。消えた図面の記録は片付ける）"""
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from src.db.models import Drawing, Project

    project = (await db.execute(select(Project).where(Project.id == project_id).with_for_update()
                                .execution_options(populate_existing=True))).scalar_one()
    existing = {str(row) for row in (await db.execute(
        select(Drawing.id).where(Drawing.project_id == project_id))).scalars().all()}
    settings = dict(project.settings or {})
    saved = {k: v for k, v in saved_words(settings).items() if k in existing}
    saved[str(drawing_id)] = {"version": WORDS_VERSION, "sha256": sha256,
                              "read_at": datetime.now(timezone.utc).isoformat(), **record}
    settings[SETTING_WORDS] = saved
    project.settings = settings
    flag_modified(project, "settings")
    await db.flush()


async def start_reading(db, project_id, organization_id, drawing_ids: list[str] | None = None):
    """図面の文字を読む処理を処理担当へ頼む（同じ案件の処理が待ち・実行中なら、それを返す）。

    戻り値は (処理の行, 新しく頼んだか)。頼めなかった時は例外（呼び出し側で扱う）
    """
    import uuid
    from datetime import timedelta

    from sqlalchemy import select

    from src.db.models import BackgroundTask, TaskStatus

    name = f"{TASK_NAME_PREFIX}{project_id}"
    # 待ち・実行中の処理があれば、それを返す（同じ図面を 2 回読まない）。処理担当が落ちて動かなくなった行（15 分
    # 進まない）は待たない
    fresh = datetime.now(timezone.utc) - timedelta(minutes=STUCK_MINUTES)
    running = (await db.execute(
        select(BackgroundTask).where(BackgroundTask.name == name)
        .where(BackgroundTask.organization_id == organization_id)
        .where(BackgroundTask.status.in_([TaskStatus.PENDING, TaskStatus.RUNNING]))
        .where(BackgroundTask.updated_at >= fresh)
        .order_by(BackgroundTask.created_at.desc()).limit(1))).scalar_one_or_none()
    if running is not None and not drawing_ids:
        return running, False
    celery_task_id = str(uuid.uuid4())
    task = BackgroundTask(organization_id=organization_id, name=name, status=TaskStatus.PENDING,
                          result={"progress": 0, "message": "図面の文字を読む順番を待っています",
                                  "celery_task_id": celery_task_id})
    db.add(task)
    await db.commit()
    await db.refresh(task)
    try:
        from src.tasks.watch_tasks import read_drawing_words_task

        read_drawing_words_task.apply_async(args=(str(project_id), str(task.id), drawing_ids or None),
                                            task_id=celery_task_id)
    except Exception:
        # 頼めなかった行を「待ち」のまま残さない（次に押した時に、動かない行を返さない）。頼めなかった行は
        # 処理担当に届いていないので、この行を書き換えるのはここだけ
        task.status = TaskStatus.FAILED
        task.error = "処理担当へ頼めませんでした"
        task.result = {"progress": 0, "status": "failed", "message": "図面の文字を読む処理を頼めませんでした"}
        await db.commit()
        raise
    return task, True
