"""Compare saved independent hand calculations with adopted CAD areas."""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path


def read_evidence(path):
    data = path.read_bytes()
    return json.loads(data), hashlib.sha256(data).hexdigest()


def as_area(value):
    return None if value is None else Decimal(str(value))


def compare(hand, run, hand_source, run_source):
    if hand["handcalc_sha256"] != run["handcalc"]["sha256"]:
        raise ValueError("手計算コードの指紋が棚の記録と違います")
    if hand["seconds"] != run["handcalc"]["seconds"]:
        raise ValueError("手計算の所要時間が棚の記録と違います")
    if run["mode"] != "full" or run["recalc"]["status"] != "COMPLETED":
        raise ValueError("全部の再計算が完了した結果を指定してください")

    expected = {row["id"]: row for row in hand["members"]}
    if len(expected) != len(hand["members"]):
        raise ValueError("手計算側で部材識別子が重複しています")
    adopted = run["adopted"]
    rows = []
    for member_id in sorted(expected.keys() | adopted.keys()):
        member = expected.get(member_id, {})
        hand_area = as_area(member.get("expected"))
        cad_area = as_area(adopted.get(member_id))
        difference = None
        if member_id not in expected:
            verdict = "手計算の対象外"
        elif hand_area is None or cad_area is None:
            verdict = "数量なし"
        else:
            difference = cad_area - hand_area
            verdict = "差あり" if difference else "一致"
        rows.append((member_id, member.get("type"), hand_area, cad_area, difference,
                     verdict, hand_source, run_source))

    counts = Counter(row[5] for row in rows)
    saved = run["summary"]["members"]
    for verdict, key in (("一致", "match"), ("差あり", "mismatch"),
                         ("数量なし", "no_value"), ("手計算の対象外", "not_in_handcalc")):
        if counts[verdict] != saved[key]:
            raise ValueError(f"棚の照合件数と一致しません（{verdict}）")
    for index, key in ((2, "expected_total"), (3, "product_total")):
        total = sum(row[index] for row in rows if row[index] is not None and row[5] != "手計算の対象外")
        if total != as_area(saved[key]):
            raise ValueError(f"棚の面積合計と一致しません（{key}）")
    return rows, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("handcalc", type=Path)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()

    hand, hand_digest = read_evidence(args.handcalc)
    run, run_digest = read_evidence(args.run)
    if not args.handcalc.name.startswith(f"{run['case']}-"):
        parser.error("同じ案件の手計算ファイルを指定してください")
    rows, counts = compare(
        hand, run,
        f"{args.handcalc.name} sha256={hand_digest} members[].expected",
        f"{args.run.parent.name}/{args.run.name} sha256={run_digest} adopted",
    )
    writer = csv.writer(sys.stdout)
    writer.writerow(("部材識別子", "種類", "手計算㎡", "採用値㎡", "採用値－手計算㎡",
                     "照合", "期待値の根拠", "採用値の根拠"))
    writer.writerows(rows)
    print(f"{len(rows)}行 {dict(counts)}", file=sys.stderr)
    return int(any(row[5] != "一致" for row in rows))


if __name__ == "__main__":
    sys.exit(main())
