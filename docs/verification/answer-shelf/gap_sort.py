"""正解との差を「計算の決まりの違い」と「読み取りの抜け」に仕分ける材料を出す（答えの棚の道具・2026-11-19）。

翔さんの決定（2026-11-19・決まり先行方式）の最初の一手。元請の内訳の区分ごとの差（元請 − 製品）に対して、
  1. 決まりの感度: 製品が計算の根拠（`formwork_b` の接触の記録）で引いた／引かなかった接続部の量を、元請の区分・部材の種類・
     相手の種類・控除の決まりごとに足す。「元請がこの接続を引かずに拾っていれば、元請がこの量だけ多い」（引いた側）、
     「元請が 1.0㎡ 以下も引いていれば、元請がこの量だけ少ない」（引かなかった側）。決まりを二通りで計算した差の物差し。
  2. 読み取りの見込み: 棚の流しの詳細（`runs/<時刻>/<案件>.json`）にある見張りの疑いの見込み（下限〜上限）と量の分からない件数。
  3. 区分の差: 製品の区分ごとの値（部材の `formwork_type`・`location_type` から）と、棚の流しの区分をそろえた比べが同じかの検算。
を並べる。仕分けの判断（どの差をどちらに入れるか）は人が README に書く。この道具は量を測るだけ。

読むだけ（計算後の DB の写しの COPY の行を読む。DB も製品のコードも使わない）。ホストの python3 で動く。
使い方:
  python3 gap_sort.py <計算後の写し .sql.gz> <棚の流しの詳細 .json> <元請の内訳 bill.json> [--out <出力 .json>]
出力: 要約を標準出力に。--out には区分・部材の種類・相手ごとの全部の行（部材の名前は出さない。元請の数を含むので repo の外へ）。
注意: 接触の量は B の計算（形の計算）の記録から取る。採用値も B（`quantity_read_service` の採用規則。B が無い部材だけ A）。
積算式 A は参考の値で、部材ごとに A と B の差（棚の `ab_gap`）がある（2026-11-19 第 18 回に「採用値は A」の誤記を直した）。
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from wall_build_check import _unescape  # noqa: E402


# 部位の区分（2026-11-19）: 型枠の区分（デッキ・打放など）は面ごとに決まり、部材の `formwork_type` では分からない。
# 元請の内訳は区分×位置しかないので、部位で対にする（仮定: 元請のデッキと断熱兼用は床板の底、在来の基礎部は基礎梁、
# 在来の地上部は柱・梁・壁、設備基礎は設備基礎。製品の床板の一部〈普通型枠の 242㎡〉も床板に入る）。
PART_OF_TYPE = {"SLB": "床板", "FGB": "基礎梁"}
PART_OF_BILL = {"FLAT_DECK": "床板", "FERRO_DECK": "床板", "INSULATION_FORM": "床板"}
PART_OF_LOCATION = {"ABOVE_GROUND": "柱・梁・壁", "FOUNDATION": "基礎梁", "EQUIPMENT_FOUNDATION": "設備基礎"}


def group_of(member: dict) -> str:
    """製品の部材の部位（種類で決める。床板・基礎梁以外は柱・梁・壁）"""
    return PART_OF_TYPE.get(member["type"], "柱・梁・壁")


def read_snapshot(path: Path) -> tuple[dict, dict]:
    """生きている部材と、部材ごとに最新の `formwork_b` の根拠を読む（案件は写しの中の 1 つだけを前提に確かめる）"""
    members, reasons, projects, floors = {}, {}, set(), {}
    mode, cols = None, None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.startswith("COPY public."):
                mode = line.split()[1]
                cols = line[line.index("(") + 1:line.index(")")].split(", ")
                continue
            if line.startswith("\\."):
                mode = None
                continue
            if mode not in ("public.members", "public.calculation_reasons", "public.floors"):
                continue
            row = dict(zip(cols, (_unescape(v) for v in line.rstrip("\n").split("\t"))))
            if mode == "public.floors":
                floors[row["id"]] = row.get("name")
            elif mode == "public.members":
                if row.get("is_deleted") != "t":
                    members[row["id"]] = row
            elif row["calculation_type"] == "formwork_b":
                projects.add(row["project_id"])
                old = reasons.get(row["member_id"])
                if old is None or row["created_at"] > old["created_at"]:
                    reasons[row["member_id"]] = row
    if len(projects) > 1:
        raise SystemExit(f"写しに案件が {len(projects)} 件ある（この道具は 1 件の写しだけを読む）")
    for member in members.values():
        member["_floor"] = floors.get(member["floor_id"], "?")
    return members, reasons


def measure(members: dict, reasons: dict, adopted: dict) -> dict:
    """adopted: 棚の流しの採用値（部材 id → ㎡）。部材の列 `formwork_area` は採用値ではない（岐阜で合計が 2,714㎡ 違う）"""
    product = collections.defaultdict(float)
    contacts = collections.defaultdict(lambda: {"faces": 0, "m2": 0.0, "members": set()})
    other_terms = collections.defaultdict(float)
    missing = 0
    for mid, member in members.items():
        group = group_of(member)
        product[group] += float(adopted.get(mid) or 0)
        reason = reasons.get(mid)
        if reason is None:
            missing += 1
            continue
        values = json.loads(reason.get("input_values") or "{}")
        for name in ("small_opening_addback", "slab_opening_deduction", "bottom_excluded_area",
                     "insertion_notch_restored", "insertion_inside_not_counted", "opening_reveal_excluded_area"):
            other_terms[(group, member["type"], name)] += float(values.get(name) or 0)
        for c in values.get("contacts") or []:
            key = (group, member["_floor"], member["type"], c.get("other_type") or "?", c.get("deduction_rule") or "?",
                   bool(c.get("deducted")))
            row = contacts[key]
            row["faces"] += 1
            row["m2"] += float(c.get("contact_area") or 0)
            row["members"].add(mid)
    rows = [{"group": k[0], "floor": k[1], "type": k[2], "other": k[3], "rule": k[4], "deducted": k[5], "faces": v["faces"],
             "members": len(v["members"]), "m2": round(v["m2"], 2)} for k, v in contacts.items()]
    rows.sort(key=lambda r: -r["m2"])
    terms = [{"group": k[0], "type": k[1], "term": k[2], "m2": round(v, 2)} for k, v in other_terms.items() if v]
    terms.sort(key=lambda r: -r["m2"])
    return {"product": {k: round(v, 2) for k, v in product.items()}, "contacts": rows, "terms": terms,
            "members": len(members), "members_without_reason": missing}


def bill_groups(bill: dict) -> dict:
    out = collections.defaultdict(float)
    for row in bill.get("rows") or []:
        if row.get("area_m2") is None:
            continue
        part = PART_OF_BILL.get(row.get("class")) or PART_OF_LOCATION.get(row.get("location"), "位置不明")
        out[part] += float(row["area_m2"])
    return dict(out)


def watch_lines(run: dict) -> list[dict]:
    detail = ((run.get("summary") or {}).get("self_flagged") or {}).get("detail") or []
    return [{"kind": w.get("kind"), "title": w.get("title"), "low_m2": w.get("low_m2"), "high_m2": w.get("high_m2"),
             "state": w.get("state")} for w in detail]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot")
    ap.add_argument("run")
    ap.add_argument("bill")
    ap.add_argument("--out")
    args = ap.parse_args()
    members, reasons = read_snapshot(Path(args.snapshot))
    run = json.loads(Path(args.run).read_text(encoding="utf-8"))
    bill = bill_groups(json.loads(Path(args.bill).read_text(encoding="utf-8")))
    adopted = run.get("adopted") or {}
    if set(adopted) != set(members):
        raise SystemExit(f"棚の流しの採用値 {len(adopted)} 件と写しの部材 {len(members)} 件が合わない（同じ流しの写しを渡す）")
    m = measure(members, reasons, adopted)
    answer = (run.get("summary") or {}).get("answer") or {}
    groups = []
    for name in sorted(set(bill) | set(m["product"])):
        p = m["product"].get(name, 0.0)
        groups.append({"part": name, "bill": round(bill.get(name, 0.0), 2), "product": round(p, 2),
                       "gap": round(bill.get(name, 0.0) - p, 2)})
    by_rule = collections.defaultdict(float)
    for r in m["contacts"]:
        by_rule[(r["group"], r["type"], r["other"], r["rule"], r["deducted"])] += r["m2"]
    summary = {
        "snapshot": Path(args.snapshot).name, "members": m["members"], "members_without_reason": m["members_without_reason"],
        "gap_total": round(sum(g["gap"] for g in groups), 2),
        "run_shortfall": answer.get("shortfall"), "run_product_total": answer.get("product_total"),
        "product_total": round(sum(g["product"] for g in groups), 2), "parts": groups,
        "rules_top": [{"part": k[0], "type": k[1], "other": k[2], "rule": k[3], "deducted": k[4], "m2": round(v, 2)}
                      for k, v in sorted(by_rule.items(), key=lambda kv: -kv[1])[:40]],
        "terms_total": {t: round(sum(r["m2"] for r in m["terms"] if r["term"] == t), 2)
                        for t in sorted({r["term"] for r in m["terms"]})},
        "watches": watch_lines(run),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps({**summary, "contacts": m["contacts"], "terms": m["terms"]},
                                             ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
