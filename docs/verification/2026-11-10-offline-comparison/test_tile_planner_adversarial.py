"""Independent geometry coverage and model-cap tests."""
import unittest
from pure_tile_planner import InputCap, plan
class IndependentTileTests(unittest.TestCase):
    def test_dense_dimension_matrix_has_exact_partition_and_preserves_pixels(self):
        cap = InputCap("synthetic", "test-v1", "synthetic-only", 100, 10000, True)
        for side in range(1, 10):
            for overlap in range(side):
                for width in range(1, 20):
                    result = plan(width, 13, side=side, overlap=overlap, cap=cap, run_limit=10000)
                    tiles = result["tiles"]
                    self.assertFalse(result["executable"])
                    self.assertEqual(result["page_px"], [width, 13])
                    area = 0
                    for tile in tiles:
                        left, top, right, bottom = tile["window_px"]
                        x0, y0, x1, y1 = tile["core_half_px"]
                        self.assertTrue(0 <= left < right <= width)
                        self.assertTrue(0 <= top < bottom <= 13)
                        self.assertTrue(2*left <= x0 < x1 <= 2*right)
                        self.assertTrue(2*top <= y0 < y1 <= 2*bottom)
                        area += (x1-x0)*(y1-y0)
                    self.assertEqual(area, 4*width*13)
                    for x in range(width):
                        for y in range(13):
                            self.assertEqual(sum(a<=2*x+1<c and b<=2*y+1<d for a,b,c,d in (t["core_half_px"] for t in tiles)), 1)
    def test_truthy_unverified_cap_is_not_verification(self):
        for verified in (1, "yes", None, False):
            cap=InputCap("synthetic", "v1", "test", 100, 10000, verified)
            result=plan(5,5,side=5,overlap=0,cap=cap)
            self.assertEqual(result["status"], "unverified_model_cap")
            self.assertEqual(result["tiles"], [])
    def test_budget_block_retains_all_windows(self):
        cap=InputCap("synthetic", "v1", "test", 100, 10000, True)
        allowed=plan(17,19,side=5,overlap=2,cap=cap,run_limit=100)
        blocked=plan(17,19,side=5,overlap=2,cap=cap,run_limit=1)
        self.assertEqual(blocked["status"],"budget_blocked")
        self.assertEqual(allowed["tiles"],blocked["tiles"])
    def test_resource_limits_precede_window_materialization(self):
        cap=InputCap("synthetic", "v1", "test", 100, 10000, True)
        result=plan(1000000,1000000,side=1,overlap=0,cap=cap)
        self.assertEqual(result["status"],"planning_resource_limit")
        self.assertEqual(result["required_tiles"],10**12)
        self.assertEqual(result["tiles"],[])
        self.assertEqual(plan(1000000,1000000,side=1,overlap=0)["status"],"unverified_model_cap")
        with self.assertRaises(ValueError): plan(1000001,1,side=1,overlap=0,cap=cap)
    def test_extent_is_independent_of_ambient_decimal_precision(self):
        from decimal import localcontext
        from pure_tile_planner import pixel_extent
        with localcontext() as context:
            context.prec=2
            self.assertEqual(pixel_extent("84.000001",200),234)
            self.assertEqual(pixel_extent("4833.44",200),13427)
if __name__ == "__main__": unittest.main()
