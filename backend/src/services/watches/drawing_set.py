"""図面のそろいの見張り（計画の追記 9 の段 2・2026-11-12）。

取り込んだ図面だけでは、取り込まれていない図面はソフトから見えない（台帳 2: 岐阜は意匠図 約 128 頁を取り込まず、
地上の壁・階段・パラペット・立上りが無いまま合計を出した）。頁の役割（page_roles）・図名・図面の文字の手がかり
（drawing_words の図名と階の高さの注記）から、建物に要る図面がそろっているかを確かめる。量は出せないので「不明」。
- 階ごと: 部材も伏図も無い階／図面の注記（「RFL=4FL+4,200」）にあるのに、階も伏図も無い階／
  図面に有る階（伏図の図名の全部の階・頁の中の小さな図の題・取込の記録で飛ばした階）が案件に無い（2026-11-14。
  1 枚の頁に 2 つ目の伏図がある時、取込は図名の最初の階だけを取り込み、2 つ目の階は黙って落ちる）
- 断面リスト: 柱・梁があるのに、断面リストの頁も読んだ符号の表も無い
- 意匠図: 図名に意匠図（平面詳細図・矩計図・階段詳細図・立面図・展開図・建具・仕上など）が 1 頁も無い（描き方 14）
図面を 1 件も取り込んでいない案件（手で入れた部材）は比べない。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from .core import Option, Suspicion, fingerprint_of
from .drawing_words import pages_text

KIND = "drawing_set"
LABEL = "図面のそろい"
ROLE_PLAN, ROLE_SCHEDULE = "FLOOR_PLAN", "SCHEDULE"
# 意匠図の図名（構造図の「伏図」「軸組図」「リスト」「配筋」は入れない）
ARCHITECTURAL_TITLE = re.compile(r"平面詳細|矩計|階段詳細|立面図|展開図|建具|仕上|天井伏|配置図|(?<!伏)平面図|断面詳細|外構|求積")
FRAME_TYPES = ("COL", "GIR", "BEM")
# 伏図の図名の階（「2階伏図」「2F梁伏図」「RF伏図」「B1F伏図」「PH1階伏図」「基礎伏図」）
PLAN_FLOOR = re.compile(r"(基礎|屋上|屋根|R階|RF|PH\d?F|PH\d?階|B\d{1,2}F|B\d{1,2}階|\d{1,2}F|\d{1,2}階)")


def normalize_floor(text: Any) -> str:
    """階の名前・図名の階の表記をそろえる（"2階"・"2F"・"２Ｆ" → "2F"、"R階"・"屋上"・"RF" → "RF"）"""
    value = unicodedata.normalize("NFKC", str(text or "")).strip().upper().replace(" ", "")
    if value in ("屋上", "屋上階", "屋根", "R", "R階", "RFL"):
        return "RF"
    value = value.replace("階", "F").replace("FL", "F")
    return value[:-1] if value.endswith("FF") else value


_PENTHOUSE = re.compile(r"PHR?F?|塔屋F?")


def floor_key(text: Any) -> str:
    """階の鍵: normalize_floor に、塔屋の書き方の違い（PHRF・PHR・PHF・PH・塔屋）をそろえる物を足す。
    階の名前の「基礎階」「ピット階」は図名の「基礎」「ピット」と、「地下1階」「B1」は「B1F」と、「塔屋1階」「PH1F」は「PH1」と
    同じ階にする（2026-11-14 レビュー。そろえないと、有る階を「図面に有る階が案件に無い」と聞く）"""
    value = normalize_floor(text)
    value = re.sub(r"^(基礎|ピット)F$", r"\1", value)
    basement = re.fullmatch(r"(?:地下|B)(\d+)F?", value)
    if basement:
        value = f"B{basement.group(1)}F"
    numbered_penthouse = re.fullmatch(r"(?:PH|塔屋)(\d+)F?", value)
    if numbered_penthouse:
        value = f"PH{numbered_penthouse.group(1)}"
    return "PH" if _PENTHOUSE.fullmatch(value) else value


def drawing_floors(drawings: list[dict], records: dict[str, dict], discards: list[dict] | None) -> dict[str, dict]:
    """図面に有る階 → {階の鍵: {label, evidence, pages, offsets}}。

    伏図の図名の全部の階（「R階伏図・PHR階伏図」→ RF・PHRF）・頁の中の伏図の題（drawing_words の sub_plans）・
    頁の種類の判定が持つ図名の全部の階（floor_labels）・取込の記録で飛ばした階（import_discards の skipped_floors）"""
    from src.services.drawing_text_reading import title_floors

    found: dict[str, dict] = {}

    def add(floor: str, evidence: str, name: str, page: int, offsets=()) -> None:
        key = floor_key(floor)
        if not key:
            return
        item = found.setdefault(key, {"label": str(floor), "evidence": [], "pages": [], "offsets": []})
        if evidence not in item["evidence"]:
            item["evidence"].append(evidence)
        if (name, page) not in item["pages"]:
            item["pages"].append((name, page))
        for offset in offsets or ():
            if isinstance(offset, dict) and offset not in item["offsets"]:
                item["offsets"].append(offset)

    names = {str(d["id"]): str(d.get("filename") or "") for d in drawings}
    for drawing in drawings:
        name = names[str(drawing["id"])]
        record = records.get(str(drawing["id"])) or {}
        for page, entry in sorted((record.get("pages") or {}).items(), key=lambda kv: int(kv[0])):
            title = unicodedata.normalize("NFKC", str(entry.get("title") or "")).replace(" ", "")
            offsets = entry.get("level_offsets") or []
            if "伏図" in title:
                for floor in title_floors(title):
                    add(floor, f"{name} の {page} 頁の図名「{title}」", name, int(page), offsets)
            for sub in entry.get("sub_plans") or []:
                for floor in sub.get("floors") or []:
                    add(floor, f"{name} の {page} 頁の中の図の題「{sub.get('title')}」", name, int(page), offsets)
        for entry in drawing.get("page_roles") or []:
            if isinstance(entry, dict) and entry.get("role") == ROLE_PLAN:
                for floor in entry.get("floor_labels") or []:
                    add(floor, f"{name} の {entry.get('page')} 頁の図名「{entry.get('title')}」", name,
                        int(entry.get("page") or 0))
    for entry in discards or []:
        if not isinstance(entry, dict):
            continue
        for floor in entry.get("skipped_floors") or []:
            name = names.get(str(entry.get("drawing_id")), "")
            add(floor, f"取込の記録: {name} の {entry.get('page')} 頁の取込で {floor} を取り込まなかった", name,
                int(entry.get("page") or 0))
    return found


def _titles(drawings: list[dict], records: dict[str, dict]) -> list[tuple[str, int, str]]:
    """(図面の名前, 頁, 図名)。頁の役割の判定の図名と、図面の文字の手がかりの図名の両方"""
    found: dict[tuple[str, int], str] = {}
    for drawing in drawings:
        name = str(drawing.get("filename") or "")
        for entry in drawing.get("page_roles") or []:
            if isinstance(entry, dict) and entry.get("title"):
                found[(name, int(entry.get("page") or 0))] = str(entry["title"])
        record = records.get(str(drawing["id"])) or {}
        for page, entry in (record.get("pages") or {}).items():
            if entry.get("title"):
                found.setdefault((name, int(page)), str(entry["title"]))
    return [(name, page, title) for (name, page), title in sorted(found.items())]


MAX_FLOORS_IN_TITLE = 6


def _floor_order(key: str) -> tuple:
    """階の鍵を建物の下から上の順に並べる（基礎・地下 → 1F… → RF → 塔屋 → そのほか）"""
    match = re.fullmatch(r"(\d+)F", key)
    if match:
        return (2, int(match.group(1)), key)
    basement = re.fullmatch(r"B(\d+)F?", key)
    if basement:
        return (1, -int(basement.group(1)), key)
    if key in ("基礎", "F", "FL"):
        return (0, 0, key)
    return ({"RF": 3, "PH": 4}.get(key, 5), 0, key)


def _drawing_floor_question(asked: list[tuple[str, dict, str]]) -> Suspicion:
    """図面に有る階が案件に無い時の問い（1c）。階が 1 つなら前と同じ題・鍵・指紋。2 つ以上は 1 つにまとめる"""
    keys = [key for key, _item, _text in asked]
    labels = [item["label"] for _key, item, _text in asked]
    name, page = asked[0][1]["pages"][0] if asked[0][1]["pages"] else ("", 0)
    if len(asked) == 1:
        key, item, level_text = asked[0]
        label = labels[0]
        return Suspicion(
            key=f"{KIND}:drawing_floor:{key}", kind=KIND, title=f"図面に有る {label} の階が案件にありません",
            location={"floors": [label], "drawing": name, "page": page},
            evidence="・".join(item["evidence"][:4]) + level_text
                     + f"。案件に {label} の階が無く、この階の床・梁・壁は部材になっていません"
                       "（取込は図名の最初の階だけを取り込みます）",
            low_m2=None, high_m2=None, handling="ask",
            question=f"{label} の階を足して、その伏図（塔屋・屋上の床・梁・壁などが描かれていることがあります）を"
                     "取り込みますか",
            options=(Option("add", "階を足して伏図を取り込む", resolves=False),
                     Option("none", "型枠は無い（鉄骨など）", resolves=True, condition=f"{label}は型枠の対象外"),
                     Option("separate", "別途（この見積に含めない）", resolves=True, condition=f"{label}の型枠は別途")),
            recommended="add", convention=22, fingerprint=fingerprint_of([KIND, "drawing_floor", key]))
    shown = "・".join(labels[:MAX_FLOORS_IN_TITLE]) + (f" ほか {len(labels) - MAX_FLOORS_IN_TITLE}"
                                                      if len(labels) > MAX_FLOORS_IN_TITLE else "")
    every = "・".join(labels)
    evidence = "；".join(f"{item['label']}: " + "・".join(item["evidence"][:2]) + level_text
                         for _key, item, level_text in asked[:MAX_FLOORS_IN_TITLE])
    return Suspicion(
        key=f"{KIND}:drawing_floor:{'+'.join(keys)}", kind=KIND,
        title=f"図面に有る {len(labels)} の階（{shown}）が案件にありません",
        location={"floors": labels, "drawing": name, "page": page},
        evidence=evidence + f"。案件に {every} の階が無く、これらの階の床・梁・壁は部材になっていません"
                            "（取込は図名の最初の階だけを取り込みます）",
        low_m2=None, high_m2=None, handling="ask",
        question=f"{every} の階を足して、伏図を取り込みますか。一部の階だけを取り込むなら、その階を足すと残りの階で"
                 "聞き直します",
        options=(Option("add", "階を足して伏図を取り込む", resolves=False),
                 Option("none", "型枠は無い（鉄骨など）", resolves=True, condition=f"{every}は型枠の対象外"),
                 Option("separate", "別途（この見積に含めない）", resolves=True, condition=f"{every}の型枠は別途")),
        recommended="add", convention=22, fingerprint=fingerprint_of([KIND, "drawing_floor", *keys]))


def drawing_set(drawings: list[dict], floors: list[dict], members: list[dict], records: dict[str, dict],
                unread: list[dict], schedules: int, boxes: list | None = None,
                tolerance: float = 0.5, discards: list[dict] | None = None) -> tuple[list[Suspicion], list[dict]]:
    """図面のそろいの疑いと、確かめた項目の一覧。

    boxes: 部材の箱（床の網羅の measure_levels の結果）。部材が 0 個の階でも、ほかの階の部材がその高さで立つ・終わる
    （下の階の柱の上端と、その上の床板を下の階に入れた案件）なら、その階は部材で表されているとみなす。
    """
    checks: list[dict] = []
    suspicions: list[Suspicion] = []
    if not drawings:
        checks.append(dict(watch=KIND, label=LABEL, target="図面", result="skipped",
                           detail="図面を取り込んでいない案件（手で入れた部材）なので比べない"))
        return suspicions, checks

    roles = [(str(d.get("filename") or ""), entry) for d in drawings for entry in (d.get("page_roles") or [])
             if isinstance(entry, dict)]
    plan_floors = set()
    for _name, entry in roles:
        if entry.get("role") == ROLE_PLAN:
            for label in [entry.get("floor_label"), *(entry.get("floor_labels") or [])]:
                if label:
                    plan_floors.add(normalize_floor(label))
    titles = _titles(drawings, records)
    for _name, _page, title in titles:
        if "伏図" in title:
            match = PLAN_FLOOR.search(unicodedata.normalize("NFKC", title).upper())
            if match:
                plan_floors.add(normalize_floor(match.group(1)))
    members_by_floor: dict[str, int] = {}
    for m in members:
        members_by_floor[str(m.get("floor_id"))] = members_by_floor.get(str(m.get("floor_id")), 0) + 1

    # 1. 階ごと: 部材も伏図も無い階
    floor_names = {normalize_floor(f.get("name")): f for f in floors}
    for f in sorted(floors, key=lambda f: float(f.get("elevation") or 0.0)):
        label = normalize_floor(f.get("name"))
        target = f"{f.get('name')}"
        if members_by_floor.get(str(f.get("id"))):
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="ok",
                               detail=f"部材 {members_by_floor[str(f.get('id'))]} 個"
                                      + ("・伏図あり" if label in plan_floors else "")))
            continue
        if label in plan_floors:
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="ok", detail="伏図あり（部材はまだ無い）"))
            continue
        level = float(f.get("elevation") or 0.0)
        reaching = [b for b in boxes or [] if abs(b.z0 - level) <= tolerance or abs(b.z1 - level) <= tolerance]
        if reaching:
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="ok",
                               detail=f"この階の部材は 0 個だが、ほかの階の部材 {len(reaching)} 個がこの高さに届く"))
            continue
        suspicions.append(Suspicion(
            key=f"{KIND}:floor:{label}", kind=KIND, title=f"{f.get('name')}の部材も伏図もありません",
            location={"floors": [str(f.get("name"))]},
            evidence=f"{f.get('name')}（高さ {float(f.get('elevation') or 0.0):.2f}m）に部材が 0 個で、取り込んだ図面に"
                     f"{f.get('name')}の伏図が見つかりません",
            low_m2=None, high_m2=None, handling="ask",
            question=f"{f.get('name')}の伏図を取り込みますか。この階に型枠が無い（鉄骨の階など）なら、そう答えてください",
            options=(Option("add", "伏図を取り込む・部材を足す", resolves=False),
                     Option("none", "この階に型枠は無い（鉄骨の階など）", resolves=True,
                            condition=f"{f.get('name')}は型枠の対象外（鉄骨の階など）"),
                     Option("separate", "別途（この見積に含めない）", resolves=True,
                            condition=f"{f.get('name')}の型枠は別途")),
            recommended="add", fingerprint=fingerprint_of([KIND, "floor", label])))
        checks.append(dict(watch=KIND, label=LABEL, target=target, result="suspect", detail="部材も伏図も無い"))

    # 1c の材料: 図面に有る階で、案件に無い階（1b はこれらを「伏図がある」として二重に聞かない）
    floor_keys = {floor_key(f.get("name")): f for f in floors}
    missing = {key: item for key, item in drawing_floors(drawings, records, discards).items() if key not in floor_keys}
    for item in missing.values():
        plan_floors.add(normalize_floor(item["label"]))

    # 1b. 図面の注記にある階（「RFL=4FL+4,200」）で、階も伏図も無いもの
    noted: dict[str, tuple[str, str, int]] = {}
    for drawing in drawings:
        record = records.get(str(drawing["id"])) or {}
        for page, entry in (record.get("pages") or {}).items():
            for label, note in (entry.get("levels") or {}).items():
                noted.setdefault(normalize_floor(label), (note, str(drawing.get("filename") or ""), int(page)))
    for drawing in drawings:
        for entry in drawing.get("page_roles") or []:
            if isinstance(entry, dict) and entry.get("floor_elevation_note") and entry.get("floor_label"):
                noted.setdefault(normalize_floor(entry["floor_label"]),
                                 (str(entry["floor_elevation_note"]), str(drawing.get("filename") or ""),
                                  int(entry.get("page") or 0)))
    reach = _noted_elevations(noted, floors)
    for label, (note, name, page) in sorted(noted.items()):
        if label in floor_names or label in plan_floors or floor_key(label) in floor_keys or floor_key(label) in missing:
            continue   # 案件に有る階（塔屋の書き方の違いもそろえる）・伏図が有る階・1c で聞く階
        level = reach.get(label)
        reaching = [b for b in boxes or [] if level is not None
                    and (abs(b.z0 - level) <= tolerance or abs(b.z1 - level) <= tolerance)]
        if reaching:
            checks.append(dict(watch=KIND, label=LABEL, target=f"注記の {label}", result="ok",
                               detail=f"「{note}」の高さ（{level:.2f}m）に、ほかの階の部材 {len(reaching)} 個が届く"))
            continue
        suspicions.append(Suspicion(
            key=f"{KIND}:noted:{label}", kind=KIND, title=f"図面の注記にある {label} の階・伏図がありません",
            location={"floors": [label], "drawing": name, "page": page},
            evidence=f"{name} の {page} 頁の注記「{note}」に {label} があるのに、案件に {label} の階も伏図もありません",
            low_m2=None, high_m2=None, handling="ask",
            question=f"{label} の伏図を取り込みますか（屋上・塔屋の床・梁・パラペットが描かれていることがあります）",
            options=(Option("add", "伏図を取り込む", resolves=False),
                     Option("none", "型枠は無い", resolves=True, condition=f"{label}は型枠の対象外"),
                     Option("separate", "別途（この見積に含めない）", resolves=True, condition=f"{label}の型枠は別途")),
            recommended="add", fingerprint=fingerprint_of([KIND, "noted", label, note])))
        checks.append(dict(watch=KIND, label=LABEL, target=f"注記の {label}", result="suspect",
                           detail=f"「{note}」（{name} の {page} 頁）"))

    # 1c. 図面に有る階が案件に無い（2026-11-14・頁の 2 つ目の階を黙って落とさない）。量は外形が読めないので「不明」。
    # 取込の前の案件（部材が 0）だけ、階が 2 つ以上の時に 1 つの問いにまとめる（公開環境の写しで 1 案件に 12 件並んだ）。
    # 部材のある案件は階ごとに聞く（階ごとに答えられ、階の組が変わっても答えが外れない・2026-11-14 レビュー）
    asked: list[tuple[str, dict, str]] = []
    for key, item in sorted(missing.items(), key=lambda kv: _floor_order(kv[0])):
        label = item["label"]
        level, level_text = None, ""
        for offset in item["offsets"]:
            base = floor_keys.get(floor_key(offset.get("datum")))
            if base is not None:
                level = float(base.get("elevation") or 0.0) + float(offset.get("offset_m") or 0.0)
                level_text = (f"・高さの注記「{offset.get('text')}」（{base.get('name')} から "
                              f"{float(offset.get('offset_m') or 0.0):+.2f}m）")
                break
        reaching = [b for b in boxes or [] if level is not None
                    and (abs(b.z0 - level) <= tolerance or abs(b.z1 - level) <= tolerance)]
        if reaching:
            checks.append(dict(watch=KIND, label=LABEL, target=f"図面の {label}", result="ok",
                               detail=f"{level_text.lstrip('・')} の高さに、ほかの階の部材 {len(reaching)} 個が届く"))
            continue
        asked.append((key, item, level_text))
        checks.append(dict(watch=KIND, label=LABEL, target=f"図面の {label}", result="suspect",
                           detail="・".join(item["evidence"][:2]) + level_text))
    for group in ([asked] if asked and not members else [[one] for one in asked]):
        suspicions.append(_drawing_floor_question(group))
    old_records = sum(1 for record in records.values() for entry in (record.get("pages") or {}).values()
                      if "伏図" in str(entry.get("title") or "") and not entry.get("plan_extras"))
    if old_records:
        checks.append(dict(watch=KIND, label=LABEL, target="頁の中の小さな図の題", result="skipped",
                           detail=f"前の版の図面の文字の記録の伏図 {old_records} 頁は、頁の中の小さな図の題と符号を読んでいない"
                                  "（「図面の文字を読む」で読み直すと確かめる）"))

    # 2. 断面リスト
    frame = sum(1 for m in members if m.get("type") in FRAME_TYPES)
    schedule_pages = [(name, int(entry.get("page") or 0)) for name, entry in roles if entry.get("role") == ROLE_SCHEDULE]
    if not frame:
        checks.append(dict(watch=KIND, label=LABEL, target="断面リスト", result="skipped", detail="柱・梁が無いので比べない"))
    elif schedule_pages or schedules:
        checks.append(dict(watch=KIND, label=LABEL, target="断面リスト", result="ok",
                           detail=(f"断面リストの頁 {len(schedule_pages)} 頁" if schedule_pages else "")
                                  + ("・" if schedule_pages and schedules else "")
                                  + (f"読んだ符号の表 {schedules} 行" if schedules else "")))
    else:
        suspicions.append(Suspicion(
            key=f"{KIND}:schedule", kind=KIND, title="断面リスト（部材の寸法の表）が取り込まれていません",
            location={}, evidence=f"柱・梁 {frame} 個があるのに、断面リストの頁も、読んだ符号の表もありません",
            low_m2=None, high_m2=None, handling="ask",
            question="柱・梁の寸法は断面リストに描かれていることが多いです。断面リストを取り込みますか",
            options=(Option("add", "断面リストを取り込む", resolves=False),
                     Option("none", "断面リストは無い（寸法は伏図に描かれている）", resolves=True)),
            recommended="add", fingerprint=fingerprint_of([KIND, "schedule", frame])))
        checks.append(dict(watch=KIND, label=LABEL, target="断面リスト", result="suspect", detail="頁も符号の表も無い"))

    # 3. 意匠図
    architectural = [(name, page, title) for name, page, title in titles
                     if ARCHITECTURAL_TITLE.search(unicodedata.normalize("NFKC", title).replace(" ", ""))]
    has_plan = any(entry.get("role") == ROLE_PLAN for _name, entry in roles) or any("伏図" in t for _n, _p, t in titles)
    # 未読の図面のうち、頁の役割の判定でも図名が分からない頁があるもの（読めば意匠図の図名が出るかもしれない）
    untitled_unread = [d for d in unread if sum(1 for e in (d.get("page_roles") or [])
                                                if isinstance(e, dict) and e.get("title")) < int(d.get("page_count") or 1)]
    if architectural:
        checks.append(dict(watch=KIND, label=LABEL, target="意匠図", result="ok",
                           detail=f"意匠図の頁 {len(architectural)} 頁（" + pages_text([(n, p) for n, p, _ in architectural])
                                  + "）"))
    elif not titles:
        checks.append(dict(watch=KIND, label=LABEL, target="意匠図", result="skipped",
                           detail="図名の分かる頁が無い（頁の種類の判定か、図面の文字を読むと確かめられる）"))
    elif untitled_unread:
        checks.append(dict(watch=KIND, label=LABEL, target="意匠図", result="skipped",
                           detail=f"図名の分からない未読の図面 {len(untitled_unread)} 件がある（図面の文字を読んでから比べる）"))
    elif not has_plan:
        checks.append(dict(watch=KIND, label=LABEL, target="意匠図", result="skipped", detail="伏図が無いので比べない"))
    else:
        suspicions.append(Suspicion(
            key=f"{KIND}:architectural", kind=KIND, title="意匠図が取り込まれていません",
            location={}, evidence=f"図名の分かる {len(titles)} 頁に、意匠図（平面詳細図・矩計図・階段詳細図・立面図など）が"
                                  "ありません" + (f"。未読の図面 {len(unread)} 件" if unread else ""),
            low_m2=None, high_m2=None, handling="ask",
            question="地上の壁・階段・パラペット・立上りは、構造図ではなく意匠図に描かれることが多いです（描き方 14）。"
                     "意匠図を取り込みますか",
            options=(Option("add", "意匠図を取り込む", resolves=False),
                     Option("none", "意匠図は無い（構造図に全部描かれている）", resolves=True,
                            condition="壁・階段・パラペット・立上りは、構造図に描かれた分だけを数えた"),
                     Option("separate", "別途（意匠図に描かれた物は見積に含めない）", resolves=True,
                            condition="意匠図に描かれた壁・階段・パラペット・立上りは別途")),
            recommended="add", convention=14, fingerprint=fingerprint_of([KIND, "architectural"])))
        checks.append(dict(watch=KIND, label=LABEL, target="意匠図", result="suspect",
                           detail=f"図名の分かる {len(titles)} 頁に意匠図が無い"))
    return suspicions, checks


def _noted_elevations(noted: dict[str, tuple[str, str, int]], floors: list[dict]) -> dict[str, float]:
    """注記（「RFL=4FL+4,200」）をたどった、注記の階の高さ（1 階の高さを起点にした絶対の高さ・m）。たどれない階は入れない"""
    from src.services.drawing_text_reading import _LEVEL_NOTE, floor_elevations

    parsed: dict[str, tuple[str, float, str]] = {}
    for note, _name, _page in noted.values():
        match = _LEVEL_NOTE.search(unicodedata.normalize("NFKC", note).replace(" ", "").upper())
        if match:
            upper, lower, sign, amount = match.groups()
            offset = float(amount.replace(",", "")) / 1000.0 * (1 if sign == "+" else -1)
            parsed.setdefault(normalize_floor(f"{upper}F"), (normalize_floor(f"{lower}F"), offset, note))
    base = next((float(f.get("elevation") or 0.0) for f in floors if normalize_floor(f.get("name")) == "1F"), 0.0)
    return {label: base + value for label, value in floor_elevations(parsed, base="1F").items()}
