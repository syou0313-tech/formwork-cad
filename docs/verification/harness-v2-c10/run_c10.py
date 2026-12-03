"""受付から検算までの保存記録を一棟ずつ読み、人への質問の段を代役で測る。"""

import argparse
import json
import os
from collections import Counter
from pathlib import Path

from read_saved_stage import REPORT_CANDIDATE_FIELDS, compact_report_records, read_fields

from src.services.harness_v2 import pipeline, s10_stage
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI, review_material


def report_handoff(result):
    """S11 が読む欄を一度だけ保存する。S10 の値・問いの番号・回答は保持する。"""
    fields = ("原本の指紋", "gate", "値の記録", "人の答え", "数量への記録の番号", "除いた記録",
              "帳票の付録", "帳票の段別測定", "審査に渡した表", "棚", "追加の引き渡し")
    output = {key: result[key] for key in fields if key in result}
    manual = {row["番号"] for row in result["値の記録"] if row.get("状態") == "手拾い"}
    output["答えの記録"] = {}
    for number, receipt in result.get("答えの記録", {}).items():
        changed = manual.intersection(receipt.get("差し替えた値", {}))
        if changed:
            output["答えの記録"][number] = {
                **{key: receipt[key] for key in ("元の問いの番号", "閉じた問い", "答え", "計画の記録") if key in receipt},
                "差し替えた値": {n: receipt["差し替えた値"][n] for n in sorted(changed)},
            }
    visible = ("番号", "状態", "頁", "理由", "対象", "入力の型", "答え", "件数")
    def compact(question):
        row = {key: question[key] for key in visible if key in question}
        if question.get("入力の型") == "I7" and "対象の記録" in question:
            row["対象の記録"] = question["対象の記録"]
        if items := question.get("項目"):
            row["項目"] = [compact(item) for item in items]
        return row
    output["questions"] = [compact(q) for q in result["questions"]]
    return output


def load_stage(directory, stage, *, compact_for_s11=False):
    keys = ("records", "questions", "棚", *s10_stage.VALUE_KEYS.get(stage, ()), *s10_stage.EVIDENCE_KEYS.get(stage, ()))
    if stage in ("S8", "S9"):
        keys += ("差し替えた記録",)
    if stage == "S9":
        keys += ("帳票の付録", "帳票の段別測定")
    if compact_for_s11:
        keys += REPORT_CANDIDATE_FIELDS.get(stage, ())
    saved = read_fields(
        directory / f"{stage}.json",
        {*keys, "gate", "原本の指紋", "審査に渡した表"},
    )
    source = {key: saved[key] for key in keys if key in saved}
    source["gate"] = saved["gate"]
    previous = saved.get("審査に渡した表") or {}
    context = review_material(
        {"門の数": saved["gate"], "検算": previous.get("検算", ())}, {}, stage
    )
    return source, saved["原本の指紋"], {k: context[k] for k in ("門の数", "検算")}


def verify(result, receipts):
    measured = result["測定"]
    open_groups = [q for q in result["questions"] if q["状態"] in s10_stage.OPEN]
    items = list(s10_stage._items(open_groups))
    assert measured["人への問い"] == len(open_groups)
    assert measured["束ねる前の人への問い"] == len(items)
    forms = Counter(q["入力の型"] for q in open_groups if q.get("入力の型") in s10_stage.FORMS)
    assert measured["答えの入口の種類"] == len(forms)
    assert measured["答えの入口の型"] == sorted(forms)
    assert forms == {form: entry["件数"] for form, entry in result["答えの入口"].items()}
    assert measured["不足した欄の件数"] == sum(measured["不足した欄"].values())
    assert measured["前の段に足りない欄の件数"] == sum(
        count for field, count in measured["不足した欄"].items() if not field.startswith("S10 ")
    )
    assert len({row["番号"] for row in result["records"]}) == len(result["records"])
    assert result["帳票の段別測定"][-1]["測定"] == result["gate"]
    delivered = sum(
        trial.get("型") == "Q12" and not trial.get("呼ばなかった")
        for receipt in receipts.values()
        for trial in receipt["試行"]
    )
    assert measured["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": delivered}
    assert delivered == 1 and receipts["Q12-S10"]["資料"]["crops"] == []
    return delivered


def read_previous_entrance(path):
    """段別の保存先が失効した時、前回の段の入口が保持した値と元の問いから再測定する。"""
    saved = read_fields(path, {"値の記録", "questions", "原本の指紋", "審査"})
    previous = saved["審査"]["審査の依頼"].get("前段の結果", {})
    sources = {f"S{i}": {"records": [], "questions": []} for i in range(10)}
    for row in saved["値の記録"]:
        if row["段"] in sources:
            sources[row["段"]]["records"].append(row)
    for question in s10_stage._items(saved["questions"]):
        if question["段"] in sources:
            sources[question["段"]]["questions"].append(question)
    return sources, previous, saved["原本の指紋"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("棟", choices=("A", "B"))
    parser.add_argument("--input", type=Path, default=Path("/tmp/formwork-flow3"))
    parser.add_argument("--height", type=Path, default=Path("/tmp/formwork-c7"))
    parser.add_argument("--matching", type=Path, default=Path("/tmp/formwork-c8"))
    parser.add_argument("--checks", type=Path, default=Path("/tmp/formwork-c9"))
    parser.add_argument("--output", type=Path, default=Path("/tmp/formwork-c10"))
    parser.add_argument("--saved-s10", type=Path, help="前回の段の入口が保持した実図面の記録")
    saving = parser.add_mutually_exclusive_group()
    saving.add_argument("--measurement-only", action="store_true", help="再測定の集計だけを保存する")
    saving.add_argument("--for-s11", action="store_true", help="S11 が読める引き渡しと再測定の集計を保存する")
    saving.add_argument("--compact-for-s11", action="store_true", help="段別保存の参照を基に S11 の検証用引き渡しを小さく保存する")
    args = parser.parse_args()
    if args.compact_for_s11 and args.saved_s10:
        parser.error("--compact-for-s11 には段別の保存記録が必要です")
    os.umask(0o077)
    if args.saved_s10:
        before, previous, fingerprint = read_previous_entrance(args.saved_s10)
        if not fingerprint:
            parser.error("前回の記録に原本の指紋がありません")
    else:
        before, previous, fingerprint = {}, {}, None
        for number in range(10):
            stage = f"S{number}"
            root = {"S7": args.height, "S8": args.matching, "S9": args.checks}.get(stage, args.input)
            before[stage], current, previous[stage] = load_stage(
                root / args.棟, stage, compact_for_s11=args.compact_for_s11,
            )
            if not current or (fingerprint is not None and current != fingerprint):
                parser.error(f"{stage} の原本の指紋がほかの段と異なります")
            fingerprint = current
    with PipelineAI(MockAnswers(), None, {}) as ai:
        ask = s10_stage.question_port(ai, previous_reviews=previous)
        result = s10_stage.run_stage(
            *(before[f"S{i}"] for i in range(2, 10)),
            reviewer=ask,
            prior_stages={stage: before[stage] for stage in ("S0", "S1")},
            previous_reviews=previous,
        )
        receipts = pipeline.stage_receipts(ai, result)
    delivered = verify(result, receipts)
    measurement = {
        **result["測定"],
        "答える相手": "代役:normal",
        "測定元": "前回の段の入口" if args.saved_s10 else "段別の保存記録",
        "門の確定数と対象数": [result["gate"]["決まった"], result["gate"]["全部"]],
        "仮の件数が決めた件数以下": result["gate"]["仮の件数が決めた件数以下"],
        "確定した割合": result["gate"]["割合"],
        "手拾い": result["gate"]["手拾い"],
        "代役へ渡った回数": {"Q12": delivered},
    }
    result.update(
        {
            "原本の指紋": fingerprint,
            "答える相手": "代役:normal",
            "通しの測定": measurement,
            "質問の記録": list(receipts.values()),
            "審査に渡した表": pipeline.review_summary(receipts),
        }
    )
    out = args.output / args.棟
    out.mkdir(parents=True, exist_ok=True)
    if not args.measurement_only:
        output = report_handoff(result) if args.for_s11 or args.compact_for_s11 else result
        if args.compact_for_s11:
            output = compact_report_records(output, before)
        pipeline.save_json(out / "S10.json", output)
    pipeline.save_json(out / "S10-測定.json", measurement)
    print(json.dumps(measurement, ensure_ascii=False))


if __name__ == "__main__":
    main()
