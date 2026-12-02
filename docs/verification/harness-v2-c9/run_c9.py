"""保存済みの図面記録を一棟ずつ読み、代役で検算を流す。"""

import argparse
import json
import mmap
import os
from pathlib import Path

import read_saved_stage as reader

from src.services.harness_v2 import pipeline, s8_stage, s9_gate, s9_stage
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI

KEYS = {
    "S2": ("図の土台",),
    "S3": (),
    "S4": ("スパン",),
    "S5": s8_stage.MEMBER_KEYS,
    "S6": s8_stage.MEMBER_KEYS,
    "S7": ("梁の高さ", "柱の高さ", "床の高さ", "床の辺", "小口の集計"),
    "S8": ("部材の突き合わせ", "戻す手", "帳票の付録", "帳票の段別測定", "手拾いの記録", "棚", "棚を再照合した部材"),
}


def record_for_review(row):
    """審査の照会先を検索できる形で数値と番号を残す。"""
    entry = s9_gate.result_row(row)
    if entry is None:
        return None
    return {
        **{k: row[k] for k in ("番号", "段", "対象", "状態", "確かめ", "頼った値")},
        "手": row.get("手"), "値": entry["数値"], "根拠の位置": row["根拠の位置"],
    }


def retained_record(row, stage, routes):
    number = row["番号"]
    if stage == "S8":
        return number in routes or number == "S8-gate"
    if row["状態"] == "手拾い":
        return True
    return (stage not in ("S2", "S4") or row.get("問いの番号") or row.get("AI の答え")
            or row.get("手") in ("2-4", "2-4b")
            or number.endswith(("-gate", "-actual", "-actual-2-4b", "-actual-2-4b-person"))
            or (stage == "S2" and ("-grid-" in number or s9_stage.GRID_SPAN.fullmatch(number)))
            or (stage == "S4" and "寸法_mm" in s9_stage._data(row)))


def split_records(rows, stage, saved):
    routes = {item.get("根拠の記録") for item in saved.get("戻す手", ()) if item.get("手") == "9-3"}
    routes.update((saved.get("gate") or {}).get("原因の記録") or ())
    records, review = [], []
    for row in rows:
        if retained_record(row, stage, routes):
            records.append(row)
        elif (compact := record_for_review(row)) is not None:
            review.append(compact)
    return records, review


def read_large_stage(path, stage, fields):
    # 巨大な欄を一括で展開せず、検算する記録と審査用の数表だけを読む。
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        index = {k: (start, end) for k, start, end in reader._object_items(data, reader.WHITE.match(data).end())
                 if k in fields or k == "records"}
        saved = {k: reader._decode(data, *index[k]) for k in fields & index.keys()}
        records = (reader._decode(data, start, end) for start, end in reader._array_items(data, index["records"][0]))
        saved["records"], saved["審査の元記録"] = split_records(records, stage, saved)
    return saved


def load_stage(folder, stage):
    """一段分を読み、検算の元データと番号つきの審査資料を保持する。"""
    path = folder / f"{stage}.json"
    fields = {*KEYS.get(stage, ()), "gate", "原本の指紋", "審査に渡した表", "質問の記録"}
    if path.stat().st_size > 1024**3:
        saved = read_large_stage(path, stage, fields)
    else:
        saved = pipeline.read_json(path)
        saved["records"], saved["審査の元記録"] = split_records(saved["records"], stage, saved)
    result = {key: saved[key] for key in (*KEYS.get(stage, ()), "gate", "records", "審査の元記録") if key in saved}
    if stage == "S2" and "図の土台" in result:
        result["図の土台"] = {"渡す図": result["図の土台"].get("渡す図", {})}
    result["質問の記録"] = [
        {k: item[k] for k in ("資料", "AI の問い", "採用した段の記録")}
        | {"試行": [{k: attempt.get(k) for k in ("番号", "型", "呼ばなかった")} for attempt in item["試行"]]}
        for item in saved.get("質問の記録", ()) if (item.get("資料") or {}).get("qid") != "Q12"
    ]
    previous = {"門の数": saved["gate"], "検算": (saved.get("審査に渡した表") or {}).get("検算", ())}
    return result, saved["原本の指紋"], previous


def verify_result(result, counts):
    measured = result["測定"]
    checks = [row for rows in result["手ごとの記録"].values() for row in rows]
    passed = sum(row["状態"] == "確定" and row["確かめ"] == "通った"
                 and row["値"].get("結果") != "食い違う" for row in checks)
    assert measured["検算が通った"] == [passed, len(checks)]
    assert sum(measured["不足した欄"].values()) == measured["不足した欄の件数"]
    assert sum(measured["決まらない理由"].values()) == len(checks) - passed + (result["審査"]["状態"] == "不明")
    assert measured["読み直しの候補"] == len(result["手ごとの記録"]["9-3"])
    assert counts == {qid: condition["呼び出し"] for qid, condition in measured["質問の条件"].items()}
    assert len({row["番号"] for row in result["records"]}) == len(result["records"])
    assert result["帳票の段別測定"][-1]["測定"] == result["gate"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("棟", choices=("A", "B"))
    parser.add_argument("--input", type=Path, default=Path("/tmp/formwork-aifix1"))
    parser.add_argument("--height", type=Path, default=Path("/tmp/formwork-c7"))
    parser.add_argument("--matching", type=Path, default=Path("/tmp/formwork-c8"))
    parser.add_argument("--output", type=Path, default=Path("/tmp/formwork-c9"))
    parser.add_argument("--answers", type=Path, help="問いの番号ごとの人の答え")
    parser.add_argument("--report", type=Path, help="元の帳票の掲載行の記録")
    args = parser.parse_args()
    answers = pipeline.read_json(args.answers) if args.answers else {}
    report_lines = pipeline.read_json(args.report) if args.report else []
    if not isinstance(answers, dict) or not isinstance(report_lines, list):
        parser.error("答えは問いの番号ごとの辞書、掲載行は記録の一覧にしてください")
    os.umask(0o077)
    before, previous, fingerprints = {}, {}, set()
    for stage in (*KEYS, "S0", "S1"):
        source = {"S7": args.height, "S8": args.matching}.get(stage, args.input)
        before[stage], fingerprint, previous[stage] = load_stage(source / args.棟, stage)
        fingerprints.add(fingerprint)
    if len(fingerprints) != 1:
        parser.error("前の段の記録で原本の指紋が異なります")

    # 保存記録の検証では描画を渡さない。切り出しを要求する場合は未送信を台帳に残す。
    with PipelineAI(MockAnswers(), None, {}) as ai:
        ask = s9_stage.question_port(ai)
        result = s9_stage.run_stage(
            *(before[stage] for stage in KEYS), reader=ask.read, reviewer=ask,
            answers=answers, report_lines=report_lines, previous_reviews={k: previous[k] for k in sorted(previous)},
            prior_records=[row for stage in ("S0", "S1") for row in before[stage]["records"]],
            prior_receipts=[row for stage in ("S0", "S1") for row in before[stage]["質問の記録"]],
        )
        receipts = pipeline.stage_receipts(ai, result)
    counts = {"Q11": 0, "Q12": 0}
    for receipt in receipts.values():
        for trial in receipt["試行"]:
            if trial["型"] in counts and not trial.get("呼ばなかった"):
                counts[trial["型"]] += 1
    verify_result(result, counts)
    measurement = {**result["測定"], "答える相手": "代役:normal", "代役へ渡った回数": counts}
    result.update({
        "原本の指紋": fingerprint, "答える相手": "代役:normal", "質問の記録": list(receipts.values()),
        "審査に渡した表": pipeline.review_summary(receipts), "通しの測定": measurement,
    })
    out = args.output / args.棟
    out.mkdir(parents=True, exist_ok=True)
    pipeline.save_json(out / "S9.json", result)
    pipeline.save_json(out / "S9-測定.json", measurement)
    print(json.dumps({key: measurement[key] for key in (
        "段", "門", "検算が通った", "解消または人へ", "読み直しの候補", "人への問い",
        "手拾い", "不足した欄の件数", "代役へ渡った回数",
    )}, ensure_ascii=False))


if __name__ == "__main__":
    main()
