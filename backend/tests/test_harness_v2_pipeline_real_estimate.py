"""通し測定から型別の見込みを得る。到達していない段は未測定に残す。"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ESTIMATOR = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-e2e/estimate_real.py"


class RealEstimateTest(unittest.TestCase):
    def estimate(self, measures):
        with tempfile.TemporaryDirectory() as tmp:
            summary = Path(tmp) / "通し.json"
            summary.write_text(json.dumps({"段ごとの測定": measures}), encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(ESTIMATOR), str(summary)],
                check=False, capture_output=True, text=True,
            )

    @staticmethod
    def measure(stage, calls, cost, tokens=1024):
        return {
            "段": stage, "見込みの条件": {"最大出力トークン": tokens},
            "内訳": {"Q12": {"試行": calls, "上限寄りの費用見込み": cost}},
        }

    def test_quote_only_observed_stages_at_the_same_rate(self):
        result = self.estimate([self.measure("S0", 1, "0.11"), self.measure("S1", 2, "0.2")])
        self.assertEqual(result.returncode, 0, result.stderr)
        quote = json.loads(result.stdout)
        self.assertEqual(quote["型別"]["Q12"], {"回数": 3, "見込み米ドル": "0.31"})
        self.assertEqual(quote["合計"], {"回数": 3, "見込み米ドル": "0.31"})
        self.assertEqual(quote["未測定の段"], [f"S{i}" for i in range(2, 12)])

    def test_changed_estimation_basis_requires_separate_quotes(self):
        result = self.estimate([self.measure("S0", 1, "0.11"), self.measure("S1", 2, "0.2", 2048)])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("見込みの条件", result.stderr)


if __name__ == "__main__":
    unittest.main()
