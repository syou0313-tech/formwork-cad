"""保存済みの図面記録を一棟ずつ読み、代役で突き合わせを流す。"""

import argparse
import json
import os
from pathlib import Path

from src.services.harness_v2 import pipeline, s6_stage, s8_handoff, s8_stage
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI

KEYS = {
    "S2": ("図の土台", "高さ", "部材の工区", "上下の階", "破線の対", "工区の割当"),
    "S3": ("断面", "照合", "棚"),
    "S4": ("符号", "スパン", "線の対", "棚"),
    "S5": ("支え", "梁", "基礎", "棚"),
    "S6": (*s8_stage.MEMBER_KEYS, "床の辺", "棚", "工区の割当"),
    "S7": ("梁の高さ", "柱の高さ", "床の高さ", "床の辺", "棚", "工区の割当", "帳票の段別測定"),
}


def _needed(stage, row):
    value = s8_stage._data(row)
    if row["状態"] == "手拾い":
        return True
    if stage in ("S0", "S1"):
        return bool(row.get("仮置き"))
    if stage == "S2":
        return (row["番号"] == "S2-zone" or row["番号"].startswith("S2-height-")
                or row["番号"].endswith("-2-11c") or row.get("手") in ("2-8", "2-11c", "2-12")
                or value.get("境の上") or row.get("仮置き"))
    if stage == "S4":
        return row["対象"] in (*s8_stage.PAIR_TARGETS, "棚の符号と伏図の照合")
    if stage in ("S5", "S6", "S7"):
        return (row.get("手") in s8_stage.READING_STEPS or row.get("辺ごとの接する物")
                or value.get("辺ごとの接する物") or "照合値" in row)
    return False


def load_stage(path, stage):
    # 一段ずつ読み、画像を含む質問台帳など突き合わせが使わない欄を解放する。
    saved = pipeline.read_json(path / f"{stage}.json")
    result = {name: saved[name] for name in (*KEYS.get(stage, ()), "gate", "questions") if name in saved}
    result["records"] = [r for r in saved["records"] if _needed(stage, r)]
    links = {r["番号"]: r for r in s8_handoff.record_links(saved["records"])}
    return result, saved["原本の指紋"], s8_stage.review_context(saved, stage), links


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("棟", choices=("A", "B"))
    parser.add_argument("--input", type=Path, default=Path("/tmp/formwork-flow3"))
    parser.add_argument("--height", type=Path, default=Path("/tmp/formwork-c7"))
    parser.add_argument("--output", type=Path, default=Path("/tmp/formwork-c8"))
    parser.add_argument("--caution", type=Path, default=Path.home() /
                        "reports/autorun/formwork-cad/handoff-20261130/harness_v2/caution.json")
    args = parser.parse_args()
    os.umask(0o077)
    before, previous, fingerprints, evidence = {}, {}, set(), {}
    for stage in ("S0", "S1", *KEYS):
        source = args.height if stage == "S7" else args.input
        before[stage], fingerprint, previous[stage], links = load_stage(source / args.棟, stage)
        fingerprints.add(fingerprint)
        evidence.update(links)
    if len(fingerprints) != 1 or not isinstance(fingerprint, str) or not fingerprint:
        parser.error("前の段の記録で原本の指紋が異なります")
    caution = pipeline.read_json(args.caution)["caution"]["8-2d"]["指示文"]

    with PipelineAI(MockAnswers(), None, {}) as ai:
        ask = s8_stage.question_port(ai, previous_reviews=previous, reference_instruction=caution)
        result = s8_stage.run_stage(*(before[stage] for stage in KEYS), reviewer=ask,
                                    prior_records=[*before["S0"]["records"], *before["S1"]["records"]],
                                    evidence_records=evidence, fingerprint=fingerprint,
                                    reapply_reference=s6_stage.reapply_shelf)
        receipts = pipeline.stage_receipts(ai, result)
    measurement = {
        **result["測定"], "答える相手": "代役:normal",
        "代役へ渡った回数": {"Q12": sum(
            t["型"] == "Q12" and not t.get("呼ばなかった")
            for row in receipts.values() for t in row["試行"]
        )},
    }
    result.update({
        "原本の指紋": fingerprint, "答える相手": "代役:normal", "質問の記録": list(receipts.values()),
        "審査に渡した表": pipeline.review_summary(receipts), "通しの測定": measurement,
    })
    out = args.output / args.棟
    out.mkdir(parents=True, exist_ok=True)
    pipeline.save_json(out / "S8.json", result)
    pipeline.save_json(out / "S8-測定.json", measurement)
    print(json.dumps(measurement, ensure_ascii=False))


if __name__ == "__main__":
    main()
