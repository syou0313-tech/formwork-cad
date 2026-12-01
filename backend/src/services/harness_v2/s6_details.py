"""建具表、開口、階段、小物、地盤面の証拠を扱う。"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict

from . import ai_roles
from . import s3_lists as tables
from . import s3_stage as schedules
from . import s6_geometry as geometry

JOINERY_HEADINGS = {
    "建具記号": "記号", "符号": "記号", "記号": "記号",
    "建具名称": "名称", "名称": "名称", "品名": "名称",
    "幅": "幅", "内法幅": "幅", "W": "幅",
    "高さ": "高さ", "内法高さ": "高さ", "H": "高さ",
    "個数": "個数", "数量": "個数", "本数": "個数",
    "姿図": "姿図", "姿": "姿図",
}
JOINERY_SYMBOL = re.compile(r"([A-Z]+)[- ]*\d+[A-Z0-9-]*")
JOINERY_PREFIXES = {"AW": "窓", "SW": "窓", "AD": "ドア・出入口", "SD": "ドア・出入口", "WD": "ドア・出入口"}
JOINERY_NAMES = {
    "窓": "窓", "サッシ": "窓", "ドア": "ドア・出入口", "扉": "ドア・出入口",
    "シャッター": "シャッター・大きな出入口",
    "ガラリ": "換気口・ガラリ・点検口などの小さな開口", "点検口": "換気口・ガラリ・点検口などの小さな開口",
}
GROUND_SLOPE_LIMIT = 0.3
STAIR_TAG = re.compile(r"(?<![A-Z0-9])ST[ -]?\d+[A-Z]?(?![A-Z0-9])")


def stair_dimensions(text):
    raw = unicodedata.normalize("NFKC", text)
    patterns = {
        "段数": r"(?:段数\s*[:=]?\s*(\d+)|(\d+)\s*段)",
        "踏面_mm": r"踏面\s*[:=]?\s*(\d+(?:\.\d+)?)",
        "蹴上_mm": r"蹴上(?:げ)?\s*[:=]?\s*(\d+(?:\.\d+)?)",
        "幅_mm": r"(?:階段幅|有効幅)\s*[:=]?\s*(\d+(?:\.\d+)?)",
    }
    values = {}
    for key, pattern in patterns.items():
        found = re.search(pattern, raw)
        if found:
            amount = next(g for g in found.groups() if g is not None)
            values[key] = int(amount) if key == "段数" else float(amount)
    return values


def _table_header(table):
    kinds = {JOINERY_HEADINGS.get(tables._norm(cell.text)) for cell in table.physical_cells()}
    return {"記号", "幅", "高さ", "個数"} <= kinds


def joinery_number(text, *, count=False):
    whole = r"(?:\d+|\d{1,3}(?:,\d{3})+)"
    expression = whole + (r"(?:個|本)?" if count else r"(?:\.\d+)?(?:MM)?")
    normalized = tables._norm(text)
    if not re.fullmatch(expression, normalized):
        return None
    number = float(re.sub(r"(?:個|本|MM)$", "", normalized).replace(",", ""))
    return number if math.isfinite(number) and number > 0 else None


def _joinery_cell_request(raw, symbol, heading, box):
    number = f"Q5-S6-p{raw.page}-" + "-".join(f"{v:g}" for v in box)
    return {"型": "Q5", "番号": number, "頁": raw.page, "切り出し_pt": box,
               "符号": symbol, "列の見出し": heading,
               "問い": ai_roles.spec("Q5")["prompt"].splitlines()[0].replace("{符号}", symbol)
               .replace("{列の見出し}", heading) + "\nこの升目の文字を見えたとおり答えてください。"}


def read_joinery_cell(raw, symbol, heading, box, reader):
    """建具表では型を借り、確認できた升目の字面だけを受ける。"""
    request = _joinery_cell_request(raw, symbol, heading, box)
    reply = reader(request)
    trace = {"型": "Q5", "番号": request["番号"], "答え": reply}
    if ai_roles.shape_problem("Q5", reply) or not reply["見えた文字"].strip() or not reply["根拠"].strip():
        return "", trace
    return reply["見えた文字"], trace


def joinery_table(raw, bounds=None, *, reader=None):
    """建具表の升目と姿図の位置を保存し、幅・高さの文字をそのまま残す。"""
    work = []
    for table in tables.find_tables(raw, bounds, has_heading=_table_header):
        for row in range(table.rows):
            columns = {
                JOINERY_HEADINGS[tables._norm(table.at(row, col).text)]: col
                for col in range(table.columns)
                if tables._norm(table.at(row, col).text) in JOINERY_HEADINGS
            }
            if not {"記号", "幅", "高さ", "個数"} <= columns.keys():
                continue
            for index in range(row + 1, table.rows):
                cells = {name: table.at(index, col) for name, col in columns.items()}
                raw_symbol = cells["記号"].text
                symbol = tables._norm(raw_symbol)
                if not JOINERY_SYMBOL.fullmatch(symbol) and not any(
                    cell.text.strip() for heading, cell in cells.items() if heading != "記号"
                ):
                    continue
                work.append((cells, raw_symbol, symbol))
                prefetch = getattr(reader, "prefetch", None)
                if prefetch:
                    for key in ("名称", "幅", "高さ", "個数"):
                        if key in cells and not cells[key].text.strip():
                            prefetch(_joinery_cell_request(raw, symbol, key, cells[key].bbox_pt))
    result = []
    for cells, raw_symbol, symbol in work:
        text = {key: cell.text for key, cell in cells.items()}
        attempts = []
        if reader:
            for key in ("名称", "幅", "高さ", "個数"):
                if key in cells and not text[key].strip():
                    text[key], attempt = read_joinery_cell(raw, symbol, key, cells[key].bbox_pt, reader)
                    attempts.append(attempt)
        width, height, count = (joinery_number(text[key], count=key == "個数")
                                for key in ("幅", "高さ", "個数"))
        bounds = geometry.planar.box_of([p for cell in cells.values() for p in geometry.planar.corners(cell.bbox_pt)])
        result.append({
            "記号": symbol if JOINERY_SYMBOL.fullmatch(symbol) else None, "記号の原文": raw_symbol,
            "記号の位置_紙pt": cells["記号"].bbox_pt, "個数の原文": text["個数"],
            "名称": text.get("名称"), "幅の原文": text["幅"], "高さの原文": text["高さ"],
            "幅_mm": width, "高さ_mm": height, "個数": int(count) if count and count == int(count) else None,
            "姿図の位置_紙pt": cells["姿図"].bbox_pt if "姿図" in cells else None,
            "切り出し": {"頁": raw.page, "bbox_紙pt": bounds},
            **({"AI の試行": attempts, "出どころ": "AI:Q5"} if attempts else {}),
        })
    return result


def joinery_counts(rows, marks):
    occurrences = Counter(row["記号"] for row in marks)
    table = defaultdict(list)
    for row in rows:
        table[row["記号"]].append(row["個数"])
    return {code: (occurrences[code], table[code][0] if len(table[code]) == 1 else None)
            for code in sorted(occurrences.keys() | table.keys())}


def joinery_kind(row, meanings):
    code = JOINERY_SYMBOL.fullmatch(row["記号"])
    prefix = code[1] if code else None
    name = row.get("名称") or ""
    kinds = {
        entry["意味"] for entry in meanings
        if entry.get("種類") == "建具" and entry.get("状態") == "確定"
        and entry.get("言い回し") in (prefix, name)
        and entry.get("意味") in ai_roles.spec("Q14")["choices"][:-1]
    }
    kinds.update(JOINERY_NAMES[key] for key in JOINERY_NAMES if key in name)
    if prefix in JOINERY_PREFIXES:
        kinds.add(JOINERY_PREFIXES[prefix])
    return (next(iter(kinds)) if len(kinds) == 1 else None), prefix


def ask_joinery(number, row, wall, counts, judge):
    if not judge or not row.get("切り出し") or not wall:
        return None, []
    spec = ai_roles.spec("Q14")
    _, prefix = joinery_kind(row, ())
    request = {
        "型": "Q14", "番号": f"Q14-{number}", "役": spec["role"], "問い": spec["prompt"],
        "選択肢": spec["choices"], "見せる図": row["切り出し"], "壁の切り出し": wall,
        "資料": {"幅": row["幅の原文"], "高さ": row["高さの原文"], "記号の頭の字": prefix},
    }

    def validate(answer):
        shape = ai_roles.shape_problem("Q14", answer)
        if shape:
            return shape, None
        if any(answer[k] != request["資料"][k] for k in ("幅", "高さ", "記号の頭の字")):
            return None, "建具表の文字と一字一句合わない"
        if counts[0] != counts[1]:
            return None, "建具表と伏図の個数が合わない"
        return None, None

    return schedules._ask(judge, "Q14", request, validate, {})


def wall_opening(row, vertical_ring, *, limit_mm2=geometry.OPENING_LIMIT_MM2):
    w, h = row.get("幅_mm"), row.get("高さ_mm")
    if not all(tables._positive_number(value) for value in (w, h)) or vertical_ring is None:
        return None
    return geometry.opening(w * h, geometry.ring_edges(geometry.Polygon(vertical_ring)), row.get("記号", "壁"),
                            limit_mm2=limit_mm2, faces=2)


def stair_faces(count, tread, rise, width, height_check, length_check, sides, *, waist_mm=None,
                tolerance=geometry.TOLERANCE_MM):
    if type(count) is not int or count <= 0 or not all(tables._positive_number(n) for n in (tread, rise, width)):
        return None
    run, height = count * tread, count * rise
    slope = math.hypot(run, height)
    side_profile = count * tread * rise / 2
    if waist_mm is not None:
        side_profile += slope * waist_mm
    measured = {
        "底面": slope * width, "踏面": run * width, "蹴上": height * width,
        "ささら": side_profile * sum(sides.get(side) == "小口" for side in ("左", "右"))
        if all(sides.get(side) not in (None, "不明") for side in ("左", "右")) else None,
    }
    return {
        "段数": count, "踏面_mm": tread, "蹴上_mm": rise, "幅_mm": width,
        "平面の長さ_mm": run, "高さ_mm": height, "面積_mm2": measured,
        "側面の接続": {side: sides.get(side) or "不明" for side in ("左", "右")},
        "寸法の照合": height_check is not None and length_check is not None
        and abs(height - height_check) <= tolerance and abs(run - length_check) <= tolerance,
    }


def small_part(section, length_mm, basis):
    if not section or not tables._positive_number(length_mm) or not basis:
        return None
    if any(not tables._positive_number(row.get("長さ_mm")) or type(row.get("型枠あり")) is not bool for row in section):
        return None
    areas = defaultdict(float)
    for edge in section:
        if edge["型枠あり"]:
            areas[edge["面"]] += edge["長さ_mm"] * length_mm
    return {"長さ_mm": length_mm, "断面の記録": basis, "面積_mm2": dict(areas)}


def ground_face(kind, face, against, *, note=None, adjacent=False, slope=None, slope_limit=GROUND_SLOPE_LIMIT):
    if note in ("地山打ち", "捨て型枠", "型枠あり", "型枠なし"):
        return note in ("捨て型枠", "型枠あり"), "注記"
    if adjacent is not False:
        return None, "隣地の確認待ち"
    if against not in ("地盤", "捨てコンクリート"):
        return None, "接する物の確認待ち"
    if face == "底面":
        return False, "基準の既定"
    if face == "斜面" and kind in ("独立基礎", "布基礎"):
        return (slope > slope_limit, "基準の既定") if slope is not None else (None, "勾配の確認待ち")
    if face == "側面" and kind in ("基礎", "独立基礎", "布基礎", "基礎の上の台", "基礎梁", "地中梁"):
        return True, "基準の既定"
    return None, "面の区分の確認待ち"
