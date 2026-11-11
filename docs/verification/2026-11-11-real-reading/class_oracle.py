#!/usr/bin/env python3
"""型枠の区分（面ごと）の独立の期待値を作り、製品の出した値と部材ごとに突き合わせる（2026-11-11・確認 3）。

  python3 class_oracle.py --label <名前>      # 隔離環境 live_stack.py の案件（FWRR_PRIVATE_DIR の trial-state.json）

製品のコード（backend/src）を読み込まない。期待値は次の材料から、この道具の中の式で作る:
  - 部材ごとの採用済みの面積 … 製品の積算の読み出し（GET /calculation）。区分はこの値を変えない
  - 保存済みの底受けの面積 … DB の calculation_reasons を SQL で読む（採用した計算と同じ系統の最新の 1 件）
  - 区分の一覧・決まり・承認の係数 … DB の projects.settings を SQL で読む
  - 部材の指定・種類・符号・階・位置、通り芯 … DB を SQL で読む

期待値の決め方（計画 docs/plans/2026-11-11-real-reading-plan.md 追記 2 の確認 3-3・3-5）:
  側面の区分 = 部材の side_class ＞（これまでの「打放」＝ formwork_type が NORMAL 以外）＞ 側面の決まり（上から最初の 1 つ）＞ NORMAL
  底面の区分 = 部材の bottom_class ＞ 底面の決まり（上から最初の 1 つ）＞ 側面の区分
  底面の区分が側面と違う部材だけ分ける: 底面の分 = 底受けの面積を 0.01㎡ に四捨五入 → × 係数 → 0.01㎡ に四捨五入
  （採用済みの面積と同じ順。保存の時に丸め、承認で係数を掛け、読む時に丸める）、側面の分 = 採用済み − 底面の分。
  決まりの符号は、全角と半角・空白・ハイフンの違いを無くして比べる（大文字と小文字は区別する）。
  在来型枠の合計 = 「別の行にする」区分でない区分の行の合計（特殊型枠は内訳書で別の節なので入れない）。
  底受けが分からない（人が固定した数量・根拠なし・系統が違う）・採用済みより大きい時は分けない（全部を側面の区分へ）

突き合わせる相手:
  1. GET /face-classes/members … 部材ごとの区分と、分けた分（区分・面積）。部材ごとに一致すること
  2. GET /export/internal-breakdown/rows … 行を階 × 区分で足したもの・区分ごとの合計・全体の合計・在来型枠の合計

部材ごとの値は顧客のデータなので、非公開の場所（FWRR_PRIVATE_DIR）にだけ書く。画面には件数と合計だけを出す。
"""
import argparse
import collections
import json
import subprocess
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from read_trial import STATE_DIR, Api, load_state, now, private_write

TOLERANCE_M = 0.001


def round_half_up(value, digits=2):
    return float(Decimal(str(round(float(value), 12))).quantize(Decimal(10) ** -digits, rounding=ROUND_HALF_UP))


def psql_json(container, sql):
    out = subprocess.run(["docker", "exec", "-i", container, "psql", "-X", "-q", "-U", "postgres", "-d", "formwork_rr",
                          "-At", "-v", "ON_ERROR_STOP=1", "-f", "-"],
                         input=f"SELECT coalesce(json_agg(t), '[]'::json) FROM ({sql}) t;",
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def same_symbol(text):
    """符号を比べる形: 全角と半角をそろえ、空白とハイフンの類を取る（大文字と小文字は図面どおりに区別する）"""
    out = unicodedata.normalize("NFKC", str(text or ""))
    for ch in (" ", "\t", "\u3000", "-", "\u2010", "\uff0d", "_", "\u30fb"):
        out = out.replace(ch, "")
    return out


def rule_applies(rule, member, grids):
    """True / False / None（通り芯の範囲を判定できない）"""
    if rule.get("floors") and member["floor_id"] not in rule["floors"]:
        return False
    if rule.get("types") and member["type"] not in rule["types"]:
        return False
    if rule.get("names") and same_symbol(member["name"]) not in {same_symbol(name) for name in rule["names"]}:
        return False
    for axis, key in (("x", "pos_x"), ("y", "pos_y")):
        pair = (rule.get("grid") or {}).get(axis)
        if not pair:
            continue
        lines = (grids.get(member["floor_id"]) or {}).get(axis.upper()) or {}
        if member[key] is None or pair[0] not in lines or pair[1] not in lines:
            return None
        low, high = sorted((lines[pair[0]], lines[pair[1]]))
        if not (low - TOLERANCE_M <= member[key] <= high + TOLERANCE_M):
            return False
    return True


def first_rule(rules, face, member, grids, undecided):
    for rule in rules:
        if rule.get("face") != face:
            continue
        applies = rule_applies(rule, member, grids)
        if applies is None:
            undecided.add(member["id"])
        elif applies:
            return rule["class"]
    return None


def expected_parts(member, adopted, source, bottoms, rules, grids, factor, undecided):
    """(側面の区分, 底面の区分, [(区分, 面積)], 分け方)"""
    if member["side_class"]:
        side = member["side_class"]
    elif member["formwork_type"] != "NORMAL":
        side = member["formwork_type"]
    else:
        side = first_rule(rules, "side", member, grids, undecided) or "NORMAL"
    bottom = member["bottom_class"] or first_rule(rules, "bottom", member, grids, undecided) or side
    if bottom == side:
        return side, bottom, [(side, adopted)], "same"
    family = None if source == "locked" else ("formwork_b" if source == "geometry_b" else "formwork")
    saved = bottoms.get((member["id"], family)) if family else None
    wanted = "geometry_b" if family == "formwork_b" else "formula_a"
    net = None
    if (isinstance(saved, dict) and saved.get("source") == wanted and saved.get("status") in ("complete", "excluded")
            and isinstance(saved.get("net_area_m2"), (int, float)) and saved["net_area_m2"] >= 0):
        net = float(saved["net_area_m2"])
    if net is None:
        return side, bottom, [(side, adopted)], "unknown"
    # 採用済みの面積と同じ順: 保存の時に 0.01㎡ に丸める → 承認の係数を掛ける → 読む時に丸める
    part = round_half_up(round_half_up(net) * factor)
    if part > adopted + 0.005:
        return side, bottom, [(side, adopted)], "unknown"
    part = min(part, adopted)
    if part <= 0:
        return side, bottom, [(side, adopted)], "no_bottom"
    rest = round_half_up(adopted - part)
    if rest <= 0:
        return side, bottom, [(bottom, part)], "split"
    return side, bottom, [(side, rest), (bottom, part)], "split"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    args = parser.parse_args()
    api, state = Api(), load_state()
    pid = state["project_id"]
    stack = json.loads((STATE_DIR / "state.json").read_text())
    container = stack["names"]["db"]

    project = psql_json(container, f"SELECT settings FROM projects WHERE id = '{pid}'")[0]["settings"] or {}
    builtin = {"NORMAL": ("普通型枠", "conventional"), "EXPOSED": ("打放型枠", "conventional")}
    catalog = dict(builtin)
    for item in project.get("formwork_classes") or []:
        catalog[item["code"]] = (item["name"], item["total"])
    rules = [rule for rule in project.get("face_class_rules") or [] if rule.get("class") in catalog]
    factor = float(project.get("safety_factor") or 1.0) if project.get("status") == "approved" else 1.0
    members = psql_json(container, f"""
        SELECT m.id::text AS id, m.floor_id::text AS floor_id, m.type, m.name, m.pos_x, m.pos_y,
               m.formwork_type::text AS formwork_type, m.side_class, m.bottom_class
        FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = '{pid}' AND COALESCE(m.is_deleted, false) = false""")
    grids = collections.defaultdict(lambda: collections.defaultdict(dict))
    # 通り芯の位置（独立の出し方）: 取込が柱に残した通り芯の名前と、その柱の位置だけを使う（外した柱も含む）。
    # 同じ名前の通り芯を指す柱の位置が 1mm を超えて食い違う時は、中央値を取り、件数を出す
    spread = 0
    column_positions = collections.defaultdict(list)
    for column in psql_json(container, f"""
            SELECT m.floor_id::text AS floor_id, m.pos_x, m.pos_y,
                   m.ai_extracted -> 'input_evidence' -> 'placement' ->> 'grid_x' AS grid_x,
                   m.ai_extracted -> 'input_evidence' -> 'placement' ->> 'grid_y' AS grid_y
            FROM members m JOIN floors f ON f.id = m.floor_id
            WHERE f.project_id = '{pid}' AND m.type = 'COL'"""):
        for axis, label, position in (("X", column["grid_x"], column["pos_x"]), ("Y", column["grid_y"], column["pos_y"])):
            if label and position is not None:
                column_positions[(column["floor_id"], axis, label.strip())].append(float(position))
    for (floor_id, axis, label), positions in column_positions.items():
        positions.sort()
        spread += positions[-1] - positions[0] > 0.001
        grids[floor_id][axis][label] = positions[len(positions) // 2] if len(positions) % 2 else (
            positions[len(positions) // 2 - 1] + positions[len(positions) // 2]) / 2
    for grid in psql_json(container, f"""
            SELECT g.floor_id::text AS floor_id, upper(g.axis_type) AS axis, g.label, g.coordinate
            FROM grids g JOIN floors f ON f.id = g.floor_id WHERE f.project_id = '{pid}'"""):
        grids[grid["floor_id"]][grid["axis"]][grid["label"].strip()] = float(grid["coordinate"])
    # 上の階に端の通り芯が描かれていない時（建物が小さくなる）: 通り芯がいちばん多い階を基準にして、
    # その階と位置がそろっている階（持っている通り芯がすべて 1cm 以内で一致）へ、無い名前の通り芯を補う。
    # そろっていない階（階ごとに原点が違う取込）には補わない
    borrowed_floors = 0
    for axis in ("X", "Y"):
        reference = max((lines[axis] for lines in grids.values() if lines.get(axis)), key=len, default={})
        for lines in grids.values():
            own = lines.get(axis) or {}
            if own and own is not reference and all(
                    label in reference and abs(reference[label] - value) <= 0.01 for label, value in own.items()):
                missing = {label: value for label, value in reference.items() if label not in own}
                if missing:
                    own.update(missing)
                    borrowed_floors += 1
    bottoms = {}
    for row in psql_json(container, f"""
            SELECT DISTINCT ON (member_id, calculation_type) member_id::text AS member_id, calculation_type,
                   input_values -> 'bottom_formwork' AS bottom
            FROM calculation_reasons WHERE project_id = '{pid}' AND member_id IS NOT NULL
              AND calculation_type IN ('formwork', 'formwork_b')
            ORDER BY member_id, calculation_type, created_at DESC, id DESC"""):
        bottoms[(row["member_id"], row["calculation_type"])] = row["bottom"]

    calculation = api.must("GET", f"/api/projects/{pid}/calculation", timeout=1800)
    adopted = {d["id"]: (float(d["formwork_area"]), d.get("area_source")) for d in calculation.get("details") or []
               if d.get("calculation_status") != "excluded" and d.get("formwork_area") is not None}

    # --- 期待値（部材ごと）
    undecided = set()
    expected, kinds = {}, collections.Counter()
    for member in members:
        if member["id"] not in adopted:
            continue
        area, source = adopted[member["id"]]
        side, bottom, parts, kind = expected_parts(member, area, source, bottoms, rules, grids, factor, undecided)
        expected[member["id"]] = {"side": side, "bottom": bottom, "parts": parts, "kind": kind,
                                  "floor_id": member["floor_id"], "type": member["type"], "name": member["name"],
                                  "adopted": area}
        kinds[kind] += 1
        assert abs(sum(a for _, a in parts) - area) <= 0.005, (member["id"], parts, area)

    # --- 製品 1: 部材ごとの分け方
    product_members = {item["member_id"]: item for item in
                       api.must("GET", f"/api/projects/{pid}/face-classes/members", timeout=1800)["members"]}
    mismatches = []
    for member_id, want in expected.items():
        got = product_members.get(member_id)
        got_parts = sorted((p["class"], round_half_up(p["area"])) for p in (got or {}).get("parts") or [])
        want_parts = sorted((code, round_half_up(area)) for code, area in want["parts"])
        if got is None or (got["side"], got["bottom"]) != (want["side"], want["bottom"]) or got_parts != want_parts:
            mismatches.append({"member_id": member_id, "name": want["name"], "type": want["type"],
                               "expected": {"side": want["side"], "bottom": want["bottom"], "parts": want_parts},
                               "product": None if got is None else {"side": got["side"], "bottom": got["bottom"],
                                                                    "parts": got_parts}})
    extra = [mid for mid, item in product_members.items() if item["calculated"] and mid not in expected]

    # --- 製品 2: 内訳の行（階 × 区分）・区分ごとの合計・全体
    rows = api.must("GET", f"/api/projects/{pid}/export/internal-breakdown/rows", timeout=1800)
    core = next((s for s in rows["sections"] if s["key"] == "core"), {"rows": []})
    # 型枠工事の行に入るのは、特殊型枠（別の節に出る種類）以外の部材。行にいる部材だけを行と比べる
    core_ids = {member_id for row in core["rows"] for member_id in row["member_ids"]}
    outside_core = collections.Counter(want["type"] for mid, want in expected.items() if mid not in core_ids)
    row_cells = collections.defaultdict(float)
    for row in core["rows"]:
        row_cells[(row["floor_id"], row["class_code"])] += float(row["quantity"])
    want_cells, want_classes = collections.defaultdict(float), collections.defaultdict(float)
    for member_id, want in expected.items():
        if member_id not in core_ids:
            continue
        for code, area in want["parts"]:
            want_cells[(want["floor_id"], code)] += area
            want_classes[code] += area
    cell_diffs = {f"{floor}|{code}": [round_half_up(want_cells.get((floor, code), 0)),
                                      round_half_up(row_cells.get((floor, code), 0))]
                  for floor, code in sorted(set(want_cells) | set(row_cells))
                  if abs(want_cells.get((floor, code), 0) - row_cells.get((floor, code), 0)) > 0.005}
    product_classes = {item["code"]: item["formwork_area"] for item in rows.get("by_class") or []}
    class_totals = {code: round_half_up(area) for code, area in want_classes.items()}
    total = round_half_up(sum(want["adopted"] for want in expected.values()))
    # 在来型枠の合計 = 型枠工事の行（特殊型枠を除く部材）のうち、「別の行にする」区分でない区分の合計
    conventional = round_half_up(sum(area for code, area in want_classes.items()
                                     if catalog.get(code, ("", "separate"))[1] != "separate"))
    special = round_half_up(total - sum(want_classes.values()))

    summary = {
        "at_utc": now(), "label": args.label, "project_id": pid,
        "classes": {code: {"name": name, "total": kind} for code, (name, kind) in catalog.items()},
        "rules": len(rules), "approval_factor": factor,
        "members_compared": len(expected), "member_mismatches": len(mismatches), "product_only_members": len(extra),
        "split_kinds": dict(kinds), "undecided_rule_members": len(undecided),
        "grid_lines_from_columns": len(column_positions), "grid_lines_with_spread_over_1mm": spread,
        "floor_axes_with_borrowed_grid_lines": borrowed_floors,
        "expected_class_totals": class_totals, "product_class_totals": product_classes,
        "class_totals_match": class_totals == {k: round_half_up(v) for k, v in product_classes.items()},
        "floor_class_cells": len(set(want_cells) | set(row_cells)), "floor_class_cell_diffs": len(cell_diffs),
        "expected_total": total, "product_total": rows.get("total_formwork"),
        "expected_conventional_total": conventional,
        "product_conventional_total": rows.get("conventional_total"),
        "expected_special_total": special, "product_special_total": rows.get("special_total"),
        "product_split_members": (rows.get("face_classes") or {}).get("split_members"),
        "product_unsplit_members": (rows.get("face_classes") or {}).get("unsplit_members"),
        "members_outside_the_core_rows_by_type": dict(outside_core),
    }
    summary["passed"] = bool(
        not mismatches and not extra and not cell_diffs and summary["class_totals_match"]
        and abs(total - float(rows.get("total_formwork") or 0)) <= 0.005
        and abs(summary["expected_conventional_total"] - float(rows.get("conventional_total") or 0)) <= 0.005
        and abs(special - float(rows.get("special_total") or 0)) <= 0.005
        and summary["product_split_members"] == kinds["split"]
        and summary["product_unsplit_members"] == kinds["unknown"])
    path = private_write(f"class-oracle-{args.label}.json",
                         {"summary": summary, "mismatches": mismatches[:200], "cell_diffs": cell_diffs,
                          "expected": {mid: {k: v for k, v in want.items() if k != "name"} for mid, want in expected.items()}})
    print(json.dumps({**summary, "saved_to": str(path)}, ensure_ascii=False, indent=1))
    raise SystemExit(0 if summary["passed"] else 1)


if __name__ == "__main__":
    main()
