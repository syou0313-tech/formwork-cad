"""Runs only tiny generated PDFs through installed Windows Python/pypdf."""
import base64
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from PIL import Image
import clipped_renderer as cr
from test_clipped_renderer import fixture

PYTHON='/mnt/c/Users/syou/AppData/Local/Programs/Python/Python312/python.exe'
SCRIPT='\\\\wsl.localhost\\Ubuntu'+str(Path(__file__).with_name('windows_pdf_metadata.py').resolve()).replace('/','\\')


def metadata(path):
    data=path.read_bytes()
    if len(data)>2*1024*1024:raise ValueError('synthetic bridge input too large')
    p=subprocess.run([PYTHON,'-B',SCRIPT],input=base64.b64encode(data),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
    if p.returncode:raise ValueError('Windows metadata rejected input')
    return json.loads(p.stdout)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='cad-windows-bridge-')
        self.path=Path(self.tmp.name)/'synthetic.pdf'
    def tearDown(self):self.tmp.cleanup()
    def test_fractional_rotation_metadata_and_actual_extent(self):
        box=[10.00001,20.00002,110.00001,90.00002]
        for rotation in (0,90,180,270):
            with self.subTest(rotation=rotation):
                fixture(self.path,box=box,rotation=rotation)
                m=metadata(self.path)
                self.assertEqual(m['crop_box_pt_decimal'],list(map(str,box)))
                self.assertEqual(m['rotation'],rotation)
                extent,_=cr.geometry(box,rotation,200);w,h=extent
                manifest,images=cr.render_clips(self.path,crop_box=box,rotation=rotation,dpi=200,
                    windows=[[0,0,w-1,h],[w-1,0,w,h]],source_metadata=m,verify_full_extent=True)
                self.assertTrue(manifest['actual_full_page_extent_verified'])
                self.assertTrue(manifest['full_page_coverage'])
                self.assertEqual(manifest['actual_page_px'],extent)
                full=self.path.with_name('full')
                cr.bounded_run(['/usr/bin/pdftoppm','-singlefile','-cropbox','-r','200','-png',str(self.path),str(full)])
                with Image.open(full.with_suffix('.png')) as original:
                    for window,data in zip([[0,0,w-1,h],[w-1,0,w,h]],images):
                        with Image.open(io.BytesIO(data)) as clipped:
                            self.assertEqual(clipped.tobytes(),original.crop(window).tobytes())
    def test_nonunit_userunit_rejected(self):
        fixture(self.path,user_unit=2)
        with self.assertRaises(ValueError):metadata(self.path)
    def test_metadata_sha_mismatch_rejected(self):
        fixture(self.path);m=metadata(self.path);m['source_sha256']='0'*64
        with self.assertRaises(ValueError):cr.render_clips(self.path,crop_box=[10,20,110,90],rotation=0,dpi=200,windows=[[0,0,1,1]],source_metadata=m)
    def test_expected_coverage_does_not_imply_actual(self):
        fixture(self.path);m=metadata(self.path)
        out,_=cr.render_clips(self.path,crop_box=[10,20,110,90],rotation=0,dpi=200,windows=[[0,0,278,195]],source_metadata=m)
        self.assertTrue(out['expected_extent_coverage']);self.assertFalse(out['full_page_coverage'])
    def test_rounded_geometry_cannot_certify_extent(self):
        # Both boxes print the same two decimals; true extent is 101x70, not100x70.
        fixture(self.path,box=[10,20,110.001,90])
        with self.assertRaisesRegex(ValueError,'actual full raster extent'):
            cr.render_clips(self.path,crop_box=[10,20,110,90],rotation=0,dpi=72,windows=[[0,0,100,70]],verify_full_extent=True)
    def test_large_full_extent_proof_refused(self):
        fixture(self.path,box=[0,0,4525.5,4833.44],media=[0,0,4525.5,4833.44])
        with self.assertRaises(ValueError):cr.render_clips(self.path,crop_box=[0,0,4525.5,4833.44],rotation=0,dpi=200,windows=[[0,0,1,1]],verify_full_extent=True)

if __name__=='__main__':unittest.main(verbosity=2)
