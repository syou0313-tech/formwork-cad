"""工区の図を AI が読み、工区の決めごとの「仮」の行を書く（板 T-K0 の (2)・決定 24・判断表 ER-SRC-25・2026-11-29）

型枠の業者が 2 社入る現場では、受領資料に「工区わけの説明」「施工範囲図」のような図が付く（手書きの赤線だけで文字の
層が無いことが多い）。人の積算士は最初にこの図を見て、境の線がどの通り芯の上か・どちらが何工区かを決めてから拾う。

ここは取込の最初に、その図を見つけて画像で読み、案件の現場の決めごと（`estimating_conventions`・鍵 `work_zone`）に
**人の答えの無い行**（decided_by が空＝仮）を書く所。行があると、質問の一覧の段 1 の先頭に「拾うのはどちらですか」が
出る（`work_zones.question_state`・`question_list._zone_rows`）。拾う工区は契約の事実なので AI は決めず、いつも
「両方」で書く（数量は人が選ぶまで変わらない）。

  - 見つけ方: 資料の名前（ファイル名）に工区・施工範囲・施工区分・拾い範囲・担当範囲の言葉がある図面（`is_zone_document`）。
  - 読み方: 頁ごとに 1 回の要求。案件の通り芯の名前（分かっていれば）を渡し、境の線の通り芯と、それぞれの工区の側に
    ある通り芯の名前を答えさせる（`WorkZoneReader`）。通り芯の名前は案件の通り芯の書き方に寄せ、向き（X か Y）は
    案件の通り芯の表から決める（`interpret`）。
  - まとめ方: 頁ごとの読みのうち一番多い読みを仮に置き、ほかの読みは候補として残す（`combine`）。
  - 人が答えた行（decided_by あり）は書き換えない。同じ図面（中身の指紋）を読み直さない（案件の設定
    `work_zone_reading` に読んだ図面と結果を残す。読めなかった時も理由つきで残す＝黙って捨てない）。
  - 読めない・食い違う所は、行の値を壊れたまま書く（`parse_spec` が理由を返す＝質問の一覧が「決め直してください」を
    出す）。工区の図が見つからない現場では何もしない（聞かない）。
"""
from __future__ import annotations

import asyncio
import re
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from src.services import work_zones as zones

SETTING_KEY = "work_zone_reading"
READER_VERSION = "work-zone-figure-1"
MAX_PAGES = 8                    # 1 つの資料で読む頁の上限（工区わけの説明は数頁。多い資料は先頭から）
_DOCUMENT_RE = re.compile(r"工区|施工範囲|施工区分|拾い範囲|担当範囲")

SYSTEM_PROMPT = (
    "あなたは型枠工事の積算士です。型枠を拾う前に、この現場の工区（施工の範囲）を決めるために図を読みます。"
    "図は工区わけの説明・施工範囲図のような図で、伏図や軸組図に工区の境の線（赤や太い線・手書きの線のことが多い）と"
    "工区の名前（A工区・B工区など）が描かれています。"
    "答えは図に描かれていることだけにし、推測で埋めないでください。読めない所は空の文字にしてください。")

USER_TASK = (
    "この頁について答えてください。\n"
    "1. is_zone_figure: 工区の境の線と工区の名前が描かれた図なら true。\n"
    "2. boundary_grid: 境の線が重なっている（または一番近い）通り芯の名前。図の通り芯の記号（丸の中の文字）のとおりに書く。\n"
    "3. boundary_axis: 境の通り芯が縦の線（左右に並ぶ通り芯の 1 本）なら \"vertical\"、横の線なら \"horizontal\"、"
    "分からなければ \"unknown\"。\n"
    "4. zones: 境の両側の工区を 2 つ。name は工区の名前（図のとおり・例 A）、toward は境のその工区の側にあって境に"
    "一番近い、境と平行な通り芯の名前。\n"
    "5. evidence: どこを見てそう読んだか（境の線の色・位置・工区の名前の文字の位置）を短く。\n"
    "6. on_line_members: 境の線の上の柱・梁の扱いが図に書いてあれば、その文。無ければ空。\n")

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "is_zone_figure": {"type": "boolean"},
        "boundary_grid": {"type": "string"},
        "boundary_axis": {"type": "string", "enum": ["vertical", "horizontal", "unknown"]},
        "zones": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"}, "toward": {"type": "string"}}, "required": ["name", "toward"]}},
        "evidence": {"type": "string"},
        "on_line_members": {"type": "string"},
    },
    "required": ["is_zone_figure", "boundary_grid", "boundary_axis", "zones", "evidence"],
}


def is_zone_document(filename: str | None) -> bool:
    """資料の名前が工区・施工範囲の図か（全角・半角を寄せて見る）"""
    return bool(filename) and _DOCUMENT_RE.search(unicodedata.normalize("NFKC", filename)) is not None


def _key(name: str) -> str:
    """通り芯の名前を比べる形（全角・半角・大小・空白・丸囲みの記号を寄せる）"""
    return re.sub(r"[\s　()（）○◯]", "", unicodedata.normalize("NFKC", name or "")).upper()


def _zone_name(name: str) -> str:
    """工区の名前（「Ａ工区」→「A」。名前に工区以外の文字が無ければ工区を外す）"""
    value = re.sub(r"\s", "", unicodedata.normalize("NFKC", name or ""))
    stripped = value[:-2] if value.endswith("工区") and len(value) > 2 else value
    return stripped


def grid_names(lines: Mapping[str, Mapping[str, float]]) -> dict[str, list[str]]:
    """案件の通り芯の名前（{"X": [...], "Y": [...]}・`grid_positions.project_lines` の形から）"""
    return {axis: sorted((lines.get(axis) or {}).keys()) for axis in zones.AXES}


def _match(name: str, names: Mapping[str, list[str]]) -> tuple[str | None, str | None]:
    """読んだ名前を案件の通り芯に寄せる。(案件の書き方の名前, 向き)。当たらなければ (None, None)"""
    key = _key(name)
    hits = [(axis, grid) for axis in zones.AXES for grid in names.get(axis) or [] if _key(grid) == key]
    if len({axis for axis, _ in hits}) == 1:
        return hits[0][1], hits[0][0]
    return None, None


def interpret(answer: Mapping[str, Any], names: Mapping[str, list[str]]) -> dict[str, Any]:
    """1 頁の AI の答えを、工区の決めごとの値（`work_zones.parse_spec` が読む形）と理由にする。

    戻り値: {"zone_figure": bool, "value": dict | None, "reasons": [...], "evidence": str, "on_line": str}
    value は工区の図だった時だけ作る（読めない所は空のまま＝parse_spec が理由を返す）"""
    out: dict[str, Any] = {"zone_figure": answer.get("is_zone_figure") is True, "value": None, "reasons": [],
                           "evidence": str(answer.get("evidence") or "")[:300],
                           "on_line": str(answer.get("on_line_members") or "")[:300]}
    if not out["zone_figure"]:
        out["reasons"].append("工区の境の線が描かれた図ではない（AI の答え）")
        return out
    read_grid = str(answer.get("boundary_grid") or "").strip()
    grid, axis = _match(read_grid, names) if read_grid else (None, None)
    if read_grid and grid is None:
        grid = unicodedata.normalize("NFKC", read_grid).replace(" ", "")
        out["reasons"].append(f"境の通り芯 {grid} が、この案件で読めた通り芯に見当たりません")
    if axis is None:
        # 通り芯の表で決まらない時だけ、AI の答えの縦横を使う（縦の線＝x 座標が一定＝X 通り。図の向きが座標と
        # 同じとみた仮の読み）
        axis = {"vertical": "X", "horizontal": "Y"}.get(str(answer.get("boundary_axis") or ""))
        if axis is not None:
            out["reasons"].append("境の向きは図の縦横から仮に決めた（通り芯の表で確かめていない）")
        else:
            out["reasons"].append("境の通り芯の向き（X か Y）が決まりません")
    sides = []
    for zone in (answer.get("zones") or [])[:2]:
        if not isinstance(zone, Mapping):
            continue
        name = _zone_name(str(zone.get("name") or ""))
        toward_read = str(zone.get("toward") or "").strip()
        toward, toward_axis = _match(toward_read, names) if toward_read else (None, None)
        if toward is None and toward_read:
            toward = unicodedata.normalize("NFKC", toward_read).replace(" ", "")
            out["reasons"].append(f"工区の側の通り芯 {toward} が、この案件で読めた通り芯に見当たりません")
        elif toward_axis is not None and axis is not None and toward_axis != axis:
            out["reasons"].append(f"工区の側の通り芯 {toward} が、境 {grid} と同じ向きの通り芯ではありません")
        sides.append({"name": name, "toward": toward or ""})
    if len(sides) != 2:
        out["reasons"].append("境の両側の工区を 2 つ読めませんでした")
    out["value"] = {"axis": axis, "grid": grid or "", "zones": sides,
                    "selected": zones.SELECT_BOTH, "straddle": zones.STRADDLE_PRORATE}
    return out


def _signature(value: Mapping[str, Any] | None) -> tuple | None:
    if not value:
        return None
    return (value.get("axis"), value.get("grid"),
            tuple(sorted((z.get("name"), z.get("toward")) for z in value.get("zones") or [])))


def combine(pages: Iterable[Mapping[str, Any]]) -> dict[str, Any] | None:
    """頁ごとの読み（{"page", "zone_figure", "value", "reasons", ...}）から仮の 1 つを選ぶ。

    工区の図と答えた頁のうち、決めごとの値が一番多く一致した読みを選ぶ（同数なら頁の若い方）。parse_spec で読める
    読みを、読めない読みより先にする。工区の図が 1 頁も無ければ None（行を書かない）"""
    found = [p for p in pages if p.get("zone_figure") and p.get("value") is not None]
    if not found:
        return None
    counts = Counter(_signature(p["value"]) for p in found)

    def rank(page: Mapping[str, Any]):
        valid = zones.parse_spec(page["value"])[0] is not None
        return (not valid, -counts[_signature(page["value"])], page.get("page") or 0)

    chosen = sorted(found, key=rank)[0]
    others = []
    for page in found:
        signature = _signature(page["value"])
        if signature != _signature(chosen["value"]) and all(_signature(o["value"]) != signature for o in others):
            others.append({"page": page.get("page"), "value": page["value"]})
    agree = [p.get("page") for p in found if _signature(p["value"]) == _signature(chosen["value"])]
    return {"chosen": chosen, "agree_pages": agree, "candidates": others}


class WorkZoneReader:
    """工区の図の 1 頁を 1 回の要求で読む読取担当。service は analyze_with_prompt を持つ物（`AnthropicService`。
    費用の上限の番は呼び出し側が付ける）。軽い方のモデルが既定"""

    def __init__(self, service: Any, use_pro: bool = False):
        self.service = service
        self.use_pro = use_pro
        self.requests: list[dict[str, Any]] = []

    async def __call__(self, *, image: bytes, mime_type: str, page: int,
                       names: Mapping[str, list[str]]) -> dict[str, Any]:
        from src.services.reading import knowledge

        known = "・".join(n for axis in zones.AXES for n in names.get(axis) or [])
        hint = (f"この案件で読めた通り芯の名前: {known}（この中から選べる時は、この書き方で答える）\n" if known
                else "この案件の通り芯はまだ読めていません（図の通り芯の記号のとおりに答える）\n")
        self.requests.append({"page": page, "known_grids": bool(known), "version": READER_VERSION})
        answer = await self.service.analyze_with_prompt(
            image_data=image, system_prompt=SYSTEM_PROMPT + knowledge.prompt_block(),
            user_prompt=hint + USER_TASK, use_pro=self.use_pro, response_schema=RESPONSE_SCHEMA,
            mime_type=mime_type)
        if not isinstance(answer, dict) or answer.get("success") is False:
            code = answer.get("error_code") if isinstance(answer, dict) else None
            raise RuntimeError(f"AI の読取に失敗した（{code or '形の違う答え'}）")
        return answer


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def read_document(content: bytes, reader, names: Mapping[str, list[str]],
                        page_count: int, spend=None, ensure_active=None) -> list[dict[str, Any]]:
    """1 つの資料の頁（先頭から MAX_PAGES まで）を読み、頁ごとの読みを返す。読めなかった頁は理由つき。
    費用の上限で要求を止めた頁は error に上限の符号を残し、そこで読むのをやめる（AnthropicService は上限を失敗の
    答えに変えて返すので、読取担当の例外でなく費用の番の page_failure で見分ける）"""
    from src.services.drawing_preprocess_service import DrawingPreprocessService

    pages: list[dict[str, Any]] = []
    for page in range(1, min(int(page_count or 1), MAX_PAGES) + 1):
        if ensure_active is not None:
            await ensure_active()
        if spend is not None:
            spend.start_page(page)
        try:
            image, mime, _ = await asyncio.to_thread(DrawingPreprocessService.prepare_image, content, page=page,
                                                     validated_page_count=page_count)
            answer = await reader(image=image, mime_type=mime, page=page, names=names)
        except Exception as exc:  # noqa: BLE001 — 1 頁が読めなくても次の頁を読む（理由は残す）
            if type(exc).__name__ == "TaskInactiveError":
                raise
            answer, failure = None, exc
        stopped = spend.page_failure() if spend is not None else None
        if stopped is not None:
            pages.append({"page": page, "zone_figure": False, "value": None,
                          "reasons": [stopped["error"]], "error": stopped["error_code"]})
            break
        if answer is None:
            pages.append({"page": page, "zone_figure": False, "value": None,
                          "reasons": [f"頁を読めませんでした（{type(failure).__name__}）"], "error": "read_failed"})
        else:
            pages.append({"page": page, **interpret(answer, names)})
    return pages


def _settled(entry: Mapping[str, Any], names_known: bool) -> bool:
    """読み直さなくてよい記録か: 読み終えた（AI が対応していた・読めた頁が 1 つ以上・費用の上限で止まっていない）、
    かつ通り芯の名前を渡して読んだか、今も案件の通り芯が無い（最初の取込で通り芯の表が無いまま読んだ図面は、
    通り芯が読めた後の取込で 1 回だけ読み直し、名前を案件の書き方に寄せる）"""
    pages = [p for p in entry.get("pages") or [] if isinstance(p, Mapping)]
    return (entry.get("status") == "read" and any(not p.get("error") for p in pages)
            and not any(p.get("error") not in (None, "read_failed") for p in pages)
            and (bool(entry.get("names_known")) or not names_known))


async def read_for_import(db, project_id, ai_service, spend=None, progress=None) -> dict[str, Any] | None:
    """取込の最初の工区の読み。案件の図面のうち工区の図で、まだ読んでいない物（中身の指紋で見る）を読み、
    人の答えの無い工区の決めごとの行を書く。工区の図が無い・人が答えた・読み済みなら AI を呼ばない。

    AI を待つ間は取引を閉じる。書く前に、行と案件を DB から読み直して鍵をかけ（処理担当のセッションは確定の後も
    古い値を持つので populate_existing）、待つ間に人が答えていたら書き換えない。

    戻り値: 読んだ時は記録（案件の設定 work_zone_reading と同じ物）、読まなかった時は None"""
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from src.db.models import Drawing, EstimatingConvention, Project
    from src.services.anthropic_service import AnthropicService
    from src.services.drawing_service import DrawingService
    from src.services.grid_positions import load_grids, project_lines

    drawings = [d for d in (await db.execute(select(Drawing).where(Drawing.project_id == project_id)
                                             .order_by(Drawing.created_at))).scalars().all()
                if is_zone_document(d.filename)]
    if not drawings:
        return None                          # 工区の資料が無い現場では読まない・聞かない
    project = (await db.execute(select(Project).where(Project.id == project_id))).scalar_one_or_none()
    row = await zones.load_row(db, project_id)
    if project is None or (row is not None and row.decided_by is not None):
        return None                          # 人が答えた範囲を AI が書き換えない
    names = grid_names(project_lines(await load_grids(db, project_id)))
    names_known = any(names.get(axis) for axis in zones.AXES)
    previous = (project.settings or {}).get(SETTING_KEY) or {}
    kept = [d for d in previous.get("drawings") or [] if isinstance(d, Mapping)]
    read_before = {(str(d.get("drawing_id")), d.get("sha256")) for d in kept if _settled(d, names_known)}
    todo = [d for d in drawings if (str(d.id), d.content_sha256) not in read_before]
    if not todo:
        return None
    provider = getattr(ai_service, "gemini", None)
    entries = {str(d.get("drawing_id")): dict(d) for d in kept}
    await db.commit()                         # AI を待つ間、取引を開いたままにしない
    for drawing in todo:
        entry: dict[str, Any] = {"drawing_id": str(drawing.id), "filename": drawing.filename,
                                 "sha256": drawing.content_sha256, "names_known": names_known}
        if not isinstance(provider, AnthropicService):
            entry.update(status="not_read",
                         reason="読取の AI が工区の図の読みに対応していない（費用の上限の番が付く AI だけで読む）")
        else:
            try:
                content, page_count = await DrawingService.validated_content(db, drawing)
                entry["sha256"] = drawing.content_sha256          # 検証で付け直した指紋（古い行は空だった）
                reader = WorkZoneReader(provider)
                pages = await read_document(content, reader, names, page_count, spend=spend,
                                            ensure_active=getattr(progress, "ensure_active", None))
                entry.update(status="read", pages=pages, requests=len(reader.requests))
            except Exception as exc:  # noqa: BLE001 — 1 つの資料が開けなくても、ほかの資料の読みと記録は残す
                if type(exc).__name__ == "TaskInactiveError":
                    raise
                await db.rollback()
                entry.update(status="failed", reason=f"資料を開けませんでした（{type(exc).__name__}）")
        entries[str(drawing.id)] = entry
    # 仮の 1 つは、今の工区の資料（消えた図面は除く）の全部の読みから選ぶ（前の取込で読んだ資料も含める）
    present = {str(d.id) for d in drawings}
    all_pages = [{**p, "drawing_id": key, "filename": entry.get("filename")}
                 for key, entry in entries.items() if key in present and entry.get("status") == "read"
                 for p in entry.get("pages") or [] if isinstance(p, Mapping)]
    chosen = combine(all_pages)
    record: dict[str, Any] = {"version": READER_VERSION, "read_at": _now(), "drawings": list(entries.values())}
    project = (await db.execute(select(Project).where(Project.id == project_id).with_for_update()
                                .execution_options(populate_existing=True))).scalar_one()
    row = (await db.execute(select(EstimatingConvention).where(
        EstimatingConvention.project_id == project_id, EstimatingConvention.scope == "project",
        EstimatingConvention.key == zones.CONVENTION_KEY).with_for_update()
        .execution_options(populate_existing=True))).scalar_one_or_none()
    if chosen is not None and (row is None or row.decided_by is None):
        page = chosen["chosen"]
        source = {"by": "ai", "reader": READER_VERSION, "drawing_id": page["drawing_id"],
                  "filename": page["filename"], "page": page["page"], "agree_pages": chosen["agree_pages"],
                  "evidence": page.get("evidence") or "", "on_line": page.get("on_line") or "",
                  "reasons": page.get("reasons") or [], "candidates": chosen["candidates"]}
        value = {**page["value"], "source": source}
        reason = (f"AI が {page['filename']} の {page['page']} 頁の工区の図から読んだ仮の境（人が確かめるまで「両方」）")
        if row is None:
            db.add(EstimatingConvention(organization_id=project.organization_id, scope="project",
                                        project_id=project_id, key=zones.CONVENTION_KEY, value=value,
                                        standard_value={"selected": zones.SELECT_BOTH}, reason=reason))
        else:
            row.value, row.reason = value, reason
        record["written"] = {"value": page["value"], "source": {k: source[k] for k in ("drawing_id", "page")}}
    else:
        record["written"] = None
        record["reason"] = ("工区の図と答えた頁がありませんでした" if chosen is None
                            else "人が答えた工区の決めごとがあるので書き換えませんでした")
    project.settings = {**(project.settings or {}), SETTING_KEY: record}
    flag_modified(project, "settings")
    await db.commit()
    return record
