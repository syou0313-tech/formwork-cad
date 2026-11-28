"""見張り「伏図の頁の断面の図」（2026-11-23・決定 16・反省の台帳 42・描き方の知識 49）。AI を使わない（費用 0）。

小さな建物は、基礎伏図の頁の余白に断面 A-A〜C-C を描く（壁の符号も壁リストも無い）。基礎梁の上の腰壁・立上りは、その
断面の図に「土間の上に立つ細い四角と高さの寸法」だけで描き、伏図には線も符号も無いことがある（初めての図面の照合用の案件は
こちら。第 96 回は「描かれていない」としたが、第 113 回に線の座標を測って正した・反省の台帳 52）。描かずに渡されていない別の
図面（矩計図・意匠図）にだけあることもある。取込は頁の中の断面の図を読まず、符号の表も無いので読み忘れの突き合わせも
働かない。内訳の 3 割の腰壁・立上りが 1 枚も無いまま見張りが黙った（台帳 42）。

決め方（建物の名前・符号・座標に合わせない）:
- 図面の文字の記録（drawing_words）に、伏図の頁の断面の図の題（「A-A断面」など）が残っている頁だけを見る。伏図の頁は、
  取込の頁の役割（FLOOR_PLAN）か、図名に「伏図」がある頁（図名の無い頁でも役割で分かる）。断面図・軸組図の頁は別の読み
- その頁から作った部材（source_drawing_id・source_page）のある階と、その 1 つ上の階に、壁（WAL・RWL）が 1 枚も無ければ
  聞く。壁が 1 枚でもあれば聞かない（断面の壁を入れたか、ほかの図面から入っている）。1 つ上の階も見るのは、基礎梁・梁の上に
  立つ壁を上の階の部材として入れる描き方・入れ方があるから（描き方の知識 6。多層の建物で、基礎伏図の断面の図が基礎梁と
  床板だけを描き、1 階に壁がある時に聞かない）。その頁から部材を作っていなければ比べない
- 量は分からない（断面の壁の高さ・長さを読んでいない）。不足の側の印として聞く（推奨の答えは付けない＝描かれているかは
  図面を見ないと分からない）
- 人が断面の図か別の図面で数えた階・長さ・高さ・厚さを答えると、両面の型枠の壁（型 HRW）を作る（2026-11-24・watches/section_walls_fix.py）。
  作った壁も壁として数えるので、作れば聞かなくなる
- 前の版の記録（section_views_reader の無い記録）は、断面の図の題を読んでいないので比べない（図面の文字を読み直すと入る）
- 取込が頁の中の断面の図を通りごとに読んだ記録（案件の設定 section_readings・2026-11-28 W5 の (5)）があれば、候補（確定前）と
  確かめが要る形を根拠と内訳に出し、候補があれば「描かれている」を推奨にする。数量は変えない（人が長さを答えた時だけ壁を作る）
"""
from __future__ import annotations

from collections import Counter
from src.services.reading.sections import find_reading, reading_lines

from .core import Option, Suspicion, fingerprint_of
from .drawing_words import SECTION_VIEWS_READER

KIND = "plan_sections"
LABEL = "伏図の頁の断面の図"
WALL_TYPES = ("WAL", "RWL", "HRW")   # HRW は答えで作った腰壁・立上り（両面の壁）も数える
ROLE_PLAN = "FLOOR_PLAN"


def _plan_pages(drawing: dict) -> set[int]:
    pages = set()
    for entry in drawing.get("page_roles") or []:
        if isinstance(entry, dict) and entry.get("role") == ROLE_PLAN:
            page = entry.get("page")
            if isinstance(page, int) or (isinstance(page, str) and page.isdigit()):
                pages.add(int(page))
    return pages


def plan_sections(drawings: list[dict], records: dict[str, dict], members: list[dict],
                  floors: list[dict], section_readings: list[dict] | None = None) -> tuple[list[Suspicion], list[dict]]:
    """伏図の頁の断面の図があり、その頁の部材の階と 1 つ上の階に壁が 0 枚の頁を聞く。疑いと、確かめた項目の一覧を返す。
    section_readings は取込が断面の図を通りごとに読んだ記録（案件の設定・reading/sections.py）。その頁の読みがあれば、
    候補（確定前）と確かめが要る形を根拠と内訳に出し、候補があれば「描かれている」を推奨にする（数量は変えない・
    部材になるのは人が長さと高さを答えた時だけ。指紋は読みで変えない＝答えた問いを読み直しで開き直さない）"""
    checks: list[dict] = []
    suspicions: list[Suspicion] = []
    floor_names = {str(f.get("id")): str(f.get("name") or "") for f in floors}
    ordered = [str(f.get("id")) for f in sorted(floors, key=lambda f: float(f.get("elevation") or 0.0))]
    above = {low: high for low, high in zip(ordered, ordered[1:])}
    walls_by_floor = Counter(str(m.get("floor_id")) for m in members if m.get("type") in WALL_TYPES)
    old = 0
    for drawing in drawings:
        drawing_id = str(drawing.get("id"))
        record = records.get(drawing_id)
        if record is None:
            continue   # 未読・読めない図面は「図面の文字の手がかり」の見張りが出す
        if record.get("section_views_reader") != SECTION_VIEWS_READER:
            old += 1
            continue
        name = str(drawing.get("filename") or "")
        plan_pages = _plan_pages(drawing)
        for page_key, entry in sorted((record.get("pages") or {}).items(), key=lambda kv: int(kv[0])):
            views = entry.get("section_views") if isinstance(entry, dict) else None
            if not views:
                continue
            page = int(page_key)
            target = f"{name} の {page} 頁"
            if page not in plan_pages and "伏図" not in str(entry.get("title") or ""):
                checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                                   detail="伏図の頁でない（断面図・軸組図の頁は別の読みで壁を拾う）"))
                continue
            shown = "・".join(views) + (f" ほか {entry['section_views_omitted']} 個" if entry.get("section_views_omitted")
                                        else "")
            page_members = [m for m in members if str(m.get("source_drawing_id")) == drawing_id
                            and str(m.get("source_page")) == str(page)]
            if not page_members:
                checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                                   detail=f"断面の図 {shown} があるが、この頁から作った部材が無い（階が決まらない）"))
                continue
            floor_ids = sorted({str(m.get("floor_id")) for m in page_members})
            looked = list(dict.fromkeys(floor_ids + [above[f] for f in floor_ids if f in above]))
            walls = sum(walls_by_floor[f] for f in looked)
            floors_text = "・".join(floor_names.get(f) or f for f in floor_ids)
            looked_text = "・".join(floor_names.get(f) or f for f in looked)
            reading = find_reading(section_readings, drawing_id, page)
            said = reading_lines(reading) if reading else None
            read_text = (f"・断面の読みの候補 {said['candidates']}・確かめが要る形 {said['questions']}" if said else "")
            if walls:
                checks.append(dict(watch=KIND, label=LABEL, target=target, result="ok",
                                   detail=f"断面の図 {shown}・同じ階と 1 つ上の階（{looked_text}）の壁 {walls} 枚{read_text}"))
                continue
            read_evidence = said["evidence"] if said else "ソフトは頁の中の断面の図を読んでいません。"
            suspicions.append(Suspicion(
                key=f"{KIND}:{drawing_id}:{page}", kind=KIND,
                title=f"伏図の頁に断面の図（{shown}）があるのに、壁が 1 枚もありません（{floors_text}）",
                location={"drawing": name, "page": page, "floors": [floor_names.get(f) or f for f in floor_ids]},
                evidence=(f"{target}（伏図）に断面の図の題 {shown} があります。{read_evidence}"
                          f"この頁から作った部材 {len(page_members)} 個の階と 1 つ上の階（{looked_text}）に、壁が 0 枚です。"
                          "小さな建物では、基礎梁の上の腰壁・立上りが、断面の図に「土間の上に立つ細い四角と高さの寸法」だけで"
                          "描かれ、伏図には線も符号も無いことがあります（高さは断面から、長さは伏図の通りの長さから数えます）。"
                          "渡されていない別の図面（矩計図・意匠図）にだけあることもあります（描き方 49）"),
                low_m2=None, high_m2=None, handling="ask",
                question=("断面の図か、別の図面（矩計図・意匠図）に、基礎梁・基礎の上に立つ腰壁や立上り（鉄筋コンクリートの壁）"
                          "はありますか"),
                options=(Option("add", "描かれている（下の欄に長さと高さを入れて壁を作る）", resolves=False),
                         Option("elsewhere", "この頁には無いが、別の図面にある（下の欄に長さと高さを入れて壁を作る）",
                                resolves=False),
                         Option("none", "どの図面にも無い（腰壁・立上りの無い建物）", resolves=True,
                                condition="伏図の頁の断面の図とほかの図面に、型枠の要る腰壁・立上りは無いものとした"),
                         Option("separate", "別途（この見積に含めない）", resolves=True,
                                condition="伏図の頁の断面の図に描かれた腰壁・立上りは別途")),
                # 読みに候補（線で裏付けた腰壁・立上りの形）があれば「描かれている」を推奨にする。無ければ推奨なし
                # （描かれているかは図面を見ないと分からない）
                recommended="add" if said and said["candidates"] else None, convention=49,
                details=said["details"] if said else (),
                # 階・長さ・高さ・厚さを答えて腰壁・立上りを作る口（api/watch.py・watches/section_walls_fix.py）。
                # floors は答えの欄の階の初めの選び（この頁の部材の階）
                fix={"walls": True, "floors": floor_ids},
                fingerprint=fingerprint_of([KIND, drawing.get("content_sha256") or drawing_id, page, list(views),
                                            floor_ids])))
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="suspect",
                               detail=f"断面の図 {shown}・同じ階と 1 つ上の階（{looked_text}）の壁 0 枚{read_text}"))
    if old:
        checks.append(dict(watch=KIND, label=LABEL, target="前の版の記録", result="skipped",
                           detail=f"図面 {old} 件の文字の記録は断面の図の題を読んでいない（「図面の文字を読む」で読み直すと確かめる）"))
    return suspicions, checks
