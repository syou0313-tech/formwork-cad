"""一棟の通し測定に記録された試行で型別の費用を見積もる。"""

import argparse
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path


def estimate(summary):
    stages = [f"S{i}" for i in range(12)]
    observed = set()
    counts = Counter()
    amounts = Counter()
    basis = None
    for row in summary["段ごとの測定"]:
        stage = row["段"]
        if stage in observed or stage not in stages:
            raise ValueError(f"段の番号または重複を確認してください ({stage})")
        observed.add(stage)
        if basis is not None and row["見込みの条件"] != basis:
            raise ValueError("見込みの条件が異なる段があります")
        basis = row["見込みの条件"]
        for kind, detail in row["内訳"].items():
            counts[kind] += detail["試行"]
            amounts[kind] += Decimal(detail["上限寄りの費用見込み"])

    return {
        "見込みの条件": basis,
        "型別": {
            kind: {"回数": counts[kind], "見込み米ドル": str(amounts[kind])}
            for kind in sorted(counts, key=lambda q: int(q[1:]))
        },
        "合計": {"回数": counts.total(), "見込み米ドル": str(amounts.total())} if observed else None,
        "未測定の段": [stage for stage in stages if stage not in observed],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path, help="新しい出力先で代役を流した一棟の通し.json")
    args = parser.parse_args()
    try:
        result = estimate(json.loads(args.summary.read_text(encoding="utf-8")))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
