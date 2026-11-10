"""Standalone unittest suite: no backend conftest, DB, network or provider SDK."""
import importlib.util
from pathlib import Path
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D, localcontext

path = Path(__file__).resolve().parents[1] / "src/services/ai_usage_budget.py"
spec = importlib.util.spec_from_file_location("offline_budget_under_test", path)
b = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = b
spec.loader.exec_module(b)


class BudgetTests(unittest.TestCase):
    def rate(self):
        return b.RateManifest("synthetic-v1", "synthetic-model", D("10"), D("50"))

    def ledger(self, **kwargs):
        return b.OfflineBudgetLedger(kwargs.get("total", D("3")), D("1"), kwargs.get("attempts", 4))

    def test_rate_is_estimate_not_invoice(self):
        self.assertEqual(b.rated_cost(b.Usage(1000000, 1000000), self.rate()), D("60"))
        ledger = self.ledger()
        ledger.reserve("a", "r", D("1"))
        ledger.settle("a", b.Usage(100, 100), self.rate())
        self.assertEqual(ledger.snapshot()["estimated_total_usd"], D("0.006"))
        self.assertIsNone(ledger.snapshot()["actual_billed_usd"])
        self.assertEqual(ledger.snapshot()["committed_upper_bound_usd"], D("1"))

    def test_unknown_holds_budget(self):
        ledger = self.ledger(total=D("1"))
        ledger.reserve("a", "r", D("1"))
        ledger.mark_unknown("a")
        self.assertEqual(ledger.snapshot()["unknown_held_usd"], D("1"))
        self.assertIsNone(ledger.snapshot()["estimated_total_usd"])
        self.assertEqual(ledger.snapshot()["known_estimated_subtotal_usd"], D(0))
        with self.assertRaises(ValueError):
            ledger.reserve("b", "r", D("0.1"))

    def test_retry_caps_every_attempt(self):
        ledger = self.ledger(attempts=2)
        ledger.reserve("a", "r", D("0.2"))
        ledger.mark_unknown("a")
        ledger.reserve("b", "r", D("0.2"))
        with self.assertRaises(ValueError):
            ledger.reserve("c", "r", D("0.2"))

    def test_duplicate_reservation_is_not_double_counted(self):
        ledger = self.ledger()
        a = ledger.reserve("a", "r", D("1"))
        self.assertEqual(a, ledger.reserve("a", "r", D("1")))
        self.assertEqual(ledger.snapshot()["reserved_usd"], D("1"))
        for request, amount in (("other", D("1")), ("r", D("0.5"))):
            with self.assertRaises(ValueError):
                ledger.reserve("a", request, amount)

    def test_settlement_idempotency_and_conflicting_rate(self):
        ledger = self.ledger()
        ledger.reserve("a", "r", D("1"))
        usage = b.Usage(10, 20)
        ledger.settle("a", usage, self.rate())
        ledger.settle("a", usage, self.rate())
        self.assertEqual(ledger.snapshot()["estimated_total_usd"], D("0.0011"))
        with self.assertRaises(ValueError):
            ledger.settle("a", b.Usage(10, 21), self.rate())
        with self.assertRaises(ValueError):
            ledger.settle("a", usage, b.RateManifest("v2", "other", D(1), D(2)))
        with self.assertRaises(ValueError):
            ledger.mark_unknown("a")

    def test_late_usage_reconciles_unknown(self):
        ledger = self.ledger()
        ledger.reserve("a", "r", D("1"))
        ledger.mark_unknown("a")
        ledger.settle("a", b.Usage(10, 20), self.rate())
        self.assertFalse(ledger.snapshot()["has_unknown_usage"])
        self.assertEqual(ledger.snapshot()["committed_upper_bound_usd"], D(1))

    def test_overrun_freezes_new_reservations(self):
        ledger = self.ledger()
        ledger.reserve("a", "r", D("1"))
        ledger.settle("a", b.Usage(1000000, 0), self.rate())
        self.assertTrue(ledger.snapshot()["blocked_by_overrun"])
        self.assertEqual(ledger.snapshot()["committed_upper_bound_usd"], D(10))
        with self.assertRaises(ValueError):
            ledger.reserve("b", "other", D("0.1"))

    def test_invalid_money(self):
        for bad in (True, 1.0, "1", D("NaN"), D("Infinity"), D("-1")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                b.OfflineBudgetLedger(bad, D(1), 1)
            with self.assertRaises(ValueError):
                b.RateManifest("v", "m", bad, D(1))

    def test_invalid_counts(self):
        for bad in (True, 1.0, "1", -1, None, D("NaN")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                b.Usage(bad, 1)
        for bad in (True, 0, -1, 1.0):
            with self.assertRaises(ValueError):
                self.ledger(attempts=bad)

    def test_attempt_limit(self):
        ledger = self.ledger()
        for amount in (D("1.1"), D(0), D("NaN")):
            with self.assertRaises(ValueError):
                ledger.reserve("a", "r", amount)
        with self.assertRaises(ValueError):
            ledger.reserve("", "r", D(1))

    def test_cache_unknown_fails_closed(self):
        with self.assertRaises(ValueError):
            b.rated_cost(b.Usage(10, 20, 100, 30), self.rate())
        rate = b.RateManifest("cache-v1", "m", D(10), D(50), D(12.5), D(1))
        self.assertEqual(b.rated_cost(b.Usage(10, 20, 100, 30), rate), D("0.00238"))

    def test_parse_missing_or_extended_usage(self):
        for raw in ({}, {"input_tokens": 0}, {"input_tokens": 0, "output_tokens": None},
                    {"input_tokens": 0, "output_tokens": 0, "server_tool_use": {}}, None):
            with self.assertRaises(ValueError):
                b.parse_usage(raw)
        self.assertEqual(b.parse_usage({"input_tokens": 0, "output_tokens": 0}), b.Usage(0, 0))

    def events(self):
        return [{"type": "message_start", "message": {"usage": {"input_tokens": 10, "output_tokens": 1}}},
                {"type": "content_block_delta", "delta": {"text": "synthetic"}},
                {"type": "message_delta", "usage": {"output_tokens": 20}},
                {"type": "message_stop"}]

    def test_stream_uses_cumulative_final_output(self):
        self.assertEqual(b.parse_stream_usage(self.events()), b.Usage(10, 20))

    def test_interrupted_or_invalid_stream_is_unknown(self):
        events = self.events()
        for broken in ([], events[:-1], events[1:], events + events,
                       events[:1] + [{"type": "error"}],
                       events[:1] + [{"type": "billing_adjustment", "usage": {"server_tool_use": {}}}] + events[1:],
                       events[:1] + [{"type": "message_delta", "usage": {"output_tokens": 0}}, events[-1]],
                       events[:1] + [events[-1]], [None]):
            with self.subTest(broken=broken):
                self.assertIsNone(b.parse_stream_usage(broken))

    def test_ambient_decimal_precision_cannot_weaken_cap(self):
        with localcontext() as context:
            context.prec = 2
            ledger = self.ledger(total=D("1.001"))
            ledger.reserve("a", "r", D("1"))
            ledger.reserve("b", "r", D("0.001"))
            with self.assertRaises(ValueError):
                ledger.reserve("c", "r", D("0.001"))
            self.assertEqual(ledger.snapshot()["committed_upper_bound_usd"], D("1.001"))
            self.assertEqual(b.rated_cost(b.Usage(123456, 789012), self.rate()), D("40.68516"))

    def test_unsupported_magnitude_or_precision_rejected(self):
        for bad in (D("1e13"), D("1e-25")):
            with self.assertRaises(ValueError):
                self.ledger(total=bad)
        with self.assertRaises(ValueError):
            b.Usage(10**12 + 1, 0)

    def test_concurrent_attempts_cannot_oversubscribe(self):
        ledger = self.ledger(total=D("1"))
        def reserve(i):
            try:
                ledger.reserve(str(i), str(i), D("0.1"))
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(reserve, range(100))), 10)
        self.assertEqual(ledger.snapshot()["committed_upper_bound_usd"], D("1"))


if __name__ == "__main__":
    unittest.main()
