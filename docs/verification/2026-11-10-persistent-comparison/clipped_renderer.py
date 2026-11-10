"""Isolated offline Poppler clip proof. Not imported by the product or an AI route.
Geometry can be source-SHA-bound Windows pypdf metadata, or caller-supplied.
pdfinfo is only a rounded consistency check, never exact geometry evidence.
No resizing, no automatic batching, no network or database operation.
"""
import hashlib
import json
import math
import os
from pathlib import Path
from decimal import Decimal
import resource
import subprocess
import tempfile
import time
from PIL import Image

MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_SIDE = 4096
MAX_PIXELS = 16_777_216
MAX_PAGE_EXTENT = 1_000_000
MAX_RUN_TILES = 12
MAX_TOTAL_PIXELS = 20_000_000


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def _limits():
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
    resource.setrlimit(resource.RLIMIT_FSIZE, (80 * 1024**2, 80 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def bounded_run(args, timeout=20):
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 < timeout <= 30:
        raise ValueError("timeout must be finite and within (0,30]")
    # Files rather than PIPE avoid unbounded diagnostic capture in parent memory.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        result = subprocess.run(args, stdout=out, stderr=err, timeout=timeout,
                                check=False, preexec_fn=_limits,
                                env={**os.environ, "LC_ALL": "C"})
        if result.returncode:
            raise RuntimeError("offline renderer failed: exit " + str(result.returncode))
        out.seek(0)
        text = out.read(65536)
        err.seek(0)
        return (text + err.read(65536)).decode("utf-8", "replace")


def geometry(box, rotation, dpi):
    if type(dpi) is not int or not 1 <= dpi <= 600 or type(rotation) is not int or rotation not in (0, 90, 180, 270):
        raise ValueError("invalid dpi/rotation")
    if not isinstance(box, (list, tuple)) or len(box) != 4 or any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 100000 for v in box):
        raise ValueError("invalid crop box")
    x0,y0,x1,y1 = box
    if x1 <= x0 or y1 <= y0:
        raise ValueError("empty box")
    s = dpi/72
    # PDF bottom-left coordinates -> top-left rotated CropBox raster coordinates.
    affine = {0: [s,0,0,-s,-s*x0,s*y1],
              90: [0,s,s,0,-s*y0,-s*x0],
              180: [-s,0,0,s,s*x1,-s*y0],
              270: [0,-s,-s,0,s*y1,s*x1]}[rotation]
    dec=list(map(lambda x: Decimal(str(x)),box))
    def exact_extent(lo,hi):
        an,ad=lo.as_integer_ratio();bn,bd=hi.as_integer_ratio()
        numerator=(bn*ad-an*bd)*dpi
        denominator=ad*bd*72
        return (numerator+denominator-1)//denominator
    extent = [exact_extent(dec[0],dec[2]),exact_extent(dec[1],dec[3])]
    if rotation in (90,270):
        extent.reverse()
    if max(extent) > MAX_PAGE_EXTENT:
        raise ValueError("page extent resource limit")
    return extent,affine


def render_clips(source, *, crop_box, rotation, dpi, windows, timeout=20, source_metadata=None, verify_full_extent=False):
    """Return in-memory PNGs and an explicitly non-executable offline manifest.

    Requires independently known CropBox/rotation. Optional source_metadata binds
    parser output to source SHA and supports UserUnit1 only. pdfinfo rounds values.
    Small synthetic pages may verify extent through same-DPI full rasterization.
    Full coverage is never certified from expected/rounded extent alone.
    One page only, annotations included, white RGB, no scaling/resampling flags.
    Windows are integer half-open regions in the rotated CropBox raster.
    """
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 < timeout <= 30:
        raise ValueError("invalid timeout")
    deadline = time.monotonic() + 30
    def run(args):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("whole render run deadline exceeded")
        return bounded_run(args, min(timeout, remaining))
    source = Path(source).resolve(strict=True)
    if not source.is_file() or not 0 < source.stat().st_size <= MAX_SOURCE_BYTES:
        raise ValueError("source size/type resource limit")
    if not isinstance(windows, (list,tuple)) or not 1 <= len(windows) <= MAX_RUN_TILES:
        raise ValueError("entire run exceeds 12-tile limit; no truncation/batching")
    extent,affine = geometry(crop_box,rotation,dpi)
    for win in windows:
        if not isinstance(win,(list,tuple)) or len(win) != 4 or any(type(v) is not int for v in win):
            raise ValueError("integer windows required")
        x0,y0,x1,y1=win
        w,h=x1-x0,y1-y0
        if not (0<=x0<x1<=extent[0] and 0<=y0<y1<=extent[1]) or max(w,h)>MAX_SIDE or w*h>MAX_PIXELS:
            raise ValueError("invalid window or clip resource limit")
    if sum((w[2]-w[0])*(w[3]-w[1]) for w in windows) > MAX_TOTAL_PIXELS:
        raise ValueError("aggregate pixel resource limit")
    if type(verify_full_extent) is not bool:
        raise ValueError("verify_full_extent must be bool")
    if verify_full_extent and extent[0]*extent[1]>1_000_000:
        raise ValueError("full extent proof limited to small synthetic pages")
    before = digest(source)
    if source_metadata is not None:
        if source_metadata.get("source_sha256")!=before or source_metadata.get("page_count")!=1 or source_metadata.get("page_index")!=0:
            raise ValueError("metadata source binding mismatch")
        if source_metadata.get("user_unit")!="1":
            raise ValueError("UserUnit other than 1 is unsupported")
        if source_metadata.get("rotation")!=rotation or [Decimal(str(x)) for x in crop_box]!=[Decimal(x) for x in source_metadata.get("crop_box_pt_decimal",[])]:
            raise ValueError("metadata geometry mismatch")
    info = run(["/usr/bin/pdfinfo","-f","1","-l","1","-box",str(source)])
    import re
    if not re.search(r"^Pages:\s+1\s*$",info,re.M) or not re.search(r"^Encrypted:\s+no",info,re.M):
        raise ValueError("only one-page unencrypted PDFs supported")
    found = re.search(r"^Page\s+1 CropBox:\s+([-0-9.]+)\s+([-0-9.]+)\s+([-0-9.]+)\s+([-0-9.]+)",info,re.M)
    rot = re.search(r"^Page\s+1 rot:\s+(\d+)",info,re.M)
    if not found or not rot or int(rot.group(1)) != rotation or any(abs(float(a)-b)>0.0051 for a,b in zip(found.groups(),crop_box)):
        raise ValueError("supplied geometry inconsistent with rounded pdfinfo")
    media = re.search(r"^Page\s+1 MediaBox:\s+([-0-9.]+)\s+([-0-9.]+)\s+([-0-9.]+)\s+([-0-9.]+)",info,re.M)
    version = run(["/usr/bin/pdftoppm","-v"])
    images,tiles = [],[]
    actual_extent=None
    with tempfile.TemporaryDirectory(prefix="cad-clip-proof-") as tmp:
        if verify_full_extent:
            full=Path(tmp)/"extent-proof"
            run(["/usr/bin/pdftoppm","-f","1","-l","1","-singlefile","-cropbox","-r",str(dpi),"-png",str(source),str(full)])
            with Image.open(full.with_suffix(".png")) as im:
                actual_extent=list(im.size)
                if actual_extent!=extent:
                    raise ValueError("actual full raster extent disagrees with expected; no clipping allowed")
        for index,(x0,y0,x1,y1) in enumerate(windows):
            output = Path(tmp)/str(index)
            run(["/usr/bin/pdftoppm","-f","1","-l","1","-singlefile","-cropbox","-r",str(dpi),
                         "-x",str(x0),"-y",str(y0),"-W",str(x1-x0),"-H",str(y1-y0),"-png",str(source),str(output)])
            png = output.with_suffix(".png")
            with Image.open(png) as im:
                if im.size != (x1-x0,y1-y0) or im.mode != "RGB":
                    raise ValueError("actual rendered extent/mode mismatch")
                im.load()
                pixels_hash = hashlib.sha256(im.tobytes()).hexdigest()
            data = png.read_bytes()
            images.append(data)
            tiles.append({"id":index,"window_px":[x0,y0,x1,y1],"crop_png_sha256":hashlib.sha256(data).hexdigest(),
                          "rgb_pixels_sha256":pixels_hash,"size_px":[x1-x0,y1-y0],"resampled":False})
    after=digest(source)
    if before != after:
        raise ValueError("source changed during render; discard all crops")
    # Rectangle sweep gives exact union area; overlap does not inflate coverage.
    xs=sorted({0,extent[0],*[v for w in windows for v in (w[0],w[2])]})
    area=0
    for left,right in zip(xs,xs[1:]):
        intervals=sorted((w[1],w[3]) for w in windows if w[0]<=left and w[2]>=right)
        end=0
        for top,bottom in intervals:
            area+=(right-left)*max(0,bottom-max(top,end))
            end=max(end,bottom)
    return {"status":"offline_only", "executable":False,"model_cap_verified":False,"live_block_reason":"model cap and exact source geometry not independently verified",
            "source_sha256":before,"source_sha256_unchanged":True,"page_index":0,"page_count":1,
            "media_box_pt_rounded":list(map(float,media.groups())) if media else None,
            "crop_box_pt":list(crop_box),"rotation":rotation,"dpi":dpi,"page_px_expected":extent,
            "page_to_pixel_affine":affine,"affine_geometry_origin":"source SHA-bound parser metadata" if source_metadata else "caller supplied; pdfinfo rounded consistency only",
            "source_metadata":source_metadata,
            "renderer":"pdftoppm", "renderer_version":version.splitlines()[0], "renderer_binary_sha256":digest('/usr/bin/pdftoppm'),
            "color":"RGB","background":"white","annotations":"included (Poppler default)",
            "resampled":False,"covered_pixel_area":area,"page_pixel_area":extent[0]*extent[1],
            "expected_extent_coverage":area==extent[0]*extent[1],
            "full_page_coverage":actual_extent is not None and area==extent[0]*extent[1],
            "coverage_basis":"actual same-DPI full raster" if actual_extent else "expected extent only; full page coverage unverified",
            "actual_full_page_extent_verified":actual_extent is not None,
            "actual_page_px":actual_extent,"tiles":tiles},images
