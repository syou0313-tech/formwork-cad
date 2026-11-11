#!/usr/bin/env python3
"""答え合わせ: 製品が出した数量を、元請の内訳の数量と並べる（隔離環境 live_stack.py の API だけを相手にする）。

  python3 answer_check.py --bill <非公開の内訳 JSON>            # 製品の数量を取り出して、内訳の合計と比べる
  python3 answer_check.py --bill <非公開の内訳 JSON> --label 1   # 結果の名前（answer-check-1.json）

製品の数量は、積算の読み出し（GET /api/projects/{案件}/calculation）から取る。数量として数えるのは
「計算済み」の部材だけ（未計算・対象外を 0 として足さない）。階ごと・種類ごとの内訳と、数量に入らなかった
部材の件数と理由も出す。

内訳の JSON は、元請の内訳書から人が写した数量（顧客の資料なので repo に置かない）。形:
  {"rows": [{"label": "普通型枠 地上部", "group": "conventional", "area_m2": 19455.0}, ...]}
group は conventional（在来型枠）・deck（デッキ）・insulation（断熱兼用型枠）・other（長さ・か所の項目など）。
"""
import argparse
import collections
import json
from pathlib import Path

from read_trial import Api, load_state, now, private_write

TYPE_LABELS = {"COL": "柱", "GIR": "大梁", "BEM": "小梁", "FGB": "基礎梁", "WAL": "壁", "SLB": "床板",
               "SLA": "片持ち床板", "FND": "基礎", "PAR": "パラペット", "HRW": "手摺壁", "STA": "階段"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bill", required=True)
    parser.add_argument("--label", default="1")
    args = parser.parse_args()
    bill = json.loads(Path(args.bill).read_text(encoding="utf-8"))
    groups = collections.defaultdict(float)
    for row in bill["rows"]:
        if row.get("area_m2") is not None:
            groups[row["group"]] += float(row["area_m2"])
    bill_total = groups["conventional"] + groups["deck"] + groups["insulation"]

    api, state = Api(), load_state()
    pid = state["project_id"]
    report = api.must("GET", f"/api/projects/{pid}/calculation", timeout=1800)
    by_floor_type = collections.defaultdict(lambda: collections.defaultdict(lambda: {"count": 0, "area": 0.0, "volume": 0.0}))
    excluded = collections.defaultdict(lambda: collections.Counter())
    reasons = collections.Counter()
    sources = collections.Counter()
    for detail in report.get("details") or []:
        floor, kind = detail.get("floor_name"), detail.get("type")
        if detail.get("calculation_status") == "calculated":
            cell = by_floor_type[floor][kind]
            cell["count"] += 1
            cell["area"] += float(detail.get("formwork_area") or 0.0)
            cell["volume"] += float(detail.get("concrete_volume") or 0.0)
            sources[detail.get("area_source")] += 1
        else:
            excluded[floor][kind] += 1
            for message in (detail.get("calculation_errors") or [])[:1]:
                reasons[str(message)[:60]] += 1
    project = api.must("GET", f"/api/projects/{pid}")
    order = [f["name"] for f in sorted(project.get("floors") or [], key=lambda f: f.get("elevation") or 0)]
    by_type = collections.defaultdict(lambda: {"count": 0, "area": 0.0, "volume": 0.0})
    floors = {}
    for floor in order:
        row = {}
        for kind, cell in sorted(by_floor_type.get(floor, {}).items()):
            row[kind] = {"count": cell["count"], "area": round(cell["area"], 2), "volume": round(cell["volume"], 3)}
            for key in ("count", "area", "volume"):
                by_type[kind][key] += cell[key]
        floors[floor] = {"calculated": row, "area": round(sum(c["area"] for c in row.values()), 2),
                         "excluded": dict(excluded.get(floor, {}))}
    product_total = float(report.get("total_formwork_area") or 0.0)
    slab_area = sum(by_type[kind]["area"] for kind in ("SLB", "SLA"))
    record = {
        "at_utc": now(), "project_id": pid, "label": args.label,
        "product": {
            "total_formwork_area": product_total,
            "total_concrete_volume": report.get("total_concrete_volume"),
            "completion": report.get("completion"),
            "by_type": {kind: {"label": TYPE_LABELS.get(kind, kind), "count": cell["count"],
                               "area": round(cell["area"], 2), "volume": round(cell["volume"], 3)}
                        for kind, cell in sorted(by_type.items())},
            "by_floor": floors,
            "calculated_members": sum(sources.values()), "area_sources": dict(sources),
            "excluded_members": sum(sum(counter.values()) for counter in excluded.values()),
            "excluded_reasons": dict(reasons.most_common(12)),
        },
        "bill": {"conventional": round(groups["conventional"], 1), "deck": round(groups["deck"], 1),
                 "insulation": round(groups["insulation"], 1), "total": round(bill_total, 1)},
        "comparison": {
            "product_total_vs_bill_total": round(product_total / bill_total, 4) if bill_total else None,
            "difference_m2": round(product_total - bill_total, 2),
            # 床板の底面は、内訳ではデッキ・断熱兼用型枠・在来の床に分かれる。区分を入れる前は床板全体でしか比べられない
            "product_slab_area": round(slab_area, 2),
            "bill_deck_plus_insulation": round(groups["deck"] + groups["insulation"], 1),
            "product_without_slabs": round(product_total - slab_area, 2),
        },
    }
    path = private_write(f"answer-check-{args.label}.json", record)
    print(json.dumps({"product": {k: v for k, v in record["product"].items() if k != "by_floor"},
                      "by_floor_area": {name: {"area": f["area"], "excluded": sum(f["excluded"].values())}
                                        for name, f in floors.items()},
                      "bill": record["bill"], "comparison": record["comparison"], "saved_to": str(path)},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
