"""断面・符号段の保存記録から件数だけを数える。"""

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


def read(directory, filename):
    with (directory / filename).open() as stream:
        return json.load(stream)


def active_questions(rows):
    return list({q["番号"]: q for q in rows if q["状態"] != "閉じた"}.values())


def page_number(value):
    if type(value) is int:
        return value
    found = re.search(r"(?:^p|頁\s*)(\d+)$", str(value))
    return int(found[1]) if found else None


def question_counts(rows):
    opened = active_questions(rows)
    counts = defaultdict(Counter)
    for q in opened:
        page = page_number(q.get("頁") or q.get("見せる図", {}).get("頁"))
        counts[page if page is not None else "棟全体"][q["理由"]] += 1
    return {
        "件数": len(opened),
        "理由別": dict(Counter(q["理由"] for q in opened)),
        "手別": dict(Counter(q.get("手") or "段全体" for q in opened)),
        "頁・理由別": {str(page): dict(by_reason) for page, by_reason in counts.items()},
        "個別の確認項目": sum(sum(item["状態"] != "閉じた" for item in q["項目"]) if "項目" in q else 1
                          for q in opened),
        "原線を共有する比較箇所": sum(len(q.get("比較箇所", ())) for q in opened),
    }


def list_counts(result):
    links = result["照合"]
    sections = result["断面"]
    questions = {q["番号"]: q for q in result["questions"]}
    blocked = Counter()
    for row in links:
        if row["状態"] == "確定":
            continue
        blocked[row["理由"]] += 1
    open_links = sum(
        row.get("問いの番号") in questions and questions[row["問いの番号"]]["状態"] != "閉じた"
        for row in links
    )
    pending = dict(result["gate"]["後で詰める"])
    cells = [q for q in questions.values() if q.get("型") == "Q5"]
    return {
        "門": result["gate"]["門"],
        "後で詰める": pending,
        "断面が決まった符号": [sum(r["状態"] == "確定" for r in links), len(links)],
        "断面台帳の状態": dict(Counter(r["状態"] for r in sections)),
        "断面台帳の未確定理由": dict(Counter(r["理由"] for r in sections if r["状態"] != "確定")),
        "断面照合の未確定理由": dict(blocked),
        "断面照合で人の答え待ちの符号": open_links,
        "升目への照会": {
            "作った": len(cells),
            "返答済み": sum(q["状態"] == "閉じた" for q in cells),
            "返答待ち": sum(q["状態"] != "閉じた" for q in cells),
            "寸法を返した": sum(any((q.get("答え") or {}).get(k) for k in ("幅", "せい")) for q in cells),
        },
        "人への問い": question_counts([q for q in questions.values() if q.get("型") != "Q5"]),
        "手拾い": result["gate"]["手拾い"],
    }


def symbol_counts(result):
    marks = result["符号"]
    spans = result["スパン"]
    ready = [r for r in marks if r["値"].get("位置_mm") is not None]
    routes = [r["値"]["線の絞り込み"] for r in ready if "線の絞り込み" in r["値"]]
    questions = question_counts(result["questions"])
    conditions = Counter()
    for route in routes:
        if route["判断役を呼ぶ条件を評価"]:
            conditions[str(len(route["候補"]))] += 1
    q7 = sum(attempt["型"] == "Q7" for r in marks for attempt in r.get("AI の試行", ()))
    return {
        "門": result["gate"]["門"],
        "後で詰める": dict(result["gate"]["後で詰める"]),
        "符号の区間が決まった": result["gate"]["符号ごとに通り芯の区間が1つ"],
        "土台から位置が渡った符号": len(ready),
        "区間の候補が得られた符号": sum(bool(row["値"]["通り芯の区間"]) for row in ready),
        "実寸で照合に渡した線の対": len(spans),
        "照合に渡した対と位置のある符号の比": round(len(spans) / len(ready), 2) if ready else None,
        "原線と理由を残した線の対の保留": result["gate"]["線の対の照合保留"],
        "符号の未確定理由": dict(Counter(row["理由"] for row in marks if row["状態"] != "確定")),
        "符号の照会条件を評価した回数": sum(conditions.values()),
        "絞り込み後に残った対の数ごとの符号": dict(sorted(conditions.items(), key=lambda item: int(item[0]))),
        "判断役の照会に該当": conditions["2"],
        "判断役の照会": q7,
        "判断役の回答を採用": sum(r["出どころ"] == "AI:Q7" for r in marks),
        "人への問い": questions,
        "手拾い": result["gate"]["手拾い"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory
    print(json.dumps({"リスト": list_counts(read(directory, "S3.json")),
                      "符号": symbol_counts(read(directory, "S4.json"))}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
