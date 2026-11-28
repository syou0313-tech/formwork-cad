"""頁の行き先の台帳（読取のハーネス 段 2 の A・作業指示書 W5 の (2)・2026-11-28）。

案件の図面の全部の頁を 1 行ずつ並べ、役割（保存した仕分けを先に、無ければ図面の文字の記録の図名、それでも決まらなければ
頁の中の図の題〈W5 の (3)・`reading/figures.py`。部材を読む役割と「その他」は付けない〉）と行き先を付ける。行ごとに頁の中の図の数え
（`figures`。図の検出を読んでいない記録は None）を持つ。
合格の線「行き先の無い頁 0」（ハーネスの計画 第 2 節）の物差しで、見張り「拾う物」（`watches/pickup.py`）の頁の数えも
この台帳から作る。読むだけで、部材と数量の列を書き換えない。

行き先（`DESTINATIONS`）。`settled` が False の行き先が「行き先の決まっていない頁」:
| 行き先 | どんな頁 | 決まっているか |
|---|---|---|
| members | 部材を読む役割（伏図・断面リスト・柱の符号の図）の頁 | 決まっている |
| plan_without_members | 部材を作った図面の伏図の頁なのに、その頁から部材が 1 つも無い | 決まっていない（拾いこぼしの疑い） |
| elevation_walls | 軸組図の RC 壁の網掛けを今の読みの版で読めた頁 | 決まっている |
| figures_read | 断面図・軸組図・詳細図の頁を図ごとに読んだ（取込の記録 section_readings・W5 の (6) の 2） | 決まっている |
| pending_reader | 断面図・軸組図・詳細図・特記（図ごとの読みの段 2 D でこれから読む。読もうとして読めなかった頁は理由つき） | 決まっていない |
| architectural | 図名が意匠図（平面詳細・矩計・立面・展開…）の頁（意匠図を読む段はこれから） | 決まっていない |
|   | 図面が意匠図（`reading/architectural.py` の document_kind・板 T-A1 の (1)）の時は、頁ごとに図名で意匠図の種類 | |
|   | （architectural_kind）を付け、型枠を読まない図名（表紙・特記・サイン…）は not_for_members にする | |
| not_for_members | その他（スリーブ・杭など）。型枠の部材を読まない頁 | 決まっている（理由つき） |
| ask_role | 文字はあるが役割が図名で決まらない頁 | 決まっていない（人に確かめる） |
| no_text | 文字の層が無く、仕分けもされていない頁 | 決まっていない |
| text_not_read | 図面の文字をまだ読んでいない図面の頁 | 決まっていない |
"""
from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

# 意匠図の図面の頁の役割（台帳の中だけの役割。取込の頁の役割の判定〈AI〉は付けない・板 T-A1 の (1)）
ARCHITECTURAL_ROLE = "ARCHITECTURAL"
# 意匠図の種類ごとの、型枠で使う物と、読む段（行き先の理由の文）
ARCHITECTURAL_USES = {
    "stair_detail": ("階段の段・踊場・ささら", "read"),
    "plan_detail": ("RC の壁・開口・設備基礎・書架架台基礎", "read"),
    "wall_section": ("腰壁・立上り・パラペット・梁のふかし", "read"),
    "finish_schedule": ("普通・打放・化粧打放の区分", "read"),
    "interior_elevation": ("内壁の高さ・開口", "match"),
    "elevation": ("外壁・パラペットの高さ", "match"),
    "fittings": ("開口の大きさ", "match"),
}
# 取込が部材を読む頁の役割（`batch_import_service`。`api/import_routes.py` の BatchPageEntry が受け付ける 3 つ）
READ_ROLES = ("FLOOR_PLAN", "SCHEDULE", "COLUMN_KEY")
ROLE_LABELS = {"FLOOR_PLAN": "伏図", "SCHEDULE": "断面リスト", "COLUMN_KEY": "柱の符号の図",
               "SECTION": "軸組図・断面図・矩計", "DETAIL": "詳細図・配筋図・架構図",
               "COVER_OR_NOTES": "表紙・特記・標準図", "OTHER": "その他（スリーブ・杭など）",
               ARCHITECTURAL_ROLE: "意匠図"}
# 図ごとの読み（段 2 の D）でこれから読む役割
PENDING_ROLES = ("SECTION", "DETAIL", "COVER_OR_NOTES")

DESTINATIONS: dict[str, tuple[str, bool]] = {
    "members": ("部材を読んだ", True),
    "plan_without_members": ("伏図なのに部材が 1 つも無い", False),
    "elevation_walls": ("軸組図の壁の網掛けを読んだ", True),
    "figures_read": ("図ごとに読んだ", True),
    "pending_reader": ("読む段の準備中", False),
    "architectural": ("意匠図（読む段の準備中）", False),
    "not_for_members": ("型枠の部材を読まない頁", True),
    "ask_role": ("役割が図名で決まらない", False),
    "no_text": ("文字の無い頁", False),
    "text_not_read": ("図面の文字をまだ読んでいない", False),
}


def _member_pages(members: Iterable[Mapping[str, Any]] | None) -> tuple[Counter, set[str]]:
    """図面・頁ごとの部材の数と、頁の分からない部材（source_page が空）を持つ図面"""
    counts: Counter = Counter()
    pageless: set[str] = set()
    for member in members or []:
        drawing, page = member.get("source_drawing_id"), member.get("source_page")
        if drawing is None or member.get("is_deleted"):
            continue
        if isinstance(page, int) and not isinstance(page, bool):
            counts[(str(drawing), page)] += 1
        else:
            pageless.add(str(drawing))
    return counts, pageless


# 図の題の種類 → 頁の役割（図名で役割が決まらない頁を、頁の中の図の題で決める・W5 の (3)）。部材を読む役割（伏図・
# 断面リスト・柱の符号の図）は取込が読む頁を決めるので、図の題からは付けない（人に確かめる）
FIGURE_ROLES = {"section": "SECTION", "elevation": "SECTION", "detail": "DETAIL", "notes": "COVER_OR_NOTES",
                "legend": "COVER_OR_NOTES"}
# 「その他」（杭・スリーブ・地盤改良の伏図など）は付けない: 部材を読まない頁（決まった扱い）になり、題の無い図に本当の伏図が
# あっても人に聞かずに閉じてしまう


def figure_summary(record: Mapping[str, Any] | None, page: int) -> dict[str, Any] | None:
    """頁の中の図の数え（図の検出の記録から）。{count, kinds, unplaced}。図の検出を読んでいない記録は None"""
    from src.services.reading.figures import READER_VERSION, figure_rows

    if not record or record.get("figures_reader") != READER_VERSION:
        return None
    entry = (record.get("figures") or {}).get(str(page))
    if not isinstance(entry, Mapping):
        return None
    rows = figure_rows(entry)
    kinds = Counter(row["kind"] for row in rows)
    return {"status": entry.get("status"), "count": len(rows), "kinds": dict(kinds),
            "unplaced": sum(1 for row in rows if row["page_bbox"] is None),
            "omitted": int(entry.get("figures_omitted") or 0)}


def role_from_figures(summary: Mapping[str, Any] | None) -> str | None:
    """題のある図がそろって 1 つの役割（部材を読む役割以外）を示す時だけ、その役割。混ざる・部材を読む種類があれば None"""
    if not summary or summary.get("status") != "ok":
        return None
    titled = {kind for kind in summary["kinds"] if kind not in ("untitled", "mixed")}
    if titled - {"notes", "legend"}:
        titled -= {"notes", "legend"}          # 注記・凡例の箱はどの頁にもある。ほかの種類の題があればそちらで決める
    roles = {FIGURE_ROLES.get(kind) for kind in titled}
    return roles.pop() if len(roles) == 1 and None not in roles else None


def _entry(drawing: Mapping[str, Any], page: int, role: str | None, role_from: str | None, title: str | None,
           destination: str, reason: str, **extra: Any) -> dict[str, Any]:
    label, settled = DESTINATIONS[destination]
    return {"drawing_id": str(drawing.get("id")), "filename": str(drawing.get("filename") or ""), "page": page,
            "role": role, "role_label": ROLE_LABELS.get(role, role) if role else None, "role_from": role_from,
            "title": title, "destination": destination, "destination_label": label, "settled": settled,
            "reason": reason, **extra}


def page_ledger(drawings: list[Mapping[str, Any]], records: Mapping[str, Mapping[str, Any]],
                members: Iterable[Mapping[str, Any]] | None = None,
                section_readings: list[Mapping[str, Any]] | None = None) -> list[dict[str, Any]]:
    """全部の頁の台帳（図面の順・頁の順）。`records` は図面の文字の記録（案件の設定 drawing_words の図面ごと）、
    `members` は部材（`source_drawing_id`・`source_page` を見る。None なら部材との突き合わせをしない）。
    `section_readings` は取込が図ごとに読んだ記録（案件の設定 section_readings・`reading/sections.py`）。部材を読む役割で
    ない頁に、図を 1 つ以上読めた記録があれば「図ごとに読んだ」、読めなかった記録なら理由つきで読む段の準備中のまま。

    仕分けに失敗した頁（ok が False・役割 OTHER のまま保存される）の保存した役割は信じず、図名で決める
    （2026-11-20 第 31 回）。軸組図の網掛けは今の読みの版で読めた頁だけを読んだ頁にする（古い版は読み直し待ち）。"""
    from src.services.drawing_text_reading import classify_title
    from src.services.elevation_walls import READER_VERSION, page_read
    from src.services.reading.architectural import document_kind
    from src.services.reading.sections import find_reading
    from src.services.watches.drawing_set import ARCHITECTURAL_TITLE

    member_pages, pageless = _member_pages(members)
    # 部材を作った図面。頁の分からない部材がある図面は、どの頁から作ったか分からないので伏図の部材 0 の疑いを出さない
    imported = {drawing for drawing, _page in member_pages} - pageless
    ledger: list[dict[str, Any]] = []
    for drawing in drawings:
        drawing_id = str(drawing.get("id"))
        page_count = int(drawing.get("page_count") or 0)
        saved = {int(e["page"]): e for e in drawing.get("page_roles") or []
                 if isinstance(e, Mapping) and isinstance(e.get("page"), int) and e.get("role") and e.get("ok") is not False}
        record = records.get(drawing_id)
        record_pages = (record or {}).get("pages") or {}
        no_text = {int(p) for p in (record or {}).get("unreadable") or [] if str(p).isdigit()}
        first = len(ledger)
        titles = {page: (saved.get(page) or {}).get("title") or _record_title(record_pages, page)
                  for page in range(1, page_count + 1)}
        # 図面が意匠図か（図名の印から推す）。意匠図なら、図名のある頁を構造図の役割の顔で数えない
        architectural = document_kind(titles.values())["kind"] == "architectural"
        for page in range(1, page_count + 1):
            entry = record_pages.get(str(page))
            entry = entry if isinstance(entry, Mapping) else {}
            figures = figure_summary(record, page)
            title = titles[page]
            if architectural and title and not member_pages.get((drawing_id, page)):
                ledger.append(_architectural_entry(drawing, page, title, figures))
                continue
            role, role_from = (saved[page]["role"], "saved") if page in saved else (None, None)
            if role is None:
                if record is None:
                    ledger.append(_entry(drawing, page, None, None, title, "text_not_read",
                                         "図面の文字を読む処理がまだ終わっていない（見落としの疑いの画面から読み直せる）"))
                    continue
                if page in no_text:
                    ledger.append(_entry(drawing, page, None, None, title, "no_text",
                                         "文字の層が無く、頁の仕分けもしていない（画像で仕分ける）"))
                    continue
                role = classify_title(entry.get("title"))[0] if entry.get("title") else None
                role_from = "title" if role else None
                if role is None:
                    role = role_from_figures(figures)
                    role_from = "figures" if role else None
            if role is None:
                ledger.append(_entry(drawing, page, None, None, title, "ask_role",
                                     "図名からも頁の中の図の題からも役割が決まらない（頁の役割を確かめる）", figures=figures))
                continue
            elevation = entry.get("elevation_walls")
            elevation_status = None
            if isinstance(elevation, Mapping) and elevation.get("version") == READER_VERSION and not page_read(elevation):
                elevation_status = str(elevation.get("status") or "error")
            elif role == "SECTION" and elevation is None and page in no_text:
                elevation_status = "no_text"
            label = ROLE_LABELS.get(role, role)
            if role in READ_ROLES:
                count = member_pages.get((drawing_id, page), 0)
                if role == "FLOOR_PLAN" and count == 0 and drawing_id in imported:
                    ledger.append(_entry(drawing, page, role, role_from, title, "plan_without_members",
                                         "同じ図面のほかの頁からは部材を作ったが、この伏図の頁からは 1 つも無い",
                                         member_count=0, read=True))
                else:
                    ledger.append(_entry(drawing, page, role, role_from, title, "members",
                                         f"{label}として部材を読む頁", member_count=count, read=True))
            elif page_read(elevation):
                ledger.append(_entry(drawing, page, role, role_from, title, "elevation_walls",
                                     "軸組図の RC 壁の網掛けを読んだ（壁の種類・高さ）", read=True))
            elif (figure_read := _figures_read(find_reading(section_readings, drawing_id, page))) is not None \
                    and figure_read["read"]:
                ledger.append(_entry(drawing, page, role, role_from, title, "figures_read",
                                     f"図 {figure_read['figures']} つのうち {figure_read['read']} つを図ごとに読んだ"
                                     f"（候補 {figure_read['candidates']}・確かめが要る形 {figure_read['questions']}）",
                                     figure_reading=figure_read, read=True))
            elif role in PENDING_ROLES:
                reason = f"{label}は、図ごとに切り出して読む段でこれから読む"
                if figure_read is not None:
                    reason = f"{label}を図ごとに読もうとしたが読めなかった（{figure_read['reason'] or '理由不明'}）"
                ledger.append(_entry(drawing, page, role, role_from, title, "pending_reader", reason,
                                     elevation_status=elevation_status, read=False,
                                     **({"figure_reading": figure_read} if figure_read is not None else {})))
            elif title and ARCHITECTURAL_TITLE.search(unicodedata.normalize("NFKC", str(title)).replace(" ", "")):
                ledger.append(_entry(drawing, page, role, role_from, title, "architectural",
                                     "図名が意匠図。腰壁・立上り・パラペット・階段・開口を読む段でこれから読む",
                                     elevation_status=elevation_status, read=False))
            else:
                ledger.append(_entry(drawing, page, role, role_from, title, "not_for_members",
                                     f"{label}の頁。型枠の部材を読まない", elevation_status=elevation_status, read=False))
        for row in ledger[first:]:
            row.setdefault("figures", figure_summary(record, row["page"]))
    return ledger


def _record_title(record_pages: Mapping[str, Any], page: int) -> str | None:
    entry = record_pages.get(str(page))
    return entry.get("title") if isinstance(entry, Mapping) else None


def _architectural_entry(drawing: Mapping[str, Any], page: int, title: str,
                         figures: Mapping[str, Any] | None) -> dict[str, Any]:
    """意匠図の図面の、図名のある頁の行（種類と行き先）。部材を作った頁は呼ばない（部材を読んだ頁のまま数える）"""
    from src.services.reading.architectural import KINDS, architectural_kind, not_for_formwork

    kind = architectural_kind(title) or "other"
    label = KINDS[kind]
    extra = {"architectural_kind": kind, "architectural_label": label, "read": False, "figures": figures}
    if kind == "other" and not_for_formwork(title):
        return _entry(drawing, page, ARCHITECTURAL_ROLE, "architectural_title", title, "not_for_members",
                      "意匠図の型枠を読まない頁（表紙・特記・サイン・法令などの図名）", **extra)
    if kind == "other":
        reason = "意匠図のその他の図（平面図・断面図・部分詳細など）。構造図と通り芯で重ねる段で、読むかを決める"
    else:
        uses, step = ARCHITECTURAL_USES[kind]
        reason = (f"意匠図の{label}（{uses}）。"
                  + ("意匠図を図ごとに読む段でこれから読む" if step == "read" else "構造図と通り芯で重ねる段で使う"))
    return _entry(drawing, page, ARCHITECTURAL_ROLE, "architectural_title", title, "architectural", reason, **extra)


def _figures_read(entry: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """図ごとの読みの記録 1 頁の数え（記録が無ければ None）。読めた図の数は、記録が ok の時だけ数える"""
    if not isinstance(entry, Mapping):
        return None
    figures = [f for f in entry.get("figures") or [] if isinstance(f, Mapping)]
    ok = entry.get("status") == "ok"
    return {"status": entry.get("status"), "reason": None if ok else entry.get("reason"), "figures": len(figures),
            "read": sum(1 for f in figures if f.get("status") == "read") if ok else 0,
            "candidates": len(entry.get("candidates") or []) + int(entry.get("candidates_omitted") or 0),
            "questions": len(entry.get("questions") or []) + int(entry.get("questions_omitted") or 0),
            "at": entry.get("at")}


def summarize(ledger: list[Mapping[str, Any]]) -> dict[str, Any]:
    """台帳の数え。前からの見張りの頁の数え（read・skipped・untitled・unreadable・unread_drawing_pages・
    elevation_unread）と同じ値に、行き先ごとの数（destinations）と行き先の決まっていない頁の数（unsettled）を足す"""
    read: Counter = Counter()
    skipped: Counter = Counter()
    elevation_unread: Counter = Counter()
    destinations: Counter = Counter()
    figure_kinds: Counter = Counter()
    figure_pages = unplaced = omitted = 0
    figure_failed: Counter = Counter()
    architectural: Counter = Counter()
    for entry in ledger:
        destinations[entry["destination"]] += 1
        if entry.get("architectural_kind"):
            architectural[entry["architectural_kind"]] += 1
        figures = entry.get("figures")
        if figures:
            if figures.get("status") != "ok":
                figure_failed[str(figures.get("status"))] += 1     # 失敗・時間切れの頁（黙って数に入れない）
                continue
            figure_pages += 1
            figure_kinds.update(figures["kinds"])
            unplaced += figures["unplaced"]
            omitted += figures.get("omitted", 0)
        role = entry.get("role")
        if role is None:
            continue
        if entry.get("read"):
            read[role] += 1
        else:
            skipped[role] += 1
            if entry.get("elevation_status"):
                elevation_unread[entry["elevation_status"]] += 1
    return {"pages": len(ledger), "read": dict(read), "skipped": dict(skipped),
            "untitled": destinations["ask_role"], "unreadable": destinations["no_text"],
            "unread_drawing_pages": destinations["text_not_read"], "elevation_unread": dict(elevation_unread),
            "destinations": dict(destinations),
            # 意匠図の図面の頁の種類ごとの数（板 T-A1 の (1)。意匠図と推した図面の、図名のある頁だけ）
            "architectural": dict(architectural),
            # 頁の中の図（W5 の (3)）: 図を検出した頁の数・種類ごとの図の数・範囲の分からない図（近くに塊の無い題）の数
            "figures": {"pages": figure_pages, "kinds": dict(figure_kinds), "count": sum(figure_kinds.values()),
                        "unplaced": unplaced, "omitted": omitted, "failed_pages": dict(figure_failed)},
            "unsettled": sum(n for d, n in destinations.items() if not DESTINATIONS[d][1])}
