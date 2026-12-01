"""受付から土台までの通しの保存記録を、図と頁ごとに数える。"""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re


FOUNDATION_QUESTIONS = {
    "図名", "頁の役目", "図の分け方", "階", "縮尺", "通り芯", "通り芯間の寸法",
    "図の位置", "工区", "高さの基準", "土台",
}
PAGE_IN_ID = re.compile(r"(?:^|-)p(\d+)(?:-|$)")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def question_pages(question, by_figure):
    pages = question.get("頁")
    if isinstance(pages, int):
        return {pages}
    if isinstance(pages, list) and all(isinstance(page, int) for page in pages):
        return set(pages)
    targets = question.get("図") or []
    if isinstance(targets, str):
        targets = [targets]
    linked = {by_figure[target] for target in targets if target in by_figure}
    if linked:
        return linked
    if found := PAGE_IN_ID.search(question["番号"]):
        return {int(found[1])}
    return {"棟・案件全体"}


def measure(directory, primary):
    measured = {stage: load(directory / f"{stage}-測定.json") for stage in ("S0", "S1", "S2")}
    stages = {stage: load(directory / f"{stage}.json") for stage in measured}
    foundation = stages["S2"]
    delivered = foundation["図の土台"]["渡す図"]
    figures = {f["number"]: (page["page"], f)
               for page in foundation["頁の図"] for f in page["figures"]}
    splits = {page["page"]: page.get("split") or {} for page in foundation["頁の図"]}
    by_figure = {number: page for number, (page, _) in figures.items()}
    questions = {q["番号"]: q for result in stages.values() for q in result["questions"]
                 if q["種類"] in FOUNDATION_QUESTIONS}
    rechecks = {row["番号"]: row["値"] for row in foundation["records"]
                if row["番号"].endswith("-scale-2-4b") and isinstance(row.get("値"), dict)}
    totals = defaultdict(Counter)
    for question in questions.values():
        for page in question_pages(question, by_figure):
            totals[page]["出た問い"] += 1
            if question["状態"] in ("開いている", "直す待ち"):
                totals[page]["未解決"] += 1
    figures_measured = {}
    dashes = Counter({"実寸化済みの図": 0, "等間隔の線片": 0, "土台を渡した図": 0})
    for number, (page, figure) in figures.items():
        check = figure.get("check") or {}
        state = check.get("result")
        if figure["state"] == "確定" and state not in ("保留", "戻す") and not figure.get("data_unit"):
            for style in figure["data"].get("line_styles", []):
                if style["種類"] == "破線":
                    dashes["実寸化済みの図"] += 1
                    if style.get("出どころ") == "等間隔の線片":
                        dashes["等間隔の線片"] += 1
                    if number in delivered:
                        dashes["土台を渡した図"] += 1
        if primary.get(page) == number:
            result = foundation["図の土台"]["図"][number]
            question = questions.get(result.get("問い"), {})
            rejected = question.get("受けなかった答え")
            rechecked = (rejected.get("検算") or {}).get(number, {}) if isinstance(rejected, dict) else {}
            recorded = rechecks.get(f"{number}-scale-2-4b", {})
            rechecked = rechecked or recorded.get("0-7") or recorded.get("検算") or {}
            check_keys = ("result", "checked", "mismatched", "通り芯間の寸法", "適用した決定")
            figures_measured[page] = {"図": number, "渡した": number in delivered,
                                      "判定": result, "所属が未決の寸法と文字": figure.get("所属の保留", 0),
                                      "頁の分け方": {key: splits[page].get(key) for key in ("結果", "線の図", "保留した図")},
                                      "実寸の検算": {key: check.get(key) for key in check_keys},
                                      "印を付けた寸法線": len(check.get("marks") or []),
                                      "回答の再検算": {key: rechecked.get(key) for key in check_keys} if rechecked else None}
    if set(figures_measured) != set(primary):
        raise ValueError("測定する主図の番号が土台の記録にありません")
    return {
        "門": {stage: {"判定": item["門"], "決まった": item["決まった"], "全部": item["全部"], "割合": item["割合"]}
              for stage, item in measured.items()},
        "頁ごとの土台の問い": {str(row["page"]): {key: totals[row["page"]][key] for key in ("出た問い", "未解決")}
                                for row in foundation["頁の図"]},
        "棟・案件全体の問い": dict(totals["棟・案件全体"]),
        "主図": figures_measured,
        "破線": dashes,
        "手拾い": sum(row["状態"] == "手拾い" for row in foundation["records"]),
        "後で詰める": measured["S2"].get("後で詰める", []),
        "代役への照会": {key: row["依頼"] for key, row in measured["S2"]["内訳"].items() if row["依頼"]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--main", action="append", metavar="頁=図番号", required=True)
    args = parser.parse_args()
    primary = {int(page): number for page, number in (value.split("=", 1) for value in args.main)}
    print(json.dumps(measure(args.directory, primary), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
