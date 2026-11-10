"""Independent synthetic pixel/affine checks, no customer input."""
import io
from fractions import Fraction
from pathlib import Path
import tempfile
import unittest
from PIL import Image
import clipped_renderer as cr
from test_clipped_renderer import fixture

class IndependentClipTests(unittest.TestCase):
    def test_fractional_box_and_dpi_pixels_and_marker_affine(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf=Path(tmp)/"synthetic.pdf"
            box=[10.125,20.25,110.375,90.625]
            for dpi in (73,101,199,300):
                for rot in (0,90,180,270):
                    with self.subTest(dpi=dpi,rotation=rot):
                        fixture(pdf,box=box,rotation=rot)
                        dims=[Fraction("100.25")*dpi/72,Fraction("70.375")*dpi/72]
                        if rot in (90,270):dims.reverse()
                        w,h=[-(-v.numerator//v.denominator) for v in dims]
                        out=Path(tmp)/"full"
                        cr.bounded_run(["/usr/bin/pdftoppm","-singlefile","-cropbox","-r",str(dpi),"-png",str(pdf),str(out)])
                        windows=[[0,0,w//2+1,h],[w//2,0,w,h],[w-1,h-1,w,h]]
                        meta,images=cr.render_clips(pdf,crop_box=box,rotation=rot,dpi=dpi,windows=windows)
                        with Image.open(out.with_suffix(".png")) as whole:
                            self.assertEqual(whole.size,(w,h))
                            for window,png in zip(windows,images):
                                with Image.open(io.BytesIO(png)) as clip:
                                    self.assertEqual(clip.tobytes(),whole.crop(window).tobytes())
                            # Fixture blue rectangle center (33.5,49.5) independently known.
                            a=meta["page_to_pixel_affine"]
                            x=int(a[0]*33.5+a[2]*49.5+a[4]);y=int(a[1]*33.5+a[3]*49.5+a[5])
                            r,g,b=whole.getpixel((x,y))
                            self.assertLess(r,10);self.assertLess(g,10);self.assertGreater(b,245)
                        self.assertTrue(meta["expected_extent_coverage"])
                        self.assertFalse(meta["full_page_coverage"])
                        self.assertFalse(meta["actual_full_page_extent_verified"])
                        self.assertFalse(meta["model_cap_verified"])

    def test_geometry_is_independent_of_decimal_context(self):
        from decimal import localcontext
        with localcontext() as context:
            context.prec=2
            extent,_=cr.geometry([10,20,110,90],0,200)
            self.assertEqual(extent,[278,195])

    def test_rounding_tolerance_is_not_claimed_as_exact_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf=Path(tmp)/"synthetic.pdf"
            fixture(pdf,box=[0,0,72.004,72],media=[0,0,100,100])
            meta,_=cr.render_clips(pdf,crop_box=[0,0,72,72],rotation=0,dpi=72,windows=[[0,0,72,72]])
            self.assertTrue(meta["expected_extent_coverage"])
            self.assertFalse(meta["full_page_coverage"])
            self.assertFalse(meta["actual_full_page_extent_verified"])
            self.assertIn("expected extent only",meta["coverage_basis"])
            out=Path(tmp)/"actual"
            cr.bounded_run(["/usr/bin/pdftoppm","-singlefile","-cropbox","-r","72","-png",str(pdf),str(out)])
            with Image.open(out.with_suffix(".png")) as whole:
                self.assertEqual(whole.size,(73,72))
            self.assertFalse(meta["executable"])

if __name__=="__main__":unittest.main(verbosity=2)
