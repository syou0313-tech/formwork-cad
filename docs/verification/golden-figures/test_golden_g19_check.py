"""golden_g19_check.py の数え方の試験（図面を使わない・python3 -I test_golden_g19_check.py）"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import golden_g19_check as c  # noqa: E402


def _entry(n, kind, value, bbox):
    return {"number": n, "figure": "G-1", "item": {"kind": kind, "text": str(value), "value": value, "bbox": bbox}}


def test_agreement_counts_each_verdict_type():
    sample = [_entry(1, "寸法", 450, [0, 0, 1, 1]), _entry(2, "そのほかの符号", "PG1", [2, 0, 3, 1]),
              _entry(3, "そのほかの符号", "L2", [4, 0, 5, 1]), _entry(4, "そのほかの符号", "EB1", [6, 0, 7, 1]),
              _entry(5, "通り芯", "X1", [8, 0, 9, 1])]
    verdicts = {"verdicts": [{"number": 2, "verdict": "不一致", "type": "梁", "expect": "部材の符号"},
                             {"number": 3, "verdict": "不一致", "type": "区間", "expect": c.NOT_TRUTH},
                             {"number": 4, "verdict": "保留", "type": "保留"}]}
    truth = {"rules_version": 4, "figures": [{"id": "G-1", "items": [
        {"kind": "寸法", "value": 450, "bbox": [0, 0, 1, 1]}, {"kind": "部材の符号", "value": "PG1", "bbox": [2, 0, 3, 1]}],
        "pending": [{"text": "L2", "bbox": [4, 0, 5, 1], "reason": "x"}, {"text": "EB1", "bbox": [6, 0, 7, 1], "reason": "y"}]}]}
    r = c.check(truth, sample, verdicts)
    # 1 一致のまま・2 正しい種類へ・3 確認待ちへ＝合う。5 は一致だったのに消えた＝合わない。4 は保留（数えない）
    assert (r["agree"], r["disagree"], r["held"], r["held_to_pending"]) == (3, 1, 1, 1)
    assert r["lost_agreed"] == [5]
    v1 = {"rules_version": 3, "figures": [{"id": "G-1", "items": [{"kind": e["item"]["kind"], "value": e["item"]["value"],
                                                                    "bbox": e["item"]["bbox"]} for e in sample], "pending": []}]}
    r = c.check(v1, sample, verdicts)
    assert (r["agree"], r["disagree"], r["lost_agreed"]) == (2, 2, [])          # 元の正解: 一致 2・不一致 2


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
