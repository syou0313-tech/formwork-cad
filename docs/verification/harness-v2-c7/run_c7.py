"""保存済みの段の記録一棟から、代役だけで高さの段と測定を保存する。"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from src.services.harness_v2 import pipeline, s7_stage
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI

INPUTS = {
    "S2": ("高さ",),
    "S3": ("断面", "既定の部材"),
    "S4": ("符号", "区分の進み"),
    "S5": ("支え", "梁", "基礎"),
    "S6": ("支え", "梁", "床", "床の辺", "壁", "建具", "開口", "棚", "意味の辞書", "帳票の段別測定",
           "高さの記号", "高さの断面", "区画の高さ", "床の仕上げ", "区分の進み"),
}
LINKS = ("高さ記号の記録", "高さ断面の記録", "高さの記録", "仕上げの記録", "段差の記録")


def load_stage(path, stage):
    # 一つずつ読み、元の質問の画像や高さの処理が使わない図形を取り出した後に解放する。
    saved = pipeline.read_json(path / f"{stage}.json")
    stage_data = {name: saved[name] for name in (*INPUTS[stage], "gate") if name in saved}
    records = saved.get("records", ())
    if stage == "S2":
        stage_data["records"] = [r for r in records if r["番号"].startswith("S2-height-")]
        stage_data["questions"] = [q for q in saved.get("questions", ()) if q.get("手") == "2-10b"]
    elif stage == "S4":
        stage_data["records"] = [r for r in records if r["対象"] == "階と区分の作業順"]
    elif stage == "S6":
        primary = [r for key in ("支え", "梁", "床", "床の辺", "壁") for r in stage_data.get(key, ())]
        by_number = {r["番号"]: r for r in records}
        selected = {r["番号"]: r for r in records if r.get("手") in ("6-9", "6-9a")}
        frontier = list(primary)
        seen = set()
        while frontier:
            row = frontier.pop()
            if row["番号"] in seen:
                continue
            seen.add(row["番号"])
            v = row["値"]
            for number in [*(v.get(k) for k in LINKS), *(v.get("辺の記録") or ())]:
                if isinstance(number, str) and number in by_number and number not in selected:
                    linked = selected[number] = by_number[number]
                    frontier.append(linked)
        stage_data["records"] = list(selected.values())
    return stage_data, saved["原本の指紋"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("棟", choices=("A", "B"))
    parser.add_argument("--input", type=Path, default=Path("/tmp/formwork-flow3"))
    parser.add_argument("--output", type=Path, default=Path("/tmp/formwork-c7"))
    args = parser.parse_args()
    os.umask(0o077)
    source = args.input / args.棟
    out = args.output / args.棟
    before, fingerprints = {}, set()
    for stage in INPUTS:
        before[stage], fingerprint = load_stage(source, stage)
        fingerprints.add(fingerprint)
    if len(fingerprints) != 1:
        parser.error("前段の保存記録で原本の指紋が異なります")

    # 保存記録に原図画像は含まれない。図の必要な問いは、台帳が資料不足を記録する。
    with PipelineAI(MockAnswers(), None, {}) as ai:
        ask = s7_stage.question_port(ai)
        result = s7_stage.run_stage(*(before[stage] for stage in ("S2", "S3", "S5", "S6")),
                                    symbol_result=before["S4"], reader=ask, reviewer=ask)
        receipts = pipeline.stage_receipts(ai, result)
    measurement = {
        **result["測定"], "答える相手": "代役:normal",
        "代役へ渡った回数": {
            kind: sum(t["型"] == kind and not t.get("呼ばなかった")
                      for row in receipts.values() for t in row["試行"])
            for kind in ("Q10", "Q11", "Q12")
        },
    }
    result.update({"原本の指紋": fingerprint, "答える相手": "代役:normal",
                   "質問の記録": list(receipts.values()),
                   "審査に渡した表": pipeline.review_summary({k: v for k, v in receipts.items() if k == "Q12-S7-gate"}),
                   "通しの測定": measurement})
    out.mkdir(parents=True, exist_ok=True)
    pipeline.save_json(out / "S7.json", result)
    pipeline.save_json(out / "S7-測定.json", measurement)
    print(json.dumps(measurement, ensure_ascii=False))


if __name__ == "__main__":
    main()
