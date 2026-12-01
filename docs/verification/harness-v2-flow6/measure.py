"""一棟の一段から件数だけを取り出す。原図の文字と座標は出力しない。"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

STAGES = ("S0", "S1", "S2", "S3", "S4", "S5", "S6")
DEVELOPMENT = "開発用の代役・翔さんは未確認"
PLAN_ROLES = {"床伏図・梁伏図", "基礎伏図"}


def items(questions):
    return {q["番号"]: q for group in questions for q in group.get("項目", [group])}


def counts_for_stage(stage, result, additions):
    measurement = result["通しの測定"]
    counts = {key: measurement[key] for key in ("門", "決まった", "全部", "手拾い", "後で詰める", "人への問い")}
    questions = result["questions"]
    individual = items(questions)
    accepted, rejected, open_answers = {}, {}, []
    for number in sorted(additions.intersection(individual)):
        q = individual[number]
        if q.get("状態") == "閉じた":
            accepted[number] = q.get("答えた人") == DEVELOPMENT
        elif reason := q.get("受けなかった答え"):
            rejected[number] = reason.get("理由") if isinstance(reason, dict) else reason
        else:
            open_answers.append(number)
    counts["開発用の答え"] = {"通った": accepted, "理由で断った": rejected, "開いたまま": open_answers}
    counts["照会"] = {
        kind: {key: measurement["内訳"][kind][key] for key in ("依頼", "試行", "段が照合して採用")}
        for kind in ("Q13", "Q15")
    }
    if stage == "S2":
        group_counts, input_counts = Counter(), Counter()
        for q in questions:
            if q.get("状態") != "開いている":
                continue
            page = re.fullmatch(r"p?(\d+)", str(q.get("頁") or q.get("頁番号") or ""))
            if not page:
                continue
            key = (int(page[1]), q.get("理由"))
            group_counts[key] += 1
            input_counts[key] += len(q.get("項目", [q]))
        waiting = {q for receipt in result["質問の記録"] if receipt["元の型"] == "Q13"
                   for row in receipt["採用した段の記録"] if (q := row["問い"]) in individual
                   and individual[q].get("状態") == "開いている"}
        counts.update({
            "同頁同理由の最大": max(group_counts.values(), default=0),
            "個別の入力欄": sum(q.get("状態") == "開いている" for q in individual.values()),
            "同頁同理由の個別入力の最大": max(input_counts.values(), default=0),
            "注記の人の確認待ち": len(waiting),
            "伏図の土台": sum(row["役目"] in PLAN_ROLES for row in result["図の土台"]["渡す図"].values()),
            "符号表待ちの破線対": len(result["凡例の符号待ち"]),
            "手別の注記の行き先": dict(Counter(f"2-{row['番号'].rsplit('-', 1)[-1]} {row['値']['行き先']}"
                                         for row in result["records"] if row["番号"].endswith(("-2-11b", "-2-11c")))),
        })
    if stage == "S3":
        counts["凡例の再照合"] = {k: result["凡例の再照合"][k] for k in ("符号表待ち", "照合した線")}
        counts["表の境界からの追跡"] = {
            trace["番号"]: {
                "表": len(trace["表"]),
                "升目": sum(len(row["升目"]) for row in trace["表"]),
                "断面": sum(len(row["断面"]) for row in trace["表"]),
                "未確定": dict(sum((Counter(row["未確定の理由"]) for row in trace["表"]), Counter())),
            }
            for trace in result["表の境界からの追跡"] if trace["番号"] in additions
        }
    if stage == "S6":
        manual = [r["値"] for r in result["records"] if r["状態"] == "手拾い"]
        counts["手拾いの採用"] = sum(v.get("数量") is not None or bool(v.get("手拾い")) for v in manual)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("out", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--combined", type=Path)
    args = parser.parse_args()
    result = json.loads((args.out / f"{args.stage}.json").read_text())
    additions = set()
    if args.base and args.combined:
        base = json.loads(args.base.read_text())["人への問い"]
        combined = json.loads(args.combined.read_text())["人への問い"]
        additions = set(combined) - base.keys()
    print(json.dumps(counts_for_stage(args.stage, result, additions), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
