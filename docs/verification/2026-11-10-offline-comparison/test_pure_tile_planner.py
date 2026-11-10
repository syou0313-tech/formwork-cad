import unittest
from pure_tile_planner import InputCap, axis_windows, pixel_extent, plan

CAP = InputCap("synthetic-only", "v1", "synthetic test contract", 3072, 3072**2, True)

class PlannerTests(unittest.TestCase):
    def test_full_coverage_and_cores(self):
        for w in [1, 7, 8, 9, 15, 16, 17, 51]:
            for h in [1, 8, 9, 17, 29]:
                for overlap in [0, 1, 3, 7]:
                    p=plan(w,h,side=8,overlap=overlap,cap=CAP,run_limit=10000)
                    self.assertTrue(p['budget_fits'])
                    for y in range(h):
                        for x in range(w):
                            self.assertTrue(any(a<=x<c and b<=y<d for a,b,c,d in (t['window_px'] for t in p['tiles'])))
                            self.assertEqual(1,sum(a<=2*x+1<c and b<=2*y+1<d for a,b,c,d in (t['core_half_px'] for t in p['tiles'])))
                    for t in p['tiles']:
                        a,b,c,d=t['window_px']; e,f,g,i=t['core_half_px']
                        self.assertTrue(2*a<=e<g<=2*c and 2*b<=f<i<=2*d)
    def test_known_large_page_budget_stops(self):
        p=plan(12571,13427,side=3072,overlap=320,cap=CAP)
        self.assertEqual((25,'budget_blocked',False),(p['required_tiles'],p['status'],p['executable']))
    def test_unknown_cap_stops(self):
        self.assertEqual([],plan(8,8,side=8,overlap=1)['tiles'])
    def test_long_edge_and_area_stop(self):
        for cap in [InputCap('test','1','test',7,64,True),InputCap('test','1','test',8,63,True)]:
            self.assertEqual('crop_exceeds_model_cap',plan(8,8,side=8,overlap=1,cap=cap)['status'])
    def test_extent_ceiling(self):
        self.assertEqual(12571,pixel_extent('4525.5',200))
        self.assertEqual(13427,pixel_extent('4833.44',200))
        self.assertEqual(234,pixel_extent('84.000001',200))
    def test_invalid(self):
        for dims in [(True,2),(0,2),(2,-1),(2,2.1)]:
            with self.assertRaises(ValueError): plan(*dims,side=8,overlap=1,cap=CAP)
        for overlap in [-1,8,True,1.5]:
            with self.assertRaises(ValueError): axis_windows(10,8,overlap)
        for pts in ['NaN','Infinity','-1',True]:
            with self.assertRaises(ValueError): pixel_extent(pts,200)
    def test_resource_and_decimal_context(self):
        from decimal import localcontext
        with localcontext() as ctx:
            ctx.prec = 2
            self.assertEqual(234, pixel_extent('84.000001',200))
            self.assertEqual(13427, pixel_extent('4833.44',200))
        self.assertEqual('unverified_model_cap',plan(1000000,1000000,side=1,overlap=0)['status'])
        self.assertEqual('planning_resource_limit',plan(1000000,1000000,side=1,overlap=0,cap=CAP)['status'])
        for args in [('1e1000000',200),('1e-1000000',200),('bad',200)]:
            with self.assertRaises(ValueError): pixel_extent(*args)
        with self.assertRaises(ValueError): plan(1000001,1,side=1,overlap=0,cap=CAP)
    def test_no_execution_authorization(self):
        p=plan(8,8,side=8,overlap=0,cap=CAP)
        self.assertEqual('geometry_ready',p['status']); self.assertFalse(p['executable'])

if __name__=='__main__': unittest.main()
