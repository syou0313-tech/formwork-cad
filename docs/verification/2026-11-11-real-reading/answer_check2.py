#!/usr/bin/env python3
"""答え合わせ 2 回目: 型枠の区分を入れて、元請の内訳の行と区分ごとに並べる（隔離環境 live_stack.py だけを相手にする）。

  python3 answer_check2.py --bill <非公開の内訳 JSON> --label 2          # 区分と決まりを入れて比べる
  python3 answer_check2.py --bill <非公開の内訳 JSON> --label 2 --keep   # 今入っている区分と決まりのまま比べる

やること（どれも製品の API。画面と同じ入口）:
  1. 区分の一覧と決まりを入れる（PUT /face-classes）。決まりは、範囲図を見て決めたもの:
       2〜4 階の床板（デッキに読み替えられる符号）の底面 → フェローデッキ
       屋上の床板（同じ符号）の底面 → フラットデッキ
       1 階の床板の底面 → 断熱兼用型枠（ピットの上の床）
     デッキに読み替えられる符号は、断面リストの備考から製品が出した候補（S15・S15A・S15B・S15C・S18A）。
     化粧打放・打放の部材は、意匠図を読んでいないので指定しない（差として出る）
  2. 部材ごとの指定（検証で入れたもの）を外す
  3. 元請の内訳の面積の行を、製品の実績照合（PUT /accuracy-check）へ登録する（行の名前は「区分 部位」）
  4. 実績照合の読み出し（GET /accuracy-check）と、区分ごとの合計（内訳の行）を、元請の内訳と並べる

答え合わせの数量は「人の訂正なしで、読取をそのまま確認済みにした場合」の値。製品の精度の保証ではない。
顧客の図面・内訳・結果は repo に置かない（FWRR_PRIVATE_DIR）。
"""
import argparse
import collections
import json
from pathlib import Path

from read_trial import Api, load_state, now, private_write

CLASSES = [
    {"code": "FERRO_DECK", "name": "フェローデッキ", "total": "separate"},
    {"code": "FLAT_DECK", "name": "フラットデッキ", "total": "separate"},
    {"code": "INSULATION_FORM", "name": "断熱兼用型枠", "total": "separate"},
    {"code": "DECORATIVE", "name": "化粧打放型枠", "total": "conventional"},
]
CLASS_NAMES = {"NORMAL": "普通型枠", "EXPOSED": "打放型枠", **{c["code"]: c["name"] for c in CLASSES}}
LOCATION_NAMES = {"FOUNDATION": "基礎部", "ABOVE_GROUND": "地上部", "EQUIPMENT_FOUNDATION": "設備基礎"}


def rules_for(data):
    floors = {floor["name"]: floor["id"] for floor in data["floors"]}
    deck_symbols = sorted({name for s in data["suggestions"] if s["face"] == "bottom" and s["class"] == "FERRO_DECK"
                           for name in s["names"]})
    deck_symbols = deck_symbols or sorted({name for rule in data["rules"] if rule["class"] in ("FERRO_DECK", "FLAT_DECK")
                                           for name in rule.get("names") or []})
    assert deck_symbols, "デッキに読み替えられる符号（断面リストの備考からの候補）がありません"
    return [
        {"id": "deck-2f-4f", "face": "bottom", "class": "FERRO_DECK", "types": ["SLB"], "names": deck_symbols,
         "floors": [floors[name] for name in ("2F", "3F", "4F")], "note": "範囲図: 2〜4 階はフェローデッキ"},
        {"id": "deck-rf", "face": "bottom", "class": "FLAT_DECK", "types": ["SLB"], "names": deck_symbols,
         "floors": [floors["RF"]], "note": "範囲図: 屋上はフラットデッキ"},
        {"id": "pit-1f", "face": "bottom", "class": "INSULATION_FORM", "types": ["SLB"],
         "floors": [floors["1F"]], "note": "範囲図: 1 階の床の下はピットワーク（断熱兼用型枠）"},
    ], deck_symbols


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bill", required=True)
    parser.add_argument("--label", default="2")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    bill = json.loads(Path(args.bill).read_text(encoding="utf-8"))
    api, state = Api(), load_state()
    pid = state["project_id"]
    record = {"at_utc": now(), "project_id": pid, "label": args.label}

    data = api.must("GET", f"/api/projects/{pid}/face-classes")
    if not args.keep:
        rules, deck_symbols = rules_for(data)
        saved = api.must("PUT", f"/api/projects/{pid}/face-classes", {"classes": CLASSES, "rules": rules})
        record["rules"] = saved["rules"]
        record["deck_symbols"] = deck_symbols
        # 検証で入れた部材ごとの指定を外す（答え合わせは、決まりだけで出す）
        project = api.must("GET", f"/api/projects/{pid}", timeout=1800)
        cleared = 0
        for floor in project["floors"]:
            ids = [m["id"] for m in floor["members"] if m.get("side_class") or m.get("bottom_class")]
            if ids:
                done = api.must("PATCH", f"/api/floors/{floor['id']}/members/bulk-update",
                                {"member_ids": ids, "updates": {"side_class": None, "bottom_class": None}})
                cleared += int(done.get("updated_count") or 0)
        record["member_choices_cleared"] = cleared

    # 元請の内訳の面積の行 → 実績照合の行の名前（区分 部位）
    actuals, skipped = collections.defaultdict(float), []
    for row in bill["rows"]:
        if row.get("area_m2") is None:
            continue
        name = CLASS_NAMES.get(row.get("class"))
        if name is None:
            skipped.append({"label": row["label"], "area_m2": row["area_m2"]})
            continue
        actuals[f"{name} {LOCATION_NAMES.get(row.get('location'), '地上部')}"] += float(row["area_m2"])
    bill_total = round(sum(float(row["area_m2"]) for row in bill["rows"] if row.get("area_m2") is not None), 1)
    actuals["合計"] = bill_total
    api.must("PUT", f"/api/projects/{pid}/accuracy-check", {"actuals": {k: round(v, 1) for k, v in actuals.items()}})
    report = api.must("GET", f"/api/projects/{pid}/accuracy-check", timeout=1800)
    rows = api.must("GET", f"/api/projects/{pid}/export/internal-breakdown/rows", timeout=1800)

    by_class_bill = collections.defaultdict(float)
    for row in bill["rows"]:
        if row.get("area_m2") is not None and row.get("class") in CLASS_NAMES:
            by_class_bill[row["class"]] += float(row["area_m2"])
    by_class = []
    for item in rows.get("by_class") or []:
        target = by_class_bill.get(item["code"])
        by_class.append({"code": item["code"], "name": item["name"], "total": item["total"],
                         "product": item["formwork_area"], "bill": None if target is None else round(target, 1),
                         "ratio": None if not target else round(item["formwork_area"] / target, 4)})
    for code, target in by_class_bill.items():
        if code not in {item["code"] for item in by_class}:
            by_class.append({"code": code, "name": CLASS_NAMES[code], "total": None, "product": 0.0,
                             "bill": round(target, 1), "ratio": 0.0})
    product_labels = {row["label"] for row in report["rows"]}
    record.update({
        "product_total": rows.get("total_formwork"), "bill_total": bill_total,
        "total_ratio": round(float(rows.get("total_formwork") or 0) / bill_total, 4),
        "conventional_total": rows.get("conventional_total"),
        "separate_classes": [{k: item[k] for k in ("code", "name", "formwork_area", "count")}
                             for item in rows.get("separate_classes") or []],
        "by_class": by_class,
        "accuracy_rows": report["rows"],
        "bill_rows_without_product_row": {label: round(value, 1) for label, value in actuals.items()
                                          if label not in product_labels},
        "bill_rows_without_class": skipped,
        "face_classes": {k: v for k, v in (rows.get("face_classes") or {}).items() if k != "unsplit_member_ids"},
    })
    path = private_write(f"answer-check-{args.label}.json", record)
    print(json.dumps({**{k: v for k, v in record.items() if k not in ("rules",)}, "saved_to": str(path)},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
