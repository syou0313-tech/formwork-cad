"""実績照合（±3% 判定・2026-07-29 フェーズ3-1）の回帰テスト"""
from src.api.accuracy import TOTAL_KEY, _build_report


def _summary():
    return {
        "by_classification": [
            {"label": "普通型枠 地上部", "formwork_area": 103.58},
            {"label": "打放型枠 基礎部", "formwork_area": 6.84},
        ],
        "special_formwork": [{"label": "溝型枠", "formwork_area": 2.0}],
        "total_formwork": 130.12,
    }


class TestBuildReport:
    def test_within_3pct(self):
        r = _build_report(_summary(), {TOTAL_KEY: 132.0})
        total = [x for x in r["rows"] if x["label"] == TOTAL_KEY][0]
        assert total["within_3pct"] is True
        assert r["total_within_3pct"] is True
        assert r["checked_count"] == 1 and r["ok_count"] == 1

    def test_over_3pct(self):
        r = _build_report(_summary(), {"普通型枠 地上部": 100.0})
        row = [x for x in r["rows"] if x["label"] == "普通型枠 地上部"][0]
        assert row["diff_pct"] == 3.58
        assert row["within_3pct"] is False
        assert r["total_within_3pct"] is None, "合計未入力なら総合判定なし"

    def test_no_actuals(self):
        r = _build_report(_summary(), {})
        assert r["checked_count"] == 0
        assert all(x.get("diff_pct") is None for x in r["rows"])

    def test_zero_actual_ignored(self):
        r = _build_report(_summary(), {TOTAL_KEY: 0})
        assert r["checked_count"] == 0, "実績0は分母不能のため照合対象にしない"
