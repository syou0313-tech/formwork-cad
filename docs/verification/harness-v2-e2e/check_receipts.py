"""一段の保存結果を開き、受領票の答えと試行、段の実在する記録を照合する。"""

import argparse
import json
from pathlib import Path

from src.services.harness_v2 import pipeline
from src.services.harness_v2.pipeline_stream import read_rows, stage_io


def verify(saved):
    received = matching = 0
    destinations = []
    for receipt in read_rows(saved, "質問の記録"):
        answer = receipt["AI の問い"].get("答え")
        if answer is None:
            continue
        received += 1
        matching += int(receipt["記録"].get("AI の答え") == answer and any(
            trial.get("答え") == answer and trial.get("成功") and trial.get("原文")
            for trial in receipt["試行"]
        ))
        destinations.append({link["番号"] for link in receipt["採用した段の記録"]})
    wanted = set().union(*destinations)
    found = {r["番号"] for r in read_rows(saved, "records") if r.get("番号") in wanted}
    return {"受領票": received, "原文のある試行と記録の答えが一致": matching,
            "行き先の記録をすべて確認できた受領票": sum(bool(ids) and ids <= found for ids in destinations)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("saved", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with stage_io():
        result = verify(pipeline.read_json(args.saved))
    pipeline.save_json(args.output, result)
    print(json.dumps(result, ensure_ascii=False))
    return int(len(set(result.values())) != 1)


if __name__ == "__main__":
    raise SystemExit(main())
