"""保存した二棟の段別記録から、原図の文字を出さずに引き渡しを集計する。"""
import argparse
import json
import math
from collections import Counter
from pathlib import Path


BEAM_KINDS = {"梁", "大梁", "小梁"}
MISMATCH = "伏図で測った幅とリストの幅が食い違う。断面はリストを参照する"


def read(root, name):
    with (root / f"{name}.json").open(encoding="utf-8") as stream:
        return json.load(stream)


def staged_measure(root):
    return {f"S{i}": read(root, f"S{i}-測定") for i in range(7)}


def rail_lengths(beams):
    counts = dict.fromkeys(("500 mm未満", "500 mm以上1 m未満", "1 m以上5 m未満", "5 m以上"), 0)
    for beam in beams:
        for start, stop in beam["値"].get("線の端_mm", ()):
            distance = math.dist(start, stop)
            key = ("500 mm未満" if distance < 500 else "500 mm以上1 m未満" if distance < 1000 else
                   "1 m以上5 m未満" if distance < 5000 else "5 m以上")
            counts[key] += 1
    return counts


def mismatch_example(row, page):
    trace = row["値"]["線の絞り込み"]
    final = set(trace["候補"])
    return {"頁": page, "原文の順番": int(row["番号"].rsplit("-word-", 1)[1].split("-", 1)[0]),
            "種類": row["値"]["種類"], "選んだ条件": trace["選んだ条件"],
            "残った対": len(final),
            "残った対とリスト幅の差_mm": sorted({
                round(min((c["幅_mm"] - width for width in trace["照会前の幅_mm"]), key=abs), 1)
                for c in trace["候補別の根拠"] if c["候補"] in final
            }),
            "幅が合うが外れた理由": dict(Counter(
                c["理由"] for c in trace["候補別の根拠"] if c["幅を照合"] and c["候補"] not in final)),
            "残った対に付いた引出線": sum(
                lead["採用"] for c in trace["候補別の根拠"] if c["候補"] in final for lead in c["引出線"]),
            "条件別の件数": trace["条件別の件数"]}


def symbols(root):
    result = read(root, "S4")
    marks = result["符号"]
    sign_numbers = {row["番号"] for row in marks if row["値"]["種類"] in BEAM_KINDS}
    candidates = [row for row in result["records"] if row["対象"] == "線の対の照合保留"]
    hidden = {row["番号"]: row["値"] for row in result["records"] if row["対象"] == "伏図の破線"}
    merged = {(v["頁番号"], tuple(v["原線"])) for v in hidden.values()
              if v["出どころ"] == "等間隔の線片" and len(v["原線"]) > 1}
    held = {(v["頁番号"], tuple(v["原線"])) for v in hidden.values() if v.get("図の境界で保留")}
    ambiguous = {(v["頁番号"], tuple(v["原線"])) for v in hidden.values()
                 if v.get("保留の理由") and not v.get("図の境界で保留")}
    questions = {q["番号"]: q for q in result["questions"]}
    reason_per_page = Counter((q.get("頁"), q["理由"]) for q in questions.values()
                              if q["状態"] == "開いている")
    q7, conditions, mismatches = Counter(), Counter(), Counter()
    examples, others = {}, []
    for row in marks:
        trace = row["値"].get("線の絞り込み", {})
        if reason := trace.get("判断役の照会条件"):
            conditions[reason] += 1
        attempts = sum(a["型"] == "Q7" for a in row.get("AI の試行", ()))
        if attempts:
            q7["呼び出し"] += attempts
            q7["幅が合う対がある呼び出し"] += attempts * any(
                c["幅を照合"] for c in trace["候補別の根拠"] if c["候補"] in trace["候補"])
            q7["採用"] += row["出どころ"] == "AI:Q7" and row["状態"] == "確定"
        if row["理由"] == MISMATCH:
            value = row["値"]
            page = value["頁番号"]
            mismatches[page, value["種類"]] += 1
            example = mismatch_example(row, page)
            key = example["選んだ条件"]
            if key not in examples:
                examples[key] = example
            elif example["幅が合うが外れた理由"] and not examples[key]["幅が合うが外れた理由"]:
                others.append(examples[key])
                examples[key] = example
            else:
                others.append(example)
    report = {
        "梁の札": len(sign_numbers),
        "線と区間が確定した梁の札": sum(row["番号"] in sign_numbers and row["状態"] == "確定" for row in marks),
        "保留した対": len(candidates),
        "保留の対の理由": Counter(row["理由"] for row in candidates),
        "結んだ破線": len(merged),
        "結んだ破線の元の線片": sum(len(ids) for _, ids in merged),
        "図境界で保留した破線片": len(held),
        "連結先が競合して保留した破線片": len(ambiguous),
        "問い番号の重複": len(result["questions"]) - len(questions),
        "人への問いの理由": {reason: sum(n for (_, r), n in reason_per_page.items() if r == reason)
                         for reason in sorted({r for _, r in reason_per_page})},
        "同頁・同理由の問いの最多": max(reason_per_page.values(), default=0),
        "Q7": {**dict.fromkeys(("呼び出し", "幅が合う対がある呼び出し", "採用"), 0), **q7,
               "条件評価": sum(conditions.values()), "条件別": conditions},
        "符号の保留の理由": Counter(row["理由"] for row in marks if row["状態"] != "確定"),
        "幅の不一致": [{"頁": page, "種類": kind, "件数": number}
                    for (page, kind), number in sorted(mismatches.items())],
        "幅の不一致の例": [*examples.values(), *others][:3],
        "手拾いで採用": sum(row["状態"] == "手拾い" and row["値"].get("数量") is not None
                        for row in result["records"]),
    }
    return report, sign_numbers, hidden


def support(root, sign_numbers, hidden):
    result = read(root, "S5")
    beams = result["梁"]
    carried = Counter(r["値"].get("符号の札") or r["番号"].removesuffix("-S5-ends") for r in beams)
    tagged = sum(carried[sign] for sign in sign_numbers)
    originals = {(v["図"], index) for v in hidden.values() if v["出どころ"] == "等間隔の線片"
                 for index in v["原線"]}
    unjoined = sum((r["値"]["図"], index) in originals and
                   not any(p["原線"][0] == index and len(p["原線"]) > 1 and p["記録"] in hidden
                           for p in r["値"].get("線ごとの原線", ()))
                   for r in beams for index in r["値"].get("線の対", ()))
    return {"受け取った梁": len(beams), "札つき": tagged, "札なし": len(beams) - tagged,
            "渡らなかった梁の札": sum(carried[sign] == 0 for sign in sign_numbers),
            "重複して渡った梁の札": sum(carried[sign] > 1 for sign in sign_numbers),
            "線の長さ": rail_lengths(beams), "梁端に使った未連結の破線片": unjoined,
            "上流の梁の保留理由": Counter(r["値"]["上流の梁の理由"]
                                  for r in beams if r["値"]["上流の梁の状態"] != "確定"),
            "支えの照合結果": Counter(r["理由"] for r in beams),
            "Q8の照会条件": result["gate"]["Q8 の照会条件"]}


def measure(root, before):
    stages = staged_measure(root)
    saved = {key: {name: row[name] for name in ("門", "決まった", "全部", "人への問い", "手拾い")}
             for key, row in stages.items()}
    baseline = {stage: read(before, f"{stage}-測定") for stage in ("S3", "S4", "S5")}
    s4, marks, hidden = symbols(root)
    shapes = read(root, "S6")
    manual = [row["値"] for row in shapes["records"] if row["状態"] == "手拾い"]
    return {"段": saved, "終了値": {stage: int((root / f"{stage}.status").read_text()) for stage in stages},
            "前の測定": {key: [row["決まった"], row["全部"]] for key, row in baseline.items()},
            "同じ原本": read(root, "S0")["原本の指紋"] == read(before, "S0")["原本の指紋"],
            "符号": s4, "支え": support(root, marks, hidden),
            "部材の形": {"手拾いの入力を待つ箇所": sum(
                v.get("数量") is None and not v.get("手拾い") for v in manual),
                "手拾いで採用": sum(v.get("数量") is not None or bool(v.get("手拾い")) for v in manual)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("before", type=Path)
    parser.add_argument("--building", choices=("A", "B"))
    args = parser.parse_args()
    buildings = (args.building,) if args.building else ("A", "B")
    print(json.dumps({b: measure(args.run / b, args.before / b) for b in buildings},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
