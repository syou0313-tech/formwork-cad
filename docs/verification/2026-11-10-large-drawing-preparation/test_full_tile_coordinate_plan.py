import json
import unittest
from fractions import Fraction
from pathlib import Path
from full_tile_coordinate_plan import make, axis, validate_axis, ceil_fraction
P=Path(__file__).resolve().parent
class FullTileGeometryTests(unittest.TestCase):
    def test_exact_pixel_extent(self):
        self.assertEqual(ceil_fraction(Fraction("4525.50167")*200/72),12571)
        self.assertEqual(ceil_fraction(Fraction("4833.44384")*200/72),13427)
    def test_full_record_and_core_coverage(self):
        plan=make((P/"source-metadata.json").read_bytes())
        self.assertEqual(plan["total_tile_count"],162)
        for p in plan["pages"]:
            self.assertEqual(p["grid"],[9,9])
            self.assertEqual(p["core_area_px"],12571*13427)
            self.assertEqual(len({t["tile_id"] for t in p["tile_coordinates"]}),81)
            for row in range(9):
                ts=[t for t in p["tile_coordinates"] if t["row"]==row]
                self.assertEqual(ts[0]["crop_bbox_px_half_open"][0],0)
                self.assertEqual(ts[-1]["crop_bbox_px_half_open"][2],12571)
            for col in range(9):
                ts=[t for t in p["tile_coordinates"] if t["column"]==col]
                self.assertEqual(ts[0]["crop_bbox_px_half_open"][1],0)
                self.assertEqual(ts[-1]["crop_bbox_px_half_open"][3],13427)
            self.assertFalse(p["actual_full_render_coverage_verified"])
    def test_right_bottom_exact_pdf_clip(self):
        p=make((P/"source-metadata.json").read_bytes())["pages"][0]
        last=p["tile_coordinates"][-1]
        self.assertEqual(last["crop_bbox_px_half_open"],[11776,11776,12571,13427])
        self.assertEqual(last["expected_image_px"],[795,1651])
        b=list(map(Fraction,last["pdf_clip_bbox_pt_exact_rational"]))
        self.assertEqual(b[1],0);self.assertEqual(b[2],Fraction("4525.50167"))
    def test_detect_gap_or_edge_loss(self):
        a=axis(12571);a[-1]["end"]-=1
        with self.assertRaises(AssertionError):validate_axis(a,12571)
        a=axis(12571);a[1]["core_start"]+=1
        with self.assertRaises(AssertionError):validate_axis(a,12571)
    def test_reproducible_json_and_not_executable(self):
        computed=make((P/"source-metadata.json").read_bytes())
        self.assertEqual(computed,json.loads((P/"full-tile-coordinate-plan.json").read_text()))
        self.assertFalse(computed["executable"])
        self.assertFalse(computed["actual_full_render_coverage_verified"])
if __name__=="__main__":unittest.main()
