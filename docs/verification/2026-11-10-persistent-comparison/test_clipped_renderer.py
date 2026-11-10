import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from PIL import Image
import clipped_renderer as cr


def fixture(path, box=(10,20,110,90), rotation=0, media=(0,0,130,120), user_unit=1):
    # Minimal ASCII PDF with exact known coordinates. No external PDF generator.
    stream=b"0 0 0 RG 0.5 w 11 21 m 109 89 l S 0 0 1 rg 25 35 17 29 re f 1 0 0 RG 2 w 12 23 95 64 re S"
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             ("<< /Type /Page /Parent 2 0 R /MediaBox [%s] /CropBox [%s] /Rotate %d /UserUnit %s /Resources << >> /Contents 4 0 R >>" % (' '.join(map(str,media)),' '.join(map(str,box)),rotation,str(user_unit))).encode(),
             b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream"]
    data=bytearray(b"%PDF-1.4\n"); offsets=[0]
    for n,obj in enumerate(objects,1):
        offsets.append(len(data)); data.extend(str(n).encode()+b" 0 obj\n"+obj+b"\nendobj\n")
    xref=len(data); data.extend(b"xref\n0 5\n0000000000 65535 f \n")
    for off in offsets[1:]: data.extend(("%010d 00000 n \n"%off).encode())
    data.extend(("trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"%xref).encode())
    path.write_bytes(data)


class ClipTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='cad-clip-test-')
        self.root=Path(self.tmp.name); self.pdf=self.root/'fixture.pdf'; fixture(self.pdf)
    def tearDown(self): self.tmp.cleanup()
    def render(self, **kw):
        args=dict(crop_box=[10,20,110,90],rotation=0,dpi=200,windows=[[0,0,100,100]])
        args.update(kw); return cr.render_clips(self.pdf,**args)
    def test_rotation_cropbox_and_one_pixel_edges_match_whole(self):
        for rotation in (0,90,180,270):
            with self.subTest(rotation=rotation):
                fixture(self.pdf,rotation=rotation)
                extent,_=cr.geometry([10,20,110,90],rotation,200); w,h=extent
                prefix=self.root/'full'
                cr.bounded_run(['/usr/bin/pdftoppm','-singlefile','-cropbox','-r','200','-png',str(self.pdf),str(prefix)])
                with Image.open(prefix.with_suffix('.png')) as full:
                    self.assertEqual(full.size,(w,h))
                    windows=[[0,0,w-1,h],[w-1,0,w,h],[0,h-1,w,h],[3,7,min(w,80),min(h,90)]]
                    m,images=self.render(rotation=rotation,windows=windows,verify_full_extent=True)
                    self.assertTrue(m['full_page_coverage']); self.assertFalse(m['executable'])
                    for window,data in zip(windows,images):
                        with Image.open(io.BytesIO(data)) as crop:
                            self.assertEqual(crop.tobytes(),full.crop(window).tobytes())
    def test_huge_page_small_clip_bounded(self):
        box=[0,0,4525.5,4833.44]; fixture(self.pdf,box=box,media=box)
        m,images=self.render(crop_box=box,windows=[[12570,13426,12571,13427]])
        self.assertEqual(m['page_px_expected'],[12571,13427]); self.assertFalse(m['full_page_coverage'])
        self.assertEqual(m['covered_pixel_area'],1); self.assertEqual(len(images),1)
    def test_disjoint_coverage_is_not_successful_full_page(self):
        m,_=self.render(windows=[[0,0,1,1],[2,0,3,1]])
        self.assertEqual(m['covered_pixel_area'],2); self.assertFalse(m['full_page_coverage'])
    def test_duplicate_overlap_not_double_counted(self):
        m,_=self.render(windows=[[0,0,100,100]]*2)
        self.assertEqual(m['covered_pixel_area'],10000)
    def test_bad_pdf_rejected(self):
        self.pdf.write_bytes(b'not a PDF')
        with self.assertRaises(RuntimeError): self.render()
    def test_limits_and_invalid_types(self):
        for kwargs in [dict(dpi=True),dict(dpi=200.0),dict(dpi=601),dict(rotation=45),dict(crop_box=[0,0,float('nan'),10]),dict(windows=[[0,0,1,1]]*13),dict(windows=[[0,0,0,1]]),dict(windows=[[0,0,True,1]]),dict(windows=[[0,0,279,195]]),dict(timeout=float('inf'))]:
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError): self.render(**kwargs)
        box=[0,0,5000,5000];fixture(self.pdf,box=box,media=box)
        with self.assertRaises(ValueError): self.render(crop_box=box,dpi=72,windows=[[0,0,4096,4096]]*2)
    def test_source_byte_limit(self):
        with self.pdf.open("wb") as f: f.truncate(cr.MAX_SOURCE_BYTES+1)
        with self.assertRaises(ValueError): self.render()
    def test_memory_limit_real_child(self):
        with self.assertRaises(RuntimeError):cr.bounded_run(["/usr/bin/python3","-c","bytearray(700*1024*1024)"])
    def test_geometry_mismatch_rejected(self):
        with self.assertRaises(ValueError):self.render(rotation=90)
        with self.assertRaises(ValueError):self.render(crop_box=[0,0,100,70])
    def test_timeout_real_child_is_killed(self):
        with self.assertRaises(subprocess.TimeoutExpired):cr.bounded_run(['/usr/bin/sleep','2'],timeout=0.01)
    def test_affine_corner_mapping(self):
        box=[10,20,110,90]
        for rotation in (0,90,180,270):
            extent,a=cr.geometry(box,rotation,72)
            mapped={(round(a[0]*x+a[2]*y+a[4],6),round(a[1]*x+a[3]*y+a[5],6)) for x in (10,110) for y in (20,90)}
            self.assertEqual(mapped,{(0,0),(extent[0],0),(0,extent[1]),tuple(extent)})
    def test_decimal_context_does_not_change_extents(self):
        from decimal import localcontext
        with localcontext() as ctx:
            ctx.prec=2
            extent,_=cr.geometry([10.00001,20.00002,110.00001,90.00002],0,200)
            self.assertEqual(extent,[278,195])
    def test_source_change_rejected(self):
        from unittest.mock import patch
        original=cr.digest; counter=[0]
        def changed(path):
            if Path(path)==self.pdf:
                counter[0]+=1
                if counter[0]==2:return '0'*64
            return original(path)
        with patch.object(cr,'digest',side_effect=changed),self.assertRaises(ValueError):self.render()

if __name__=='__main__':unittest.main(verbosity=2)
