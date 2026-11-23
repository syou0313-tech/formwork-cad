"""壁の質問の答えから 1 枚の壁＋開口を作れるかを、人の答えの区間ごとに数える（答えの棚の道具・残作業 04 の 3 段目・2026-11-18）。

読むだけ（DB へ書かない・網なしの使い捨てのコンテナの中で動かす）。製品の 3 つの部品を、計算後の DB の写しと図面の写しに当てる:
  1. 製品の図面の文字の読み（`watches/drawing_words.read_drawing`）で、伏図の壁の候補の帯を読む
     （取込の対応 `page_frames` と符号表 `schedule_from_rows` は写しの行から作る。読取の記録は製品と同じ形）
  2. 人の答え（軸組図を人が読んだ walls-*-elevations.json）の区間ごとに、帯が区間の長さの 5 割以上を覆うかを
     `wall_band_product_score.py` と同じ数え方で見る（「腰壁 139/140」の数え方）
  3. 覆う区間は、帯の中心（頁の位置 → 取込の対応で図の座標 m）と、区間の両端の通りの図の座標（取込の対応の
     model_x・model_y）と、帯の厚さ（符号表の厚さの窓）で区間を作り、人の答えの種類と高さを答えにして
     `wall_answer_build.build_wall_from_answer` を呼ぶ。作れる・聞く（理由の符号ごと）を数える

2026-11-19〜（決まり先行方式の段A の A-1）: 部材の箱・階ごとの分け方・区間の作り方・腰壁面の増打ちは、製品の
`backend/src/services/wall_sections.py`（column_shifts・member_boxes・story_boxes・wall_section・build_section）を呼ぶ。
下に書いた決めはその模組の決めと同じ。区間の両端と通り芯の位置は製品の通り（取込の対応の model_x・model_y）だけから取り、
無ければ no_model_grid として数える（前は人が測った通り grid-pNN.json で埋めていた）。人の測った通りは、答えの区間に
帯が当たるかの数え（帯を選ぶ）だけに使う。

部材の箱（絶対座標）: 部材の箱（pos は中心・`estimation_service._member_box` と同じ）に階の高さを足す。
柱は、計算後の写しに記録された最下階の柱の決め（根拠の行 lowest_column の最新）で下端を延ばす（積算式 A と同じ）。
柱（COL）・壁（WAL）・横の部材（床板・梁・基礎梁・基礎）に分け、横の部材は、帯の頁の階の高さと次の階の高さの
中ほどより下にある物（上端が中ほど以下）を「下」、上にある物（下端が中ほど以上）を「上」として渡す（階の中ほどを
またぐ横の部材は渡さない・数を残す）。

腰壁面の増打ち（--thicken note・既定・2026-11-18〜）: 腰壁面の帯は、その通り芯をまたぐ柱と、壁の向きに走る梁（大梁・小梁・基礎梁）を、
注記の腰壁面まで増打ちした物として `thicken_to_wall_face` で延ばしてから渡す（描き方の知識 32）。--thicken none は前の数え方。
見張り「床の埋め」の直しで作った立上り（部材の種類は基礎梁・名前「増打ち」・properties.watch_fill.part="upstand"・基礎梁の天端から
床板の下まで）は、注記の「柱梁」ではないので延ばさない（--upstand keep・既定・2026-11-19〜・計画 §19）。延ばすと、内側の床板ごとに違う
床板の下端（−150・−160・−200・−250）が外周の壁の下に出て「高さが変わる下」に見えた。--upstand thicken は前の数え方。
高さが変わる区間の中身（2026-11-19〜・読むだけ）: 聞く行の level_parts に、面の高さごとの部材の種類（増打ちで延ばした物は「+」・立上りは UPS）。

柱の足元（--stand feet・既定・2026-11-18〜）: 一番低い階より上の階の柱は、`stand_columns_on_feet` で、同じ階の中の足元の
床板・梁の天端（FL−10 の床板など）まで下端を下げてから渡す（最下階の柱の決めの 4・5 と同じ足元）。--stand none は前の数え方。

接する幅のすき間（2026-11-18〜・関数の決め）: 上下の面の切れ端が接する幅（2.25mm）より細い時は面が続いているとみなす。
作れた行の bridged と聞く行の gaps に、切れ端ごとの位置・長さ・幅・細いか（thin）を出す。

階の中（--story within・既定・2026-11-18〜）: 壁の下は天端が 1 つ下の階の高さ＋接する幅より上、上は下端が次の階の高さ−接する幅
より下の部材だけを `members_in_story` で渡す（境は `story_bounds`。1 つ下が一番低い基礎の階なら下は絞らない）（1 階分離れた面を拾わず「下が無い・上が無い」として聞く）。外した数は pages の
out_of_story に残す。--story all は前の数え方。

下が無い・上が無いの中身（2026-11-18〜・読むだけ）: 聞く行の near に、その階の中で区間の長さと重なる横の部材のうち、厚さの向きに
壁から --reach-mm 以内の物（in_story・全長に並ぶ物を先に 3 つ。種類・すき間 gap_mm・壁の内側〈grid〉か外〈out〉か・面の高さの
階からの差 face_mm・区間を覆う割合 along）と、階の境で外した部材のうち真下・真上の物（other_story）を出す。作る値・理由は変えない。

答えの高さ: 答えの区間に height_mm があればそれ、無ければ --default-koshi-mm（岐阜の答えの kinds の「床から 650」）。
垂壁は height_mm（全部の区間にある）。全高は高さを使わない。垂壁は梁の下から。
腰壁の高さの基準（--koshi-from・2026-11-18〜・計画 §18）: 既定 floor＝その階の FL（関数の既定・軸組図の寸法の書き方）。
bottom は前の数え方（壁の下端から）。要約の koshi_datum に、作れた腰壁の壁の下端の FL からの差（mm）ごとの区間の数と、
基準を FL にしたことで開口の下端が上がった量（mm）ごとの数を出す。

使い方（網なし・製品のコードは読むだけで載せる）:
  docker run --rm --network none --memory 3g -v <作業ツリー>/backend:/app:ro -v <作業ツリー>/docs/verification/answer-shelf:/tool:ro \\
    -v ~/backups/formwork-cad/answer-shelf:/shelf:ro -v <出力の置き場>:/out -w /app -e PYTHONDONTWRITEBYTECODE=1 \\
    --entrypoint python formwork-cad-backend:constraints-check-20261110 /tool/wall_build_check.py \\
    --dump /shelf/snapshots/structural-set-2093/<計算後の写し>.sql.gz --project d90de039-d6ae-4a39-98f6-613a1f4a38f0 \\
    --pdf /shelf/drawings/structural-set-2093/files/drawings/<案件>/<図面>.pdf --answers /shelf/answers/structural-set-2093 \\
    38:walls-1f-elevations.json:grid-p38.json 39:walls-2f-elevations.json:grid-p39.json \\
    40:walls-3f-elevations.json:grid-p40.json 41:walls-4f-elevations.json:grid-p41.json --out /out/wall-build.json
出力: 要約（数だけ・公開の記録へ写してよい）を標準出力に、区間ごとの行（通りの名前・座標・答えの高さ）を --out に（非公開の置き場へ）。
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, "/app")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from wall_band_product_score import _line_at, _overlap, bands_in_pt  # noqa: E402

TABLES = ("public.floors", "public.members", "public.drawings", "public.member_schedules", "public.calculation_reasons")
KIND_MAP = {"腰壁": "koshi", "垂壁": "tare", "全高": "full"}


def _unescape(value: str):
    if value == "\\N":
        return None
    out, i = [], 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            nxt = value[i + 1]
            out.append({"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}.get(nxt, nxt))
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def read_dump(path: Path, project: str) -> dict[str, list[dict]]:
    """pg_dump の COPY の行から、案件の階・部材・図面・符号表を読む"""
    tables: dict[str, list[dict]] = {name: [] for name in TABLES}
    mode, cols = None, None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.startswith("COPY public."):
                name = line.split()[1]
                mode = name if name in TABLES else None
                cols = line[line.index("(") + 1:line.index(")")].split(", ")
                continue
            if line.startswith("\\."):
                mode = None
                continue
            if mode == "public.calculation_reasons" and "\tlowest_column\t" not in line:
                continue                 # 根拠の行は最下階の柱の決めだけを読む（大きいので）
            if mode:
                tables[mode].append(dict(zip(cols, (_unescape(v) for v in line.rstrip("\n").split("\t")))))
    floors = [r for r in tables["public.floors"] if r["project_id"] == project]
    floor_ids = {r["id"] for r in floors}
    return {
        "floors": floors,
        "members": [r for r in tables["public.members"] if r["floor_id"] in floor_ids],
        "drawings": [r for r in tables["public.drawings"] if r["project_id"] == project],
        "schedules": [r for r in tables["public.member_schedules"] if r["project_id"] == project],
        "column_reasons": [r for r in tables["public.calculation_reasons"] if r["project_id"] == project
                           and r["calculation_type"] == "lowest_column"],
    }


def reason_rows(reasons: list[dict]) -> list[dict]:
    """根拠の行（写しの文字）を製品の `wall_sections.column_shifts` の入力の形にする"""
    return [{"member_id": r["member_id"], "created_at": r["created_at"],
             "input_values": json.loads(r["input_values"]) if r.get("input_values") else {}} for r in reasons]


def _num(value):
    return float(value) if value not in (None, "") else None


def frame_rows(members: list[dict]) -> list[dict]:
    """page_frames の入力の形（dump_rows.py と同じ）"""
    rows = []
    for m in members:
        if not m.get("source_drawing_id"):
            continue
        rows.append({"type": m["type"], "source_drawing_id": m["source_drawing_id"],
                     "source_page": int(m["source_page"]) if m.get("source_page") else None,
                     "source_bbox": json.loads(m["source_bbox"]) if m.get("source_bbox") else None,
                     "ai_extracted": json.loads(m["ai_extracted"]) if m.get("ai_extracted") else None,
                     "pos_x": _num(m["pos_x"]), "pos_y": _num(m["pos_y"]), "floor_id": m["floor_id"],
                     "is_deleted": m.get("is_deleted") == "t"})
    return rows


def member_rows(members: list[dict]) -> list[dict]:
    """部材の行（写しの文字）を製品の `wall_sections.member_boxes` の入力の形にする"""
    out = []
    for m in members:
        try:
            props = json.loads(m.get("properties") or "{}")
        except ValueError:
            props = None
        out.append({"id": m["id"], "type": m["type"], "floor_id": m["floor_id"], "width": m.get("width"),
                    "depth": m.get("depth"), "height": m.get("height"), "pos_x": m.get("pos_x"),
                    "pos_y": m.get("pos_y"), "pos_z": m.get("pos_z"), "is_deleted": m.get("is_deleted") == "t",
                    "properties": props})
    return out


FIX_PREFIX = "slab_legend:fix:"


def slab_fix_targets(run: dict) -> dict[str, float]:
    """棚の流しの記録（runs/<時刻>/<案件>.json）の見張り「床板の天端が凡例と違う」（鍵 slab_legend:fix:<図面>:<頁>:<値>）から、
    「凡例の値に直す」を人が選んだとした時の {床板の id: 階の床からの天端 m}（2026-11-23 第 79 回）。値は鍵の末尾の「2FL-10」の
    形だけを読む（FL の前の階の名前は見ない・床板の階の床から測る＝見張りの to_m と同じ）。読めない値の鍵は入れない"""
    import re
    out: dict[str, float] = {}
    for item in ((run.get("summary") or {}).get("self_flagged") or {}).get("detail") or []:
        key = str(item.get("key") or "")
        if not key.startswith(FIX_PREFIX):
            continue
        m = re.fullmatch(r".*FL([-+])([\d,]+)", key.rsplit(":", 1)[-1])
        if not m:
            continue
        value = float(m.group(2).replace(",", "")) / 1000.0 * (-1 if m.group(1) == "-" else 1)
        for member_id in item.get("fix_ids") or []:
            out[str(member_id)] = value
    return out


def accept_slab_fixes(members: list[dict], targets: dict[str, float]) -> dict[str, int]:
    """部材の行（写しの文字）の床板の天端を targets の値にする（pos_z は中心・階の床から。高さはそのまま）。
    数（直した・同じ・行が無い）を返す。写しの部材の行を書き換える（DB へは書かない）"""
    counts = collections.Counter()
    by_id = {str(m["id"]): m for m in members}
    for member_id, top in targets.items():
        m = by_id.get(member_id)
        if m is None or m.get("height") in (None, "", "\\N") or m.get("is_deleted") == "t":
            counts["missing"] += 1
            continue
        height = float(m["height"])
        new = round(top - height / 2, 6)
        if m.get("pos_z") not in (None, "", "\\N") and abs(float(m["pos_z"]) - new) < 1e-6:
            counts["same"] += 1
            continue
        m["pos_z"] = repr(new)
        counts["fixed"] += 1
    return dict(counts)


def near_faces(section: dict, typed, *, upper: bool, elevation: float, grid_line: float | None,
               reach: float, limit: int = 3) -> list[dict]:
    """下が無い・上が無い区間の中身（2026-11-18・計画 §12）。区間の通りの間（壁の向き）と重なる横の部材のうち、
    厚さの向きに壁から reach（m）以内の物を、区間の長さの半分以上に並ぶ物を先に、壁に近い順に limit 個（直交して
    通りで止まる梁の端に、並ぶ梁が押し出されないように）。読むだけ（作る値・聞く理由は変えない）。

    gap_mm: 部材と壁の平面の矩形の厚さの向きのすき間（0 は重なる）。side: grid＝部材が壁と通り芯の間（壁の内側）、
    out＝壁より外、on＝重なる。face_mm: 下は天端・上は下端の、壁のある階の高さからの差。along: 区間の長さを覆う割合"""
    axis, lo, hi = section["axis"], *sorted((section["start"], section["end"]))
    w0, w1 = section["line"] - section["thickness"] / 2, section["line"] + section["thickness"] / 2
    inward = 0 if grid_line is None else (1 if grid_line > section["line"] else -1)
    out = []
    for t, b in typed:
        a0, a1, c0, c1 = (b.x0, b.x1, b.y0, b.y1) if axis == "x" else (b.y0, b.y1, b.x0, b.x1)
        share = _overlap(a0, a1, lo, hi) / (hi - lo) if hi > lo else 0.0
        if share <= 0.01:
            continue
        gap = max(c0 - w1, w0 - c1, 0.0)
        if gap > reach:
            continue
        mid = (c0 + c1) / 2
        side = "on" if gap == 0 else ("grid" if inward and (mid - section["line"]) * inward > 0 else "out")
        out.append({"type": t, "gap_mm": round(gap * 1000, 1), "side": side,
                    "face_mm": round(((b.z0 if upper else b.z1) - elevation) * 1000, 1),
                    "width_mm": round((c1 - c0) * 1000, 1), "along": round(min(share, 1.0), 3)})
    return sorted(out, key=lambda m: (m["along"] < 0.5, m["gap_mm"], -m["along"]))[:limit]


def level_parts(section: dict, typed_used, levels: list[dict], *, upper: bool, elevation: float,
                originals: set) -> list[dict]:
    """高さが変わる区間の中身（2026-11-19・計画 §19）。関数が返した面の高さ（levels）ごとに、その高さの面を作る部材
    （壁の平面の矩形と重なり、下は天端・上は下端がその高さ）の種類・区間を覆う割合（along・通りの間の長さに対して）・
    腰壁面の増打ちで延ばした箱か（thickened・元の箱に無い）と、高さの階の FL からの差（face_mm）。読むだけ。
    z=None（何も無い所）の割合はそのまま残す。span: 部材の壁の向きの始めと終わり（区間の始めの通りからの m・切らない。2026-11-19〜）"""
    axis, lo, hi = section["axis"], *sorted((section["start"], section["end"]))
    w0, w1 = section["line"] - section["thickness"] / 2, section["line"] + section["thickness"] / 2
    out = []
    for level in levels:
        item = {"z": level["z"], "share": level["share"],
                "face_mm": None if level["z"] is None else round((level["z"] - elevation) * 1000, 1), "parts": []}
        if level["z"] is not None:
            for t, b in typed_used:
                face = b.z0 if upper else b.z1
                a0, a1, c0, c1 = (b.x0, b.x1, b.y0, b.y1) if axis == "x" else (b.y0, b.y1, b.x0, b.x1)
                if abs(face - level["z"]) > 0.001 or _overlap(c0, c1, w0, w1) <= 0.001 or _overlap(a0, a1, lo, hi) <= 0.001:
                    continue
                item["parts"].append({"type": t, "thickened": b not in originals,
                                      "along": round(min(_overlap(a0, a1, lo, hi) / (hi - lo), 1.0), 3),
                                      "span": [round(a0 - lo, 4), round(a1 - lo, 4)]})
            item["types"] = dict(sorted(collections.Counter(
                f'{p["type"]}{"+" if p["thickened"] else ""}' for p in item["parts"]).items()))
        out.append(item)
    return out


def end_columns(section: dict, columns, originals: list) -> dict:
    """区間の両端の柱（壁の厚さの帯を横切り、端の通りの位置を中に含む柱）の壁の向きの始めと終わり（区間の始めの通りからの m）。
    関数 build_wall_from_answer の端の柱の面の探し方と同じ。thickened: 腰壁面の増打ちで延ばした箱か。読むだけ（2026-11-19・計画 §20）"""
    axis, lo, hi = section["axis"], *sorted((section["start"], section["end"]))
    w0, w1 = section["line"] - section["thickness"] / 2, section["line"] + section["thickness"] / 2
    kept = {id(b) for b in originals}
    out = {"start": [], "end": []}
    for b in columns:
        a0, a1, c0, c1 = (b.x0, b.x1, b.y0, b.y1) if axis == "x" else (b.y0, b.y1, b.x0, b.x1)
        if _overlap(c0, c1, w0, w1) <= 0.001:
            continue
        for name, at in (("start", lo), ("end", hi)):
            if a0 - 0.001 <= at <= a1 + 0.001:
                out[name].append({"span": [round(a0 - lo, 4), round(a1 - lo, 4)], "thickened": id(b) not in kept})
    return out


def check_page(page: int, answer: dict, grid: dict, record: dict, frame: dict, boxes, floors_sorted,
               default_koshi_mm: float, reach_mm: float, line_at: str = "band", thicken: str = "note",
               stand: str = "feet", story: str = "within", koshi_from: str = "floor", upstand: str = "keep"):
    """人の答えの区間ごとに、製品の区間（`wall_sections.wall_section`・両端は製品の通り）と箱（`story_boxes`・
    `build_section`）で作れるかを見る。人の測った通り（grid-pNN.json の頁の位置）は、答えの区間に帯が当たるかの
    数え（帯を選ぶ）だけに使う（2026-11-19・段A の A-1 で製品へ移した）"""
    from src.services.wall_answer_build import WallAnswer, WallSection
    from src.services.wall_sections import build_section, story_boxes, wall_section
    face_note = (record.get("measures") or {}).get("wall_face")
    size = record["size_pt"]
    raw = [dict(zip(record["band_columns"], row)) for row in record["bands"]]
    bands = bands_in_pt({"size_pt": size, "bands": raw})
    for band, source in zip(bands, raw):       # bands_in_pt は同じ順で 1 本ずつ返す。元の帯を持ち越す
        band["thickness_mm"] = source.get("thickness_mm")
        band["record"] = source
    elevation = next(e for fid, e in floors_sorted if fid == frame["floor_id"])
    sb = story_boxes(boxes, [e for _, e in floors_sorted], elevation, within=story == "within", stand=stand == "feet")
    reach = reach_mm / grid["mm_per_pt"]
    rows = []
    for entry in answer.get("walls") or []:
        axis_name, positions = _line_at(grid, entry["line"])
        kind = KIND_MAP.get(entry.get("kind"))
        for bay in entry["bays"]:
            row = {"page": page, "line": entry["line"], "bay": bay, "kind": entry.get("kind"),
                   "uncertain": entry.get("confidence") == "要確認"}
            rows.append(row)
            a, b = bay.split("-")
            if axis_name is None or not all(n in grid["x"] or n in grid["y"] for n in (a, b)):
                row.update(found=None, status="no_grid")
                continue
            along = "x" if a in grid["x"] else "y"
            lo, hi = sorted((grid[along][a], grid[along][b]))
            need = min(hi - lo, entry["partial_mm"] / grid["mm_per_pt"]) if entry.get("partial_mm") else hi - lo
            orient = "v" if axis_name == "x" else "h"
            near = [band for band in bands if band["orient"] == orient
                    and any(abs(band["at"] - p) <= reach for p in positions) and _overlap(band["lo"], band["hi"], lo, hi) > 0]
            covered = sum(_overlap(band["lo"], band["hi"], lo, hi) for band in near)
            row.update(found=covered >= 0.5 * need, covered_share=round(covered / need, 3) if need else None)
            if not row["found"]:
                row["status"] = "not_found"
                continue
            main = max(near, key=lambda band: _overlap(band["lo"], band["hi"], lo, hi))
            made = wall_section(main["record"], frame, line_name=entry["line"], start_name=a, end_name=b)
            row["place"] = main.get("place")
            if made["section"] is None:
                row["status"] = made["code"]
                continue
            section, grid_m = made["section"], made["grid_line"]
            if line_at == "grid":        # 比べ: 壁を答えの通り芯の上に置いた時（帯の位置を使わない）
                if grid_m is None:
                    row["status"] = "no_model_grid"
                    continue
                section = WallSection(section.axis, grid_m, section.start, section.end, section.thickness)
            if kind == "koshi":
                answer_value = WallAnswer("koshi", koshi=(entry.get("height_mm") or default_koshi_mm) / 1000.0,
                                          koshi_from=koshi_from)
                row["height_source"] = "answer" if entry.get("height_mm") else "default"
            elif kind == "tare":
                answer_value = WallAnswer("tare", tare=(entry["height_mm"] / 1000.0) if entry.get("height_mm") else None)
            else:
                answer_value = WallAnswer(kind or "unknown")
            got = build_section(sb, section, answer_value, place=main.get("place") if thicken == "note" else None,
                                grid_line=grid_m, face_mm=(face_note or {}).get("mm"),
                                thicken_upstand=upstand == "thicken")
            used = got.pop("used")
            if used["thickened"] is not None:
                row["thickened"] = used["thickened"]
            row.update(section={"axis": section.axis, "line": round(section.line, 4), "start": round(section.start, 4),
                                "end": round(section.end, 4), "thickness": round(section.thickness, 4),
                                "grid_line": round(grid_m, 4) if grid_m is not None else None,
                                "thickness_source": made["thickness_source"], "end_sources": ["import", "import"]},
                       status=got["status"], code=got.get("code"), reason=got.get("reason"))
            if got["status"] == "build":
                row.update(inner=got["inner"], opening=got["opening"], grid_length=round(abs(section.end - section.start), 4),
                           bridged=got["bridged"], koshi_datum=got["koshi_datum"])
                if kind == "koshi" and got["opening"]:
                    # 基準を FL にしたことで開口の下端が上がった量（壁の下端から測った時との差・m）
                    row["koshi_shift"] = round(got["opening"]["offset_z"] - answer_value.koshi, 4)
            else:
                row.update({k: v for k, v in got.items() if k not in ("status", "code", "reason")})
            if got.get("code") in ("uneven_bottom", "uneven_top"):
                upper = got["code"] == "uneven_top"
                originals = {b for _, b in (sb.above if upper else sb.below)}
                row["level_parts"] = level_parts(row["section"], used["above" if upper else "below"],
                                                 got.get("levels") or [], upper=upper, elevation=elevation,
                                                 originals=originals)
                row["end_columns"] = end_columns(row["section"], used["columns"], sb.columns)
            if got.get("code") in ("no_bottom", "no_top"):
                # 中身: その階の近くの部材（厚さの向きに reach 以内）と、階の境で外した部材のうち真下・真上の物
                upper = got["code"] == "no_top"
                kept = sb.above if upper else sb.below
                every = sb.all_above if upper else sb.all_below
                kept_ids = {id(b) for _, b in kept}
                gl = row["section"]["grid_line"]
                row["near"] = {
                    "in_story": near_faces(row["section"], kept, upper=upper, elevation=elevation, grid_line=gl,
                                           reach=reach_mm / 1000.0),
                    "other_story": near_faces(row["section"], [(t, b) for t, b in every if id(b) not in kept_ids],
                                              upper=upper, elevation=elevation, grid_line=gl, reach=0.0),
                }
    return rows, sb.counts()


def key_counts(answer: dict, record: dict, frame: dict, reach_mm: float) -> dict:
    """製品の区間の鍵（`wall_sections.section_keys`・製品の通りと帯だけ）で、人の答えの区間がいくつ引けるか（段A の A-2 の前段・
    2026-11-19）。人の答えの行（要確認を除く）を、鍵がある・覆いが半分未満（short）・製品の通りに名前が無い・帯が無いに分ける。
    人の答えに無い製品の鍵の数も出す（答えの無い区間＝全高の壁か、人が答えていない所）"""
    from src.services.wall_sections import section_keys

    raw = [dict(zip(record["band_columns"], row)) for row in record["bands"]]
    got = section_keys(raw, frame, reach_m=reach_mm / 1000.0)
    norm = lambda n: str(n).strip().upper()  # noqa: E731
    keys = {(norm(k["line"]), frozenset((norm(k["start"]), norm(k["end"])))): k for k in got["keys"]}
    short = {(norm(k["line"]), frozenset((norm(k["start"]), norm(k["end"])))) for k in got["short"]}
    names = {norm(n) for axis in ("x", "y") for n in (frame.get(f"model_{axis}") or {})}
    out = collections.Counter()
    by_kind = collections.Counter()
    missing_names = collections.Counter()
    used = set()
    for entry in answer.get("walls") or []:
        if entry.get("confidence") == "要確認":
            continue
        for bay in entry["bays"]:
            a, b = bay.split("-")
            key = (norm(entry["line"]), frozenset((norm(a), norm(b))))
            if key in keys:
                status = "keyed"
                used.add(key)
            elif not all(n in names for n in (norm(entry["line"]), norm(a), norm(b))):
                status = "no_model_grid"
                missing_names.update(n for n in (norm(entry["line"]), norm(a), norm(b)) if n not in names)
            elif key in short:
                status = "short"
            else:
                status = "no_band"
            out[status] += 1
            by_kind[f'{entry.get("kind")}:{status}'] += 1
    return {"keys": len(keys), "short": len(got["short"]), "off_grid_bands": len(got["off_grid"]), "code": got["code"],
            "answers": dict(sorted(out.items())), "by_kind": dict(sorted(by_kind.items())),
            "keys_without_answer": len(set(keys) - used),
            "missing_names": dict(sorted(missing_names.items())),
            "dropped_labels": frame.get("dropped_labels") or []}


ANSWER_FIELDS_USED = frozenset({"line", "bays", "kind", "height_mm", "partial_mm", "confidence"})
ANSWER_FIELDS_NOTE = frozenset({"page", "note", "pages", "source"})


_NAME = r"[XY][A-Z]*\d+(?:[+-]\d+|[a-z])?"


def answer_end(note: str, start: str, end: str) -> str | None:
    """人の答えの文から、一部だけの壁を測る端（区間の端の通りの名前）を読む（棚だけの読み・2026-11-23 第 85 回）。
    「◯◯ 側」のうち、区間の端の名前の物だけを数える。「◯◯ 側は」は反対の端の説明（「Y5 側は床までの開き」）なので除く。
    残る名前が 1 つの時だけ返す（両方・無しは None＝製品が柱の面で決めるか聞く）"""
    names = {m for m in re.findall(rf"(?<![A-Za-z0-9])({_NAME})\s*側(?!\s*は)", note or "") if m in (start, end)}
    return next(iter(names)) if len(names) == 1 else None


def answer_offset(note: str, start: str, end: str) -> tuple[str, float] | None:
    """文の「◯◯ から 約 a〜b m」（区間の端の名前から a m の所から b m まで）を、端と端からの空き（mm）にする（第 85 回）。
    区間の端の名前でなければ None"""
    m = re.search(rf"(?<![A-Za-z0-9])({_NAME})\s*から\s*約?\s*([\d.]+)\s*〜\s*[\d.]+\s*m", note or "")
    if not m or m.group(1) not in (start, end):
        return None
    return m.group(1), round(float(m.group(2)) * 1000.0, 1)


def carry_thickness(new: dict, old: dict) -> dict:
    """作り直した答え（鍵 → 値）に、前の答えのファイルの人の厚さ（thickness_mm）を同じ鍵で引き継ぐ（その場で書き換える）。
    新しい答えに厚さがあればそちら。数を返す（引き継いだ・新しい方を残した・前の鍵が新しい答えに無い）"""
    counts = collections.Counter()
    for key, value in old.items():
        if value.get("thickness_mm") is None:
            continue
        if key not in new:
            counts["old_key_missing"] += 1
        elif new[key].get("thickness_mm") is not None:
            counts["kept_new"] += 1
        else:
            new[key]["thickness_mm"] = value["thickness_mm"]
            counts["carried"] += 1
    return dict(counts)


def answers_for_plan(answer: dict, floor_id: str, default_koshi_mm: float) -> tuple[dict, dict]:
    """人の答え（要確認を除く）を、製品の答えの置き場の形（`wall_answers.normalized` を通す）にする（段A の A-3 の前半・
    2026-11-19）。腰壁の高さが無い区間は --default-koshi-mm。同じ区間に腰壁と垂壁の両方の答えがあれば 1 つの koshi_tare
    にする（製品は区間ごとに 1 枚の壁＋開口）。全高と腰壁・垂壁が同じ区間に重なる・垂壁で高さが無い・形の誤りは数を返す（入れない）"""
    from src.services.wall_answers import WallAnswerError, normalized

    bays, skipped = {}, collections.Counter()
    for entry in answer.get("walls") or []:
        # 製品の答えの形へ写さない欄を数える（黙って捨てない・反省 36 の追記 2026-11-23。頁・文・確かさは根拠の欄）
        for field in sorted(set(entry) - ANSWER_FIELDS_USED - ANSWER_FIELDS_NOTE):
            skipped[f"unused_field:{field}"] += len(entry.get("bays") or [])
        kind = KIND_MAP.get(entry.get("kind"))
        if entry.get("confidence") == "要確認" or kind is None:
            skipped["uncertain_or_kind"] += len(entry.get("bays") or [])
            continue
        for bay in entry["bays"]:
            a, b = bay.split("-")
            got = bays.setdefault((entry["line"], *sorted((a, b))),
                                  {"start": a, "end": b, "parts": {}, "partial": {}, "ends": {}, "offsets": {}})
            if kind == "tare" and not entry.get("height_mm"):
                skipped["tare_without_height"] += 1
                continue
            got["parts"][kind] = float(entry.get("height_mm") or default_koshi_mm) if kind != "full" else None
            # 一部だけの壁の幅（2026-11-23 第 82 回から製品の答えの壁の長さ length_mm に渡す。どちらの端からは答えに無いので
            # 渡さない＝柱の面のある端が 1 つなら製品がその端から測り、両端にあれば聞く）
            got["partial"][kind] = entry.get("partial_mm")
            # 一部だけの壁の端と空き（2026-11-23 第 85 回）: 文の「◯◯ 側」「◯◯ から 約 a〜b m」から（無ければ渡さない）
            offset = answer_offset(entry.get("note") or "", a, b)
            got["ends"][kind] = offset[0] if offset else answer_end(entry.get("note") or "", a, b)
            got["offsets"][kind] = offset[1] if offset else None
    out = {}
    for (line, _a, _b), bay in bays.items():
        parts = bay["parts"]
        if not parts:
            continue
        if "full" in parts and len(parts) > 1:
            skipped["full_with_other"] += 1
            continue
        partials = set(bay["partial"].values())
        if len(partials) > 1:          # 腰壁と垂壁で一部だけの幅が違う → 1 枚＋開口にできない（入れない）
            skipped["partial_differs"] += 1
            continue
        kind = "full" if "full" in parts else ("koshi_tare" if len(parts) == 2 else next(iter(parts)))
        item = {"floor_id": floor_id, "line": line, "start": bay["start"], "end": bay["end"], "kind": kind}
        if "koshi" in parts:
            item.update(koshi_mm=parts["koshi"], koshi_from="floor")
        if "tare" in parts:
            item["tare_mm"] = parts["tare"]
        if len(parts) == 2:
            skipped["merged_koshi_tare"] += 1
        partial = next(iter(partials), None)
        if partial:
            item["length_mm"] = float(partial)
            skipped["part_walls"] += 1         # 入れた数（外した数ではない・数えるだけ）
            ends = {e for e in bay["ends"].values() if e}
            offsets = {o for o in bay["offsets"].values() if o is not None}
            if len(ends) > 1 or len(offsets) > 1:
                skipped["part_end_differs"] += 1   # 腰壁と垂壁で端・空きが違う → 端は入れない（製品が柱の面で決めるか聞く）
            elif ends:
                item["range_from"] = next(iter(ends))
                skipped["part_end_from_note"] += 1
                if offsets:
                    item["offset_mm"] = next(iter(offsets))
                    skipped["part_offset_from_note"] += 1
        try:
            key, value = normalized(item)
        except WallAnswerError:
            skipped["bad_form"] += 1
            continue
        out[key] = {**value, "by": "shelf", "at": "-"}
    return out, dict(skipped)


def plan_check(answers: dict, rows: list, elevations: dict, members: list, shifts: dict, record: dict, frames: dict,
               drawing_id: str, page_floor: dict) -> dict:
    """製品の段取り `wall_answer_sync.plan_answered_walls`（答えの階の頁・製品の区間の鍵・鍵の主の帯）を、人の答えを置き場の形に
    して流し、作る・聞く・今の区間に無いを数える。同じ区間の棚の行（人の測った通りで帯を選ぶ数え方）の結果と並べる（読むだけ）"""
    from src.services.wall_answer_sync import plan_answered_walls
    from src.services.wall_answers import answer_key

    plan = plan_answered_walls(answers=answers, elevations=elevations, members=members, shifts=shifts,
                               records={drawing_id: record}, frames={drawing_id: frames})
    outcome = {item["key"]: "build" for item in plan["create"]}
    outcome.update({a["key"]: a["code"] for a in plan["asks"]})
    outcome.update({k: "unmatched" for k in plan["unmatched"]})
    shelf = {}
    for r in rows:
        if r["uncertain"] or r["page"] not in page_floor:
            continue
        a, b = r["bay"].split("-")
        shelf[answer_key(page_floor[r["page"]], r["line"], a, b)] = r.get("code") or r.get("status")
    pairs = collections.Counter(f"{shelf.get(k, '-')}→{v}" for k, v in outcome.items())
    face = 0.0
    for item in plan["create"]:
        inner = item["mark"]["inner"]
        hole = item["opening"]["width"] * item["opening"]["height"] if item["opening"] else 0.0
        face += 2 * (inner["length"] * inner["height"] - hole)
    kinds = collections.Counter(answers[item["key"]]["kind"] for item in plan["create"])
    return {"answers": len(answers), "create": len(plan["create"]), "create_by_kind": dict(sorted(kinds.items())),
            "asks": dict(sorted(collections.Counter(a["code"] for a in plan["asks"]).items())),
            "unmatched": len(plan["unmatched"]), "pages": plan["pages"], "skipped_members": plan["skipped_members"],
            "shelf_to_plan": dict(sorted(pairs.items())),
            "inner_faces_m2_both_sides": round(face, 2),
            "rows": [{"key": k, "plan": v, "shelf": shelf.get(k)} for k, v in sorted(outcome.items())]}


def summarize(rows):
    out = {}
    for kind in ("腰壁", "全高", "垂壁"):
        mine = [r for r in rows if r["kind"] == kind]
        sure = [r for r in mine if not r["uncertain"]]
        found = [r for r in sure if r.get("found")]
        codes = collections.Counter(r["code"] for r in found if r.get("status") == "ask")
        out[kind] = {"bays": len(sure), "uncertain": len(mine) - len(sure), "found": len(found),
                     "build": sum(1 for r in found if r.get("status") == "build"),
                     "ask": dict(sorted(codes.items())),
                     "other": dict(collections.Counter(r["status"] for r in found if r.get("status") not in ("build", "ask"))),
                     "by_place": dict(sorted(collections.Counter(f'{r.get("place")}:{r.get("code") or r.get("status")}'
                                                                 for r in found).items()))}
    built = [r for r in rows if r["kind"] == "腰壁" and not r["uncertain"] and r.get("status") == "build"]
    out["koshi_datum"] = {
        "bottom_from_floor_mm": dict(sorted(collections.Counter(
            "none" if r["koshi_datum"]["bottom_from_floor"] is None else round(r["koshi_datum"]["bottom_from_floor"] * 1000)
            for r in built).items(), key=lambda kv: str(kv[0]))),
        "shift_mm": dict(sorted(collections.Counter(round(r.get("koshi_shift", 0.0) * 1000) for r in built).items())),
    }
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dump", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--pdf", required=True)
    parser.add_argument("--answers", required=True)
    parser.add_argument("pages", nargs="+", help="頁:答え:通り芯")
    parser.add_argument("--default-koshi-mm", type=float, default=650.0)
    parser.add_argument("--reach-mm", type=float, default=1100.0)
    parser.add_argument("--line-at", choices=("band", "grid"), default="band",
                        help="壁の厚さの中心: band＝帯の中心（製品が読む位置）、grid＝答えの通り芯（比べ）")
    parser.add_argument("--thicken", choices=("note", "none"), default="note",
                        help="note: 腰壁面の帯は、その通りの柱・梁を注記の腰壁面まで増打ちした物として探す（2026-11-18 から）。"
                             "none: 部材の箱のまま（それより前の数え方）")
    parser.add_argument("--stand", choices=("feet", "none"), default="feet",
                        help="feet: 上の階の柱を同じ階の中の足元の天端まで下げて探す（2026-11-18 から）。none: 前の数え方")
    parser.add_argument("--story", choices=("within", "all"), default="within",
                        help="within: 壁の下・上の部材を、その階の中に面がある物に絞る（2026-11-18 から・members_in_story）。"
                             "all: 階の中ほどより下・上の全部（前の数え方）")
    parser.add_argument("--koshi-from", choices=("floor", "bottom"), default="floor",
                        help="floor: 腰壁の高さをその階の FL から測る（2026-11-18 から・関数の既定）。bottom: 壁の下端から（前の数え方）")
    parser.add_argument("--upstand", choices=("keep", "thicken"), default="keep",
                        help="keep: 見張り「床の埋め」で作った立上り（増打ち）は延ばさない（2026-11-19 から・注記の増打ちは柱梁だけ・計画 §19）。"
                             "thicken: 立上りも梁と同じく腰壁面まで延ばす（前の数え方）")
    parser.add_argument("--out", required=True)
    parser.add_argument("--answers-out", default=None,
                        help="製品の答えの入口（PUT /api/projects/{id}/wall-answers）へ入れる形の答えの一覧を書く（非公開の置き場へ。"
                             "棚の全部の再計算の wall_answers_file・2026-11-19 段A の測り）")
    parser.add_argument("--carry-from", default=None,
                        help="前の答えのファイル（--answers-out の出力）。人が後から足した壁の厚さ（thickness_mm）を同じ区間の鍵で"
                             "引き継ぐ（作り直しで落とさない・2026-11-23 第 85 回）。数は plan の answers_carried に出す")
    parser.add_argument("--accept-slab-fixes", default=None,
                        help="棚の流しの記録（runs/<時刻>/<案件>.json）の見張り「床板の天端が凡例と違う」の直しを、人が「凡例の値に直す」"
                             "を選んだとして写しの床板に当ててから数える（2026-11-23 第 79 回・答えれば消える区間を測る）")
    args = parser.parse_args()

    from src.services.page_frames import page_frames
    from src.services.wall_bands import schedule_from_rows
    from src.services.wall_sections import column_shifts, member_boxes
    from src.services.watches.drawing_words import read_drawing

    dump_path, pdf_path = Path(args.dump), Path(args.pdf)
    data = read_dump(dump_path, args.project)
    slab_fixes = None
    if args.accept_slab_fixes:
        run_path = Path(args.accept_slab_fixes)
        targets = slab_fix_targets(json.loads(run_path.read_text(encoding="utf-8")))
        slab_fixes = {"run": run_path.parent.name + "/" + run_path.name, "targets": len(targets),
                      **accept_slab_fixes(data["members"], targets)}
    pdf = pdf_path.read_bytes()
    pdf_sha = hashlib.sha256(pdf).hexdigest()
    drawing = next(d for d in data["drawings"] if d["content_sha256"] == pdf_sha)
    frames_all = page_frames(frame_rows(data["members"]))
    frames = frames_all.get(drawing["id"]) or {}
    schedule_rows = [{"symbol": r["symbol"], "member_type": r["member_type"], "width": _num(r["width"])}
                     for r in data["schedules"]]
    record = read_drawing(pdf, int(drawing["page_count"]), schedule_from_rows(schedule_rows), frames,
                          json.loads(drawing["page_roles"]) if drawing.get("page_roles") else None)
    elevations = {f["id"]: float(f["elevation"]) for f in data["floors"]}
    floors_sorted = sorted(elevations.items(), key=lambda kv: kv[1])
    shifts = column_shifts(reason_rows(data["column_reasons"]))
    boxes, skipped = member_boxes(member_rows(data["members"]), elevations, shifts)

    rows, pages = [], {}
    plan_answers, plan_skipped, page_floor = {}, collections.Counter(), {}
    for spec in args.pages:
        page_text, answer_name, grid_name = spec.split(":")
        page = int(page_text)
        answer = json.loads((Path(args.answers) / answer_name).read_text(encoding="utf-8"))
        grid = json.loads((Path(args.answers) / grid_name).read_text(encoding="utf-8"))
        wall_record = ((record.get("pages") or {}).get(str(page)) or {}).get("wall_bands") or {}
        frame = frames.get(page)
        if not wall_record.get("bands") or not frame or frame.get("source") != "import_grid":
            pages[page] = {"status": "no_bands_or_frame", "reader": wall_record.get("status"),
                           "frame": (frame or {}).get("source")}
            continue
        page_floor[page] = str(frame["floor_id"])
        got_answers, got_skipped = answers_for_plan(answer, str(frame["floor_id"]), args.default_koshi_mm)
        plan_answers.update(got_answers)
        plan_skipped.update(got_skipped)
        page_rows, info = check_page(page, answer, grid, wall_record, frame, boxes, floors_sorted,
                                     args.default_koshi_mm, args.reach_mm, args.line_at, args.thicken,
                                     args.stand, args.story, args.koshi_from, args.upstand)
        rows.extend(page_rows)
        pages[page] = {"status": "ok", "bands": len(wall_record["bands"]), **info,
                       "section_keys": key_counts(answer, wall_record, frame, args.reach_mm),
                       "wall_face": (wall_record.get("measures") or {}).get("wall_face"),
                       "summary": summarize(page_rows)}
    carried = None
    if args.carry_from:
        from src.services.wall_answers import answer_key

        before = json.loads(Path(args.carry_from).read_text(encoding="utf-8"))
        carried = carry_thickness(plan_answers, {answer_key(i["floor_id"], i["line"], i["start"], i["end"]): i
                                                 for i in before.get("answers") or []})
    plan = plan_check(plan_answers, rows, elevations, member_rows(data["members"]), shifts, record, frames,
                      drawing["id"], page_floor)
    plan["answers_skipped"] = dict(plan_skipped)
    if carried is not None:
        plan["answers_carried"] = carried
    result = {
        "inputs": {"dump": dump_path.name, "dump_sha256": hashlib.sha256(dump_path.read_bytes()).hexdigest(),
                   "pdf_sha256": pdf_sha, "project": args.project, "drawing": drawing["id"],
                   "reader_version": next((p.get("wall_bands", {}).get("version") for p in record["pages"].values()
                                           if isinstance(p, dict) and p.get("wall_bands")), None),
                   "default_koshi_mm": args.default_koshi_mm, "reach_mm": args.reach_mm, "line_at": args.line_at,
                   "thicken": args.thicken, "stand": args.stand,
                   "story": args.story, "koshi_from": args.koshi_from, "upstand": args.upstand,
                   "slab_fixes": slab_fixes},
        "members_without_size": skipped,
        "columns_extended": {"count": len(shifts), "reasons": len(data["column_reasons"])},
        "pages": pages,
        "summary": summarize(rows),
        "plan": plan,
        "rows": rows,
    }
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.answers_out:
        items = [{k: v for k, v in value.items() if k not in ("by", "at")} for _key, value in sorted(plan_answers.items())]
        inputs = dict(result["inputs"])
        if carried is not None:
            inputs["thickness_carried_from"] = {"file": Path(args.carry_from).name, **carried}
        Path(args.answers_out).write_text(json.dumps({"inputs": inputs, "answers": items},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("inputs", "members_without_size", "columns_extended", "summary")}, ensure_ascii=False, indent=1))
    print("plan", json.dumps({k: v for k, v in plan.items() if k != "rows"}, ensure_ascii=False))
    for page, info in pages.items():
        print(page, json.dumps({k: v for k, v in info.items() if k != "summary"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
