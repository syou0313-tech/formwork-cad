"""D72 の試行。保存記録と確かめ済みの入力で、柱 1 本の受け渡しを調べる。"""

from __future__ import annotations

import math
import re
from types import SimpleNamespace

from ...utils.jis_round import jis_round
from ..estimation_service import EstimationService
from . import s0_intake as s0
from . import s1_page_roles as s1
from . import s3_lists as s3


def _confirmed(record):
    return record.get("状態") == "確定" and record.get("確かめ") != "通らない"


def _numbers(values, count):
    return (
        isinstance(values, (list, tuple))
        and len(values) == count
        and all(type(value) in (int, float) and math.isfinite(value) for value in values)
    )


def _intersection(lines):
    """2-1 の確かめ済みの線を受け、直交して線分の上で交わる所だけを返す。"""
    if (
        not isinstance(lines, (tuple, list))
        or len(lines) != 2
        or not all(_numbers(line, 4) for line in lines)
    ):
        return None
    vertical = [line for line in lines if line[0] == line[2] and line[1] != line[3]]
    horizontal = [line for line in lines if line[1] == line[3] and line[0] != line[2]]
    if len(vertical) != 1 or len(horizontal) != 1:
        return None
    x, ymin, _, ymax = vertical[0]
    xmin, y, xmax, _ = horizontal[0]
    if min(xmin, xmax) <= x <= max(xmin, xmax) and min(ymin, ymax) <= y <= max(ymin, ymax):
        return [x, y]
    return None


def _table_raw(page):
    """0-9 の図・塊ごとの保存座標を、3-1 が受ける頁の pt に戻す。"""
    if page.get("unread") or page.get("error") or not page.get("size_pt"):
        return None
    raw = s0.PageRaw(page["page"], tuple(page["size_pt"]))
    for region in [*page.get("figures", ()), *page.get("blocks", ())]:
        data = region.get("data")
        if not data:
            continue
        if (region.get("data_unit") or "").startswith("紙の上の mm"):
            ratio = s0.PT_MM
        elif region.get("state") == "確定" and region.get("mm_per_pt"):
            ratio = region["mm_per_pt"]
        else:
            return None
        raw.segments.extend(
            tuple(v / ratio for v in line[:4]) + (line[4] / s0.PT_MM, *line[5:])
            for line in data["lines"]
        )
        raw.words.extend(
            {
                "text": word["text"],
                "bbox": [v / ratio for v in word["bbox_mm"]],
                "dir": word["dir"],
                "size": word["size_mm"] / s0.PT_MM,
            }
            for word in data["texts"]
        )
    counts = page.get("counts", {})
    if (len(raw.segments), len(raw.words)) == (counts.get("lines"), counts.get("words")):
        return raw
    return None


def _record_chain(records, roots):
    chain, missing = {}, set()
    pending = list(roots)
    while pending:
        number = pending.pop()
        if number in chain or number in missing:
            continue
        if number not in records:
            missing.add(number)
            continue
        record = records[number]
        chain[number] = record
        pending.extend(record["頼った値"])
    return list(chain.values()), sorted(missing)


def _free_sides(contacts, box):
    """隣接する部材を渡さずに計算できると証明された四側面だけを受ける。"""
    x0, y0, x1, y1 = box
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    expected = {frozenset((a, b)) for a, b in zip(corners, corners[1:] + corners[:1])}
    edges = contacts.get("辺ごとの接する物", [])
    if len(edges) != len(expected):
        return False
    found = set()
    for entry in edges:
        edge = entry.get("辺", [])
        if (
            entry.get("接する物") != "小口"
            or len(edge) != 2
            or not all(_numbers(p, 2) for p in edge)
        ):
            return False
        found.add(frozenset(tuple(p) for p in edge))
    return found == expected


def run_column(truth, pages, saved_records, *, figure_number, text_index, evidence=None):
    """図の文字 1 件を選び、最初につながらない段で止まる。

    evidence は 2-1〜2-4 の通り芯（axes）、5-1・5-3 と 2-5 の柱位置（position）、
    2-10 の高さ台帳（levels）、7-3 で選んだ上の梁（beam）、6-9b の辺（contacts）。
    いずれも前段の確かめ済み D16 記録を受ける口で、その読取りを代行しない。
    通り芯・柱の四角・辺は実寸 mm、頁の左上原点。高さは 1 階 FL 基準の mm。
    """
    evidence = evidence or {}
    result = {"stages": [], "holes": [], "row": None}
    stages, holes = result["stages"], result["holes"]
    records = {record["番号"]: record for record in saved_records}
    prefix = f"{figure_number}-thin-{text_index}"

    def hole(route, step, field, reason):
        holes.append({"route": route, "step": step, "field": field, "reason": reason})

    def add(stage, name, target, value, source, rules, reason, basis, depends):
        record = s0.make_record(
            f"{prefix}-{name}",
            target,
            value,
            "確定",
            source,
            rules,
            reason,
            page=basis["頁"],
            bbox_mm=basis["bbox_mm"],
            check="通った",
            depends=depends,
        )
        record["段"] = stage
        records[record["番号"]] = record
        return record

    match = next(
        (
            (page, f)
            for page in truth["pages"]
            for f in page.get("figures", ())
            if f["number"] == figure_number
        ),
        None,
    )
    actual_id = f"{figure_number}-actual"
    actual = records.get(actual_id, {})
    if match is None or not _confirmed(actual):
        hole("S0→S2", "2-1", "値／状態", "選んだ図の実寸化を確かめた記録がない")
        return result
    source_page, figure = match
    words = (figure.get("data") or {}).get("texts", [])
    scale = figure.get("mm_per_pt")
    if (
        figure.get("state") != "確定"
        or (figure.get("data_unit") or "").startswith("紙の上の mm")
        or not _numbers([scale], 1)
        or scale <= 0
        or not 0 <= text_index < len(words)
    ):
        hole("S0→S2", "2-1", "値／根拠の位置.bbox_mm", "実寸 mm の図と選んだ文字を結べない")
        return result
    word = words[text_index]
    symbol, word_box = word["text"].strip(), word.get("bbox_mm")
    if not symbol or not _numbers(word_box, 4):
        hole("S0→S2", "2-1", "値／根拠の位置.bbox_mm", "選んだ文字と実寸位置がそろわない")
        return result
    stages.append("S0")

    page = next((p for p in pages if p["page"] == source_page["page"]), {})
    plan = next((f for f in page.get("図", ()) if f.get("s0") == figure_number), {})
    role_id, floor_id = f"{plan.get('number')}-split", f"{plan.get('number')}-floor"
    if (
        page.get("使う") is not True
        or page.get("版の保留")
        or plan.get("読む") is not True
        or plan.get("答え待ち")
        or plan.get("役目") not in s1.PLAN_ROLES
        or plan.get("役目の状態") != "確定"
        or not _confirmed(records.get(role_id, {}))
    ):
        hole("S1→S2", "2-1", "値.役目", "採用できる伏図の役目の記録がない")
    floors = plan.get("階") or []
    supports = plan.get("支える柱") or []
    column_floor = re.fullmatch(r"(\d+階)の柱（頭）", supports[0]) if len(supports) == 1 else None
    if (
        plan.get("階の状態") != "確定"
        or len(floors) != 1
        or not column_floor
        or not _confirmed(records.get(floor_id, {}))
    ):
        hole("S1→S2", "2-1／7-3", "値.支える柱", "床と、頭がその床を支える階柱を一意に結べない")
    if holes:
        return result
    column_floor = column_floor.group(1)
    stages.append("S1")

    axes = evidence.get("axes", {})
    axis_value = axes.get("値") or {}
    names = axis_value.get("通り") or []
    point = _intersection(axis_value.get("線_mm") or [])
    if (
        not _confirmed(axes)
        or axes.get("段") != "S2"
        or actual_id not in axes.get("頼った値", [])
        or axis_value.get("図") != figure_number
        or len(names) != 2
        or not all(names)
        or names[0] == names[1]
        or point is None
    ):
        hole(
            "S0→S2",
            "2-1〜2-4",
            "値.通り／線_mm",
            "図の実寸化の記録につながる、名前と間隔を確かめた直交線分が 2 本そろわない",
        )
        return result
    records[axes["番号"]] = axes
    basis = {"頁": page.get("図番") or f"頁 {page['page']}", "bbox_mm": word_box}
    crossing = add(
        "S2",
        "crossing",
        "通り芯の交点",
        {"通り": names, "交点_mm": point},
        "線",
        ["D4", "D2"],
        "確かめた直交線分 2 本の交点を求めた",
        {**basis, "bbox_mm": point + point},
        [actual_id, role_id, axes["番号"]],
    )
    stages.append("S2")

    # 3-1 が仮の役目を採用しないよう、保存記録の写しから対象を選ぶ。
    list_roles = [
        {
            **p,
            "役目": p.get("役目") if p.get("役目の状態") == "確定" else None,
            "図": [f for f in p.get("図", ()) if f.get("役目の状態") == "確定"],
        }
        for p in pages
    ]
    raw_pages = {p["page"]: _table_raw(p) for p, _, _ in s3.list_pages(truth, list_roles)}
    lists = s3.run_lists(truth, list_roles, raw_pages)
    if not lists["pages"]:
        hole("S1→S3", "3-1", "値.リストの頁・図", "採用できる断面リストの頁も図もない")
        return result
    matches = [
        r for r in lists["sections"] if r["値"]["符号"] == symbol and r["値"]["階"] == column_floor
    ]
    if len(matches) != 1 or not _confirmed(matches[0]):
        hole(
            "S3→S6",
            "3-1／3-2／3-4",
            "値.符号／階／断面",
            "選んだ柱の符号と階に対応する断面を確かめた升目がない",
        )
        return result
    section = matches[0]["値"]["断面"] or {}
    width, depth = section.get("幅"), section.get("せい")
    if not _numbers([width, depth], 2) or min(width, depth) <= 0:
        hole("S3→S6", "3-2", "値.断面.幅／せい", "正の設計寸法 mm がそろわない")
        return result
    records.update((r["番号"], r) for r in lists["records"])
    stages.append("S3")

    position = evidence.get("position", {})
    pos = position.get("値") or {}
    box, origin, directions = pos.get("外形_mm"), pos.get("原点_mm"), pos.get("正の向き")
    if (
        not _confirmed(position)
        or position.get("段") != "S5"
        or crossing["番号"] not in position.get("頼った値", [])
        or (pos.get("符号"), pos.get("階"), pos.get("文字の位置_mm"))
        != (symbol, column_floor, word_box)
        or not _numbers(box, 4)
        or not _numbers(origin, 2)
        or not _numbers(directions, 2)
        or any(abs(d) != 1 for d in directions)
    ):
        hole(
            "S2・S5→S6",
            "2-5／5-1／5-3／6-10",
            "値.外形_mm／原点_mm／正の向き",
            "選んだ交点と符号の柱の四角・片寄りを、建物座標へ移す根拠が足りない",
        )
        return result
    x0, y0, x1, y1 = box
    if (
        not x0 <= point[0] <= x1
        or not y0 <= point[1] <= y1
        or abs(x1 - x0 - width) > s0.ACTUAL_TOLERANCE_MM
        or abs(y1 - y0 - depth) > s0.ACTUAL_TOLERANCE_MM
    ):
        hole(
            "S3・S5→S6",
            "5-1／5-3／6-10",
            "値.外形_mm／断面",
            "柱の四角が交点に載らないか、外形と断面の寸法が合わない（D8）",
        )
        return result
    center = [
        ((x0 + x1) / 2 - origin[0]) * directions[0],
        ((y0 + y1) / 2 - origin[1]) * directions[1],
    ]
    records[position["番号"]] = position
    shape = add(
        "S6",
        "shape",
        "柱の断面と位置",
        {
            "符号": symbol,
            "階": column_floor,
            "幅_mm": width,
            "奥行_mm": depth,
            "建物の中心_mm": center,
        },
        "リスト",
        ["D8", "D23"],
        "升目の断面寸法と、伏図の外形・建物の原点で柱の位置を結んだ",
        {**basis, "bbox_mm": box},
        [crossing["番号"], matches[0]["番号"], position["番号"], floor_id],
    )
    stages.append("S6")

    levels = evidence.get("levels", {})
    level = levels.get("値") or {}
    storey, fl, bottom = (level.get(k) for k in ("階高_mm", "階FL_mm", "下端_mm"))
    if (
        not _confirmed(levels)
        or levels.get("段") != "S2"
        or level.get("階") != column_floor
        or level.get("上の階") != floors[0]
        or level.get("基準") != "1階FL"
        or not _numbers([storey, fl, bottom], 3)
        or storey <= 0
        or bottom != fl
    ):
        hole(
            "S2→S7",
            "2-10／7-3",
            "値.階高_mm／階FL_mm／下端_mm",
            "柱の階の階高と同じ高さ基準での下端・階 FL がそろわない",
        )
    beam = evidence.get("beam", {})
    upper = beam.get("値") or {}
    beam_section = next(
        (r for r in lists["sections"] if r["番号"] == upper.get("リストの記録")),
        {},
    )
    beam_section_value = beam_section.get("値") or {}
    beam_depth = (beam_section_value.get("断面") or {}).get("せい")
    if (
        not _confirmed(beam)
        or beam.get("段") != "S7"
        or upper.get("柱") != position["番号"]
        or upper.get("階") != floors[0]
        or not _confirmed(beam_section)
        or not upper.get("符号")
        or upper["符号"] != beam_section_value.get("符号")
        or beam_section_value.get("階") is not None
        or not _numbers([beam_depth], 1)
        or beam_depth <= 0
    ):
        hole(
            "S3・S6→S7",
            "7-3",
            "値.上の階の梁／断面.せい",
            "この柱の上に架かる梁とリストの共通断面のせいを結べない",
        )
    if holes:
        return result
    height = storey - beam_depth
    if height <= 0:
        hole("S7→S11", "7-3／11-1", "値.柱の高さ_mm", "階高から梁のせいを引いた高さが正でない")
        return result
    records.update((r["番号"], r) for r in (levels, beam))
    height_record = add(
        "S7",
        "height",
        "柱の高さ",
        {"柱の高さ_mm": height, "階FL_mm": fl, "下端_mm": bottom},
        "リスト",
        ["D10", "D30"],
        "高さの台帳の階高から、上に架かる梁のせいを引いた",
        basis,
        [shape["番号"], levels["番号"], beam["番号"], beam_section["番号"]],
    )
    stages.append("S7")

    contacts = evidence.get("contacts", {})
    if (
        not _confirmed(contacts)
        or contacts.get("段") != "S6"
        or (contacts.get("値") or {}).get("柱") != position["番号"]
        or not _free_sides(contacts, box)
    ):
        hole(
            "S6→S11",
            "6-9b／11-1",
            "辺ごとの接する物",
            "柱の四側面が小口である記録がそろわず、接続控除なしで計算できない",
        )
        return result
    records[contacts["番号"]] = contacts
    roots = [shape["番号"], height_record["番号"], contacts["番号"]]
    chain, missing = _record_chain(records, roots)
    if missing:
        hole("S0〜S7→S11", "11-1／11-3", "頼った値", f"参照先の記録がない（{', '.join(missing)}）")
        return result
    if not page.get("図番"):
        hole("S1→S11", "11-3", "根拠の位置.頁", "柱の明細行に載せる採用図の図番がない")
        return result

    mm_per_m = 1000
    # 製品の pos_z は階 FL から部材中心までの m。ここでは計算用の一時オブジェクトだけを作る。
    member = SimpleNamespace(
        id=prefix,
        name=symbol,
        pos_x=center[0] / mm_per_m,
        pos_y=center[1] / mm_per_m,
        pos_z=(bottom - fl + height / 2) / mm_per_m,
    )
    calculated = EstimationService._calc_column(
        member,
        width / mm_per_m,
        height / mm_per_m,
        depth / mm_per_m,
        [],
    )
    if calculated.has_error or not math.isfinite(calculated.net_area):
        hole("S11→帳票", "11-1／11-2", "値／確かめ", "製品の柱計算が使える面積を返さなかった")
        return result
    area = jis_round(calculated.net_area, 2)
    line = add(
        "S11",
        "area",
        "柱の型枠面積",
        area,
        "リスト",
        ["D16", "D53"],
        "現行の柱計算で、記録にある断面・高さ・四側面の接続を使った",
        basis,
        roots,
    )
    result["row"] = {
        **line,
        "部材": symbol,
        "階": column_floor,
        "図番": page["図番"],
        "単位": "㎡",
        "計算根拠": calculated.reasons,
        "根拠の鎖": chain,
    }
    stages.append("S11")
    return result
