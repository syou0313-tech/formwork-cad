"""保存済みの二棟の記録から、符号と後続の件数だけを集計する。"""

import argparse
import json
from collections import Counter
from pathlib import Path

STAGES = ("S4", "S5", "S6")
BEAMS = {"梁", "大梁", "小梁"}
NEAR_REJECTIONS = {"引出線の条件から外れた", "近さと引出線の条件から外れた",
                   "最も近い候補との差が許容差を超える"}


def read(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def stage_counts(path):
    return {
        key: {"門": value["門"], "検算": [value["決まった"], value["全部"]],
              "開いた問い": value["人への問い"], "後で詰める": dict(value["後で詰める"])}
        for key in STAGES if (value := read(path / f"{key}-測定.json"))
    }


def width_classification(trace):
    """以前からの候補別根拠と、追加した範囲外診断を区別する。"""
    candidates = trace.get("候補別の根拠", ())
    final = set(trace["候補"])
    if not trace["照会前の幅_mm"] or not final or any(
        row["候補"] in final and row.get("幅を照合") for row in candidates
    ):
        return None
    fitting = [row for row in candidates if row.get("幅を照合")]
    if any(row.get("理由") in NEAR_REJECTIONS for row in fitting):
        return "幅が合う対を引出線か近さで外した"
    if any(row.get("探索範囲内", True) for row in fitting):
        return "幅が合う探索内の対を別条件で外した"
    return "幅の合う候補なし・範囲外に参考あり" if fitting else "幅の合う候補なし・範囲外も参考なし"


def measure(path):
    result = read(path / "S4.json")
    rows = [r for r in result["符号"] if r["値"]["種類"] in BEAMS]
    verified = Counter()
    conditions = Counter()
    widths = Counter()
    remaining = Counter()
    near_rejections = Counter()
    leader_rejections = Counter()
    counts_at_call = Counter()
    for row in rows:
        value = row["値"]
        trace = value.get("線の絞り込み") or {}
        conditions[trace.get("判断役の照会条件") or "評価していない"] += 1
        if row["状態"] == "確定" and value.get("線の対") and value.get("通り芯の区間"):
            verified[trace["選んだ条件"]] += 1
        else:
            remaining[row["理由"]] += 1
        if trace and (category := width_classification(trace)):
            widths[category] += 1
            if category == "幅が合う対を引出線か近さで外した":
                radius = trace.get("探索条件", {}).get("radius", 600)
                fitting = [c for c in trace["候補別の根拠"] if c.get("幅を照合")
                           and c.get("理由") in NEAR_REJECTIONS]
                near = any(c["近さ_mm"] <= radius or c.get("探索範囲内") for c in fitting)
                near_rejections["探索範囲内にも適合対あり" if near else "適合対は探索範囲外のみ"] += 1
        if any(attempt.get("型") == "Q7" for attempt in row.get("AI の試行") or ()):
            counts_at_call[trace.get("照会前の対の数", len(trace["候補"]))] += 1
        for evidence in trace.get("候補別の根拠", ()):
            leader_rejections.update(item["理由"] for item in evidence.get("引出線", ()) if not item["採用"])
        leader_rejections.update(item["理由"] for item in trace.get("対に届かなかった引出線", ()))
    open_groups = [q for q in result["questions"] if q.get("状態") == "開いている"]
    groups_per_page = Counter((q.get("頁"), q["理由"]) for q in open_groups)
    trials = result["通しの測定"]["内訳"]["Q7"]
    manual_count = sum(
        row["状態"] == "手拾い" and isinstance(row["値"], dict) and row["値"].get("数量") is not None
        for stage in STAGES for row in read(path / f"{stage}.json")["records"]
    )
    return {
        "梁の符号": len(rows),
        "線と区間の確定": verified.total(),
        "確定した決め手": dict(verified),
        "梁の未確定の理由": dict(remaining),
        "判断役の条件を評価": len(rows) - conditions["評価していない"],
        "判断役の条件": dict(conditions),
        "照会での対の数": dict(counts_at_call),
        "照会": {k: trials[k] for k in ("依頼", "試行", "送信できない", "形が通った答え", "段が照合して採用")},
        "幅が合う対を外した理由": dict(widths),
        "引出線と近さで外した対の位置": dict(near_rejections),
        "引出線の棄却理由の記録数": dict(leader_rejections),
        "符号の問い": len(open_groups),
        "同じ頁と理由の問いの最多": max(groups_per_page.values(), default=0),
        "符号の開いた個別項目": result["gate"]["開いた問い"],
        "手拾いを数量に採用": manual_count,
        "段の測定": stage_counts(path),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path, help="前回の Afinal・Bfinal がある場所")
    parser.add_argument("after", type=Path, help="今回の A・B がある場所")
    args = parser.parse_args()
    result = {building: {"前": measure(args.before / f"{building}final"),
                         "後": measure(args.after / building)} for building in ("A", "B")}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
