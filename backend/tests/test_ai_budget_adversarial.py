"""Independent budget unknown/precision/retry regressions, standalone."""
import unittest
from decimal import Decimal as D, localcontext
from test_ai_usage_budget_offline import b
class IndependentBudgetTests(unittest.TestCase):
    def test_mixed_unknown_preserves_null_total_and_known_subtotal(self):
        l=b.OfflineBudgetLedger(D(2), D(1), 2)
        l.reserve("a", "r", D(1)); l.reserve("b", "r", D(1))
        l.settle("a", b.Usage(1000,0), b.RateManifest("v","m",D(10),D(50)))
        l.mark_unknown("b")
        s=l.snapshot()
        self.assertEqual(s["known_estimated_subtotal_usd"],D("0.01"))
        self.assertIsNone(s["estimated_total_usd"])
        self.assertIsNone(s["actual_billed_usd"])
        self.assertEqual(s["committed_upper_bound_usd"],D(2))
    def test_low_decimal_precision_cannot_allow_overspend(self):
        with localcontext() as ctx:
            ctx.prec=2
            l=b.OfflineBudgetLedger(D(1),D(1),5)
            l.reserve("a","r",D("0.51"))
            with self.assertRaises(ValueError): l.reserve("b","r",D("0.50"))
            self.assertEqual(l.snapshot()["committed_upper_bound_usd"],D("0.51"))
    def test_unknown_event_does_not_become_zero_cost_or_known_usage(self):
        events=[{"type":"message_start","message":{"usage":{"input_tokens":0,"output_tokens":0}}},
                {"type":"billing_adjustment","usage":{"server_tool_use":1}},
                {"type":"message_delta","usage":{"output_tokens":0}}, {"type":"message_stop"}]
        self.assertIsNone(b.parse_stream_usage(events))
    def test_same_request_retry_is_separate_attempt_not_free_replay(self):
        l=b.OfflineBudgetLedger(D(3),D(1),3)
        for i in range(3): l.reserve(str(i),"r",D(1)); l.mark_unknown(str(i))
        self.assertEqual(l.snapshot()["unknown_held_usd"],D(3))
        with self.assertRaises(ValueError): l.reserve("4","r",D(1))
        l.reserve("0","r",D(1))
        self.assertEqual(l.snapshot()["unknown_held_usd"],D(3))
if __name__ == "__main__": unittest.main()
