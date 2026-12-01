"""保存済みの問いと、開発用回答の反映先を数える。"""

import argparse
import json
import re
from collections import Counter
from pathlib import Path


def load(directory, stage):
    return json.loads((directory / f"{stage}.json").read_text())


def open_questions(result):
    return {
        q["番号"]: q
        for group in result["questions"]
        for q in group.get("項目", [group])
        if q["状態"] == "開いている"
    }


def question_page(question):
    page = question.get("頁番号") or question.get("頁")
    if isinstance(page, int):
        return page
    match = re.search(r"-p(\d+)(?:-|$)", question["番号"])
    return int(match[1]) if match else page or "—"


def inventory(roles, lists):
    questions = {}
    for stage, result in (("S1", roles), ("S3", lists)):
        for number, question in open_questions(result).items():
            if question.get("種類") in {"頁の役目", "図の役目", "図の分け方", "表の役目", "表の升目"}:
                item = questions.setdefault(number, {"問い": question, "記録の段": []})
                item["記録の段"].append(stage)
    direct = Counter(row["問いの番号"] for row in lists["照合"] if row["状態"] != "確定")
    held = Counter(row.get("表の役目の確認待ち") for row in lists["断面"])
    table_questions = Counter(
        row["問いの番号"] for row in lists["断面"] if row.get("問いの番号")
        and not row.get("表の役目の確認待ち")
    )
    rows = []
    for number, item in questions.items():
        question = item["問い"]
        rows.append({
            "番号": number,
            "段": "・".join(item["記録の段"]),
            "頁": question_page(question),
            "種類": question["種類"],
            "型": question.get("入力の型"),
            "理由": question["理由"],
            "台帳の直接待ち": held[number] + table_questions[number],
            "伏図の直接待ち": direct[number],
        })
    return sorted(rows, key=lambda row: (str(row["頁"]).zfill(2), row["番号"]))


def compare_links(before, after, page, question):
    left_sections, right_sections = (
        {row["番号"]: row for row in result["断面"]} for result in (before, after)
    )
    affected_sources = {
        source["番号"]
        for sections in (left_sections, right_sections)
        for source in sections.values()
        if source.get("表の役目の確認待ち") == question
        or source["根拠の位置"].get("頁番号") == page
    }
    left, right = ({row["番号"]: row for row in result["照合"]} for result in (before, after))
    affected = {
        row["番号"]
        for result in (before, after)
        for row in result["照合"]
        if row.get("問いの番号") == question or affected_sources.intersection(row["頼った値"])
    }
    numbers = left.keys() | right.keys()
    changed = {n for n in numbers if left.get(n) != right.get(n)}
    gained = {n for n, row in right.items() if row["状態"] == "確定"
              and left.get(n, {}).get("状態") != "確定"}
    lost = {n for n, row in left.items() if row["状態"] == "確定"
            and right.get(n, {}).get("状態") != "確定"}
    other_sections = (left_sections.keys() | right_sections.keys()) - affected_sources
    section_changes, value_changes = [], []
    changed_fields = Counter()
    timestamp_only = 0
    for number in sorted(other_sections):
        old = left_sections.get(number, {})
        new = right_sections.get(number, {})
        fields = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
        if fields:
            section_changes.append(number)
            changed_fields.update(fields)
        if fields & {"値", "状態"} or not old or not new:
            value_changes.append(number)
        if fields == {"差し替え"} and isinstance(old["差し替え"], dict) and isinstance(new["差し替え"], dict):
            old_history, new_history = (row["差し替え"] for row in (old, new))
            if {k: v for k, v in old_history.items() if k != "時刻"} == {
                k: v for k, v in new_history.items() if k != "時刻"
            }:
                timestamp_only += 1
    return {
        "答えに頼る符号": len(affected),
        "答えに頼らない符号": len(numbers - affected),
        "答えに頼る差分": len(changed & affected),
        "答えに頼らない差分": sorted(changed - affected),
        "ほかの頁の断面台帳の差分": section_changes,
        "ほかの頁の断面台帳の値・状態の差分": value_changes,
        "ほかの頁の断面台帳で差分がある欄": dict(sorted(changed_fields.items())),
        "ほかの頁の断面台帳で時刻だけが違う件数": timestamp_only,
        "確定へ": len(gained),
        "確定から外れた": len(lost),
    }


def compare_roles(before, after, page):
    left, right = ({row["page"]: row for row in result["pages"]} for result in (before, after))
    keys = ("役目", "役目の状態", "役目の出どころ")
    return {
        "対象頁": {key: [left[page][key], right[page][key]] for key in keys},
        "対象頁以外の頁と図の差分": [p for p in sorted(left.keys() | right.keys())
                                    if p != page and left.get(p) != right.get(p)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--stage", choices=("S1", "S3"), default="S3")
    parser.add_argument("--page", type=int, default=59)
    parser.add_argument("--question", default="Q-S1-16605dbac5d9-p59-role")
    args = parser.parse_args()
    before = load(args.baseline, args.stage)
    if args.after is None:
        if args.stage != "S3":
            parser.error("問い一覧は頁とリストの両方の記録を使います")
        result = inventory(load(args.baseline, "S1"), before)
    else:
        after = load(args.after, args.stage)
        if before["原本の指紋"] != after["原本の指紋"]:
            parser.error("同じ原図の記録を指定してください")
        result = (
            compare_roles(before, after, args.page) if args.stage == "S1"
            else compare_links(before, after, args.page, args.question)
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
