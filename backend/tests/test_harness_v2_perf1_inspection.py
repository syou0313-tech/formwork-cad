"""測定用の比較が、数値と資料の差を取りこぼさないことを確かめる。"""

import json
import runpy
from pathlib import Path


TOOLS = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-perf1"
INSPECT = runpy.run_path(str(TOOLS / "inspect_output.py"))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")


def test_comparison_only_ignores_execution_metadata(tmp_path):
    before = tmp_path / "before.json"
    after = tmp_path / "after.json"
    original = {
        "records": [{"値": 1, "差し替え": {"時刻": "2026-12-02T01:02:03+00:00"}}],
        "質問の記録": [{"試行": [
            {"型": "Q2", "頁": 1, "成功": True, "答え": "仮", "秒": 1.0},
        ]}],
    }
    save(before, original)
    original["records"][0]["差し替え"]["時刻"] = "2026-12-02T01:03:04+00:00"
    original["質問の記録"][0]["試行"][0]["秒"] = 2.0
    save(after, original)

    result = INSPECT["compare"](before, after)
    assert result["差のある欄"] == []
    for ignored in result["除外した時刻と所要時間"]:
        assert ignored == {"records.[].差し替え.時刻": 1, "質問の記録.[].試行.[].秒": 1}

    original["records"][0]["値"] = 1.0
    original["質問の記録"][0]["試行"][0]["答え"] = "不明"
    save(after, original)

    assert INSPECT["compare"](before, after)["差のある欄"] == ["records", "質問の記録"]


def test_comparison_reports_receipt_order_without_hiding_value_changes(tmp_path):
    before = tmp_path / "before.json"
    after = tmp_path / "after.json"
    receipts = [{"記録": {"番号": str(index), "値": index}} for index in range(2)]
    save(before, {"質問の記録": receipts})
    save(after, {"質問の記録": receipts[::-1]})

    label = "質問の記録で同じ番号の値は一致し順序だけが異なる件数"
    result = INSPECT["compare"](before, after)
    assert result["差のある欄"] == ["質問の記録"]
    assert result[label] == 2

    receipts[0]["記録"]["値"] = -1
    save(after, {"質問の記録": receipts[::-1]})
    assert label not in INSPECT["compare"](before, after)


def test_breakdown_counts_repeated_evidence_without_emitting_its_contents(tmp_path):
    target = tmp_path / "stage.json"
    save(target, {
        "records": [
            {"手": "試験", "対象": "図面によって異なる値",
             "資料": {"a": 1, "b": 2}, "原線の端点_紙pt": [1, 2]},
            {"手": "試験", "対象": "図面によって異なる値",
             "資料": {"b": 2, "a": 1}, "原線の端点_紙pt": [1, 2]},
        ],
    })

    result = INSPECT["breakdown"](target, set())
    rows = result["記録の種類の上位20"]
    assert set(rows) == {"試験 / 図面ごとの対象名"}
    assert rows["試験 / 図面ごとの対象名"]["件数"] == 2
    for field, expected_bytes in (("問いの資料", 16), ("線の座標欄", 6)):
        assert result["資料の繰り返し"][field] == {
            "出現件数": 2,
            "異なる内容の件数": 1,
            "全バイト": 2 * expected_bytes,
            "初出以外のバイト": expected_bytes,
        }
