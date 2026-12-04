"""既存の段の記録から件数だけを出す。記録・図面を変更しない。"""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

from src.services.harness_v2 import s3_lists, s3_stage, s4_stage, s5_stage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness-v2-e2e"))
from mock_answers_text import _note_answer

_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"
_PAIR = re.compile(rf"({_NUMBER})[×X*]({_NUMBER})(?:MM)?")
_SHARED_FACE = "同じ線を使う別の対が同じスパンにある"
_SHARED_WALL = "梁と壁の候補が同じ線を使う"
_MISSING_SECTION = "符号をリストか注記の既定の部材に照合できない"
_WAITING_MARK = "伏図の符号に確認が残る"


def _opened(result):
    return [q for q in result["questions"] if q["状態"] == "開いている"]


def _section_pending(subject, sections, by_symbol):
    if subject.get("所属の保留"):
        return "伏図への所属が保留", set()
    symbol = subject["符号"]
    hits = s3_stage._section_hits(subject, sections, symbol, subject["種類"])
    if len(hits) == 1:
        row = hits[0]
        if row.get("待っている升目の問い"):
            return "適用候補の升目の答えが不明", set(row["待っている升目の問い"])
        return row["理由"], set()
    if by_symbol[symbol]:
        return "同じ符号はあるが適用できる階・範囲の断面なし", set()
    return "同じ符号の台帳行なし", set()


def count_lists(result):
    receipts = result["質問の記録"]
    cells = [r for r in receipts if r["元の型"] == "Q5"]
    notes = [r for r in receipts if r["元の型"] == "Q6"]
    written = set()
    scalar = unknown = 0
    for row in cells:
        request = row["資料"]
        text = request["shown"]["升目の文字"]
        dimension = _PAIR.fullmatch(s3_lists._norm(text))
        if dimension and all(int(group.replace(",", "")) > 0 for group in dimension.groups()):
            written.add(request["number"])
        scalar += type(s3_lists._number(text)) is int
        answer = row["AI の問い"]["答え"]
        unknown += answer is not None and answer["幅"] is None and answer["せい"] is None

    sections = result["断面"]
    by_symbol = defaultdict(list)
    for row in sections:
        by_symbol[row["値"]["符号"]].append(row)
    links = [row for row in result["records"] if row["対象"] == "伏図の符号とリストの照合"]
    pending = [_section_pending(row["値"], sections, by_symbol)
               for row in links if row["状態"] == "不明"]
    active = {q["番号"] for q in _opened(result)}
    return {
        "伏図の照合": dict(Counter(row["状態"] for row in links)),
        "伏図の照合が決まらない理由": dict(Counter(reason for reason, _ in pending)),
        "不明の照合のうち人の答え待ち": sum(
            row["状態"] == "不明" and row["問いの番号"] in active for row in links
        ),
        "伏図の役目・階の確かめ待ち": next(
            (n for reason, n in result["gate"]["後で詰める"] if reason == "伏図の役目・階の確かめ待ち"), 0
        ),
        "表の見出し・升目の確かめ待ち": sum(q["手"] == "3-1" for q in _opened(result)),
        "断面の台帳": dict(Counter(f"{r['状態']}・{r['理由']}" for r in sections)),
        "升目への問い合わせ": len(cells),
        "幅×せいが書かれている升目": len(written),
        "幅×せいに足りない単数の升目": scalar,
        "幅×せいが書かれた升目を待つ断面": sum(
            bool(written.intersection(r.get("待っている升目の問い", []))) for r in sections
        ),
        "照合が待つ升目がすべて明記の集合にある": sum(bool(waiting) and waiting <= written for _, waiting in pending),
        "代役が寸法不明と答えた升目": unknown,
        "注記への問い合わせ": len(notes),
        "文字の代役が型の候補を返せる保存済みの注記": sum(
            bool(_note_answer(row["資料"]["shown"]["原文"])["既定"]) for row in notes
        ),
    }


def _conflict_components(spans):
    edges = defaultdict(set)
    for row in spans:
        number = row["番号"]
        figure = number.rsplit("-span-", 1)[0]
        for other in row["値"].get("競合するスパン", []):
            full = f"{figure}-span-{other}"
            edges[number].add(full)
            edges[full].add(number)
    remaining = set(edges)
    components = []
    while remaining:
        stack = [remaining.pop()]
        size = 0
        while stack:
            new = edges[stack.pop()] & remaining
            size += 1
            remaining.difference_update(new)
            stack.extend(new)
        components.append(size)
    return components


def count_symbols(result):
    spans = result["スパン"]
    signs = result["符号"]
    questions = _opened(result)
    reasons = Counter(q["理由"] for q in questions)
    groupable = sum(reasons[key] for key in (_SHARED_FACE, _SHARED_WALL, _MISSING_SECTION, _WAITING_MARK))
    reasons_by_number = {q["番号"]: q["理由"] for q in questions}
    missing = [r["値"] for r in signs if reasons_by_number.get(r["問いの番号"]) == _MISSING_SECTION]
    group_keys = ("棟", "図", "階識別子", "種類", "符号")
    components = _conflict_components(spans)
    beam_sources = s5_stage._beam_sources(result)
    beam_signs = [r for r in signs if r["値"].get("種類") in s4_stage.BEAMS]
    sign_ids = {r["番号"] for r in signs}
    waiting_refs = {
        parent for r in spans if reasons_by_number.get(r["問いの番号"]) == _WAITING_MARK
        for parent in r["頼った値"] if parent in sign_ids
    }
    return {
        "線の対": len(spans),
        "使った原線": len({n for r in spans for n in r["値"]["線の対"]}),
        "通り芯区間なし": sum(not r["値"].get("通り芯の区間") for r in spans),
        "支えの根拠あり": sum(bool(r["値"].get("支えの記録")) for r in spans),
        "符号の観測": len(signs),
        "断面を照合できない符号の観測": len(missing),
        "断面質問の符号と適用範囲の組": len({tuple(m.get(k) for k in group_keys) for m in missing}),
        "先にある符号の確認を待つスパンの参照先": len(waiting_refs),
        "人への問いの理由": dict(reasons),
        "束ねられる元の問い": groupable,
        "一つずつ確認する元の問い": len(questions) - groupable,
        "競合のつながり": {"組": len(components), "候補": sum(components), "最大候補": max(components, default=0)},
        "梁の札": len(beam_signs),
        "支えの段に梁の札として足したもの": sum(r["番号"] in sign_ids for r in beam_sources),
        "支えの段の分母": len(beam_sources),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", type=Path)
    args = parser.parse_args()
    counts = {}
    for stage, count in (("S3", count_lists), ("S4", count_symbols)):
        with (args.records / f"{stage}.json").open(encoding="utf-8") as saved:
            counts[stage] = count(json.load(saved))
    with (args.records / "S4-照会条件.json").open(encoding="utf-8") as saved:
        counts["符号別の絞り込み"] = json.load(saved)
    print(json.dumps(counts, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
