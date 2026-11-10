import unittest
from cost_plan import *
class CostPlanTests(unittest.TestCase):
    def test_visual_native(self): self.assertEqual(visual_tokens(1792,1792),4096)
    def test_visual_padding(self): self.assertEqual(visual_tokens(1793,1793),4225)
    def test_reject_3072(self):
        with self.assertRaises(ValueError): visual_tokens(3072,3072)
    def test_reject_token_even_within_edge(self):
        with self.assertRaises(ValueError): visual_tokens(2576,2576)
    def test_two_pages(self): self.assertEqual(tiles(12571)*tiles(13427)*2,162)
    def test_integer_edge(self):
        self.assertEqual(tiles(1792),1); self.assertEqual(tiles(1793),2)
    def test_bad_numeric(self):
        for bad in [True,1.1,-1,"1",float("inf")]:
            with self.assertRaises(ValueError): price("claude-fable-5-1",bad,8192,1)
    def test_unknown_price(self):
        with self.assertRaises(ValueError): price("unknown",1,1,1)
    def test_per_call(self):
        self.assertEqual(usd(price("claude-fable-5-1",16384,8192,1)),"0.573440")
        self.assertEqual(usd(price("claude-sonnet-5-5",16384,2048,1)),"0.053248")
    def test_scenarios(self):
        s=plan()["scenarios"]
        self.assertEqual([x["max_http_attempts"] for x in s],[12,486,4212,48])
        self.assertEqual(s[0]["conditional_upper_cost_usd"],"4.800512")
        self.assertEqual(s[1]["conditional_upper_cost_usd"],"194.420736")
        self.assertEqual(s[2]["conditional_upper_cost_usd"],"1741.160448")
        self.assertEqual(s[3]["conditional_upper_cost_usd"],"121.110528")
    def test_no_live_authorization(self):
        p=plan()
        self.assertFalse(p["input_limit"]["upper_bound_proven"])
        self.assertIsNone(p["full_comparison_actual_total"])
        for s in p["scenarios"]:
            self.assertFalse(s["executable"]); self.assertFalse(s["user_approved"])
            self.assertIsNone(s["actual_cost_usd"])
    def test_legacy_cap_insufficient(self):
        self.assertFalse(plan()["scenarios"][-1]["cap_covers_conditional_reservation"])
if __name__=="__main__": unittest.main()
