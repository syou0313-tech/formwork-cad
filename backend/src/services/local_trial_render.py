"""Bounded, original-resolution crops in the drawing viewer's coordinate frame.

PDFs use rotated MediaBox coordinates at 200 dpi, matching the viewer's Poppler
defaults. Images use EXIF orientation and white alpha compositing. JWW uses the
same unresized 3072-pixel raster as the viewer; its padding is resolution-dependent.
No crop is resized. Parsing/decoding runs in a resource-limited child process.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

RENDERER_VERSION = "local-trial-render-v1"
PDF_DPI = 200
MAX_REGION_SIDE = 1792
MAX_REGION_PIXELS = 1792 * 1792
MAX_SOURCE_BYTES = 300 * 1024 * 1024
MAX_RASTER_PIXELS = 40_000_000
MAX_PAGE_EXTENT = 1_000_000
MAX_PNG_BYTES = 16 * 1024 * 1024
WORKER_TIMEOUT_SECONDS = 60


class LocalTrialRenderError(ValueError):
    def __init__(self, code: str, details: dict | None = None):
        self.code = code
        self.details = details or {}
        super().__init__(code)


def _validated_regions(regions):
    if type(regions) not in (list, tuple) or not 1 <= len(regions) <= 4:
        raise LocalTrialRenderError("one_to_four_regions_required")
    result = []
    for region in regions:
        if type(region) not in (list, tuple) or len(region) != 4:
            raise LocalTrialRenderError("invalid_normalized_region")
        if any(type(v) not in (int, float) or not 0 <= v <= 1 or not math.isfinite(v) for v in region):
            raise LocalTrialRenderError("invalid_normalized_region")
        if not (region[0] < region[2] and region[1] < region[3]):
            raise LocalTrialRenderError("empty_or_reversed_region")
        item = tuple(float(v) for v in region)
        if item in result:
            raise LocalTrialRenderError("duplicate_region")
        result.append(item)
    return result


def _pixel_boxes(regions, extent):
    width, height = extent
    if (type(width) is not int or type(height) is not int
            or not 1 <= width <= MAX_PAGE_EXTENT or not 1 <= height <= MAX_PAGE_EXTENT):
        raise LocalTrialRenderError("page_extent_limit")
    boxes = []
    for index, (x0, y0, x1, y1) in enumerate(regions):
        box = [math.floor(x0 * width), math.floor(y0 * height),
               math.ceil(x1 * width), math.ceil(y1 * height)]
        w, h = box[2] - box[0], box[3] - box[1]
        if max(w, h) > MAX_REGION_SIDE or w * h > MAX_REGION_PIXELS:
            raise LocalTrialRenderError("region_too_large", {
                "region_index": index, "width": w, "height": h,
                "max_side": MAX_REGION_SIDE, "max_pixels": MAX_REGION_PIXELS,
                "reason": "画質を維持するため縮小しません。原図上の指定範囲を狭めてください。",
            })
        if box in boxes:
            raise LocalTrialRenderError("duplicate_pixel_region")
        boxes.append(box)
    return boxes


def render_trial_regions(source_bytes: bytes, page: int, regions) -> dict:
    """Return PNG bytes and their verified integer half-open raster bounds.

    This captures no approval and sends nothing. The caller is responsible for
    source authorization, immutable storage and stale selection handling.
    """
    if type(source_bytes) is not bytes or not 0 < len(source_bytes) <= MAX_SOURCE_BYTES:
        raise LocalTrialRenderError("source_size_limit")
    if type(page) is not int or not 1 <= page <= 100000:
        raise LocalTrialRenderError("invalid_page")
    regions = _validated_regions(regions)
    if os.name != "posix":
        raise LocalTrialRenderError("bounded_renderer_requires_posix")
    with tempfile.TemporaryDirectory(prefix="local-trial-render-") as directory:
        root = Path(directory)
        (root / "source").write_bytes(source_bytes)
        (root / "request.json").write_text(json.dumps({"page": page, "regions": regions}))
        with (root / "worker.log").open("wb") as log:
            process = subprocess.Popen(
                [sys.executable, "-B", "-m", "src.services.local_trial_render", "--worker", str(root)],
                stdout=log, stderr=log, start_new_session=True,
                env={**{name: os.environ[name] for name in ("PATH", "PYTHONPATH") if name in os.environ},
                     "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1"},
            )
            try:
                process.wait(timeout=WORKER_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
                raise LocalTrialRenderError("renderer_time_limit") from None
        manifest_path = root / "result.json"
        if not manifest_path.is_file() or manifest_path.stat().st_size > 65536:
            raise LocalTrialRenderError("renderer_failed_or_resource_limit")
        manifest = json.loads(manifest_path.read_text())
        if "error" in manifest:
            raise LocalTrialRenderError(manifest["error"], manifest.get("details"))
        if process.returncode:
            raise LocalTrialRenderError("renderer_failed_or_resource_limit")
        for index, item in enumerate(manifest["images"]):
            path = root / f"crop-{index}.png"
            if not path.is_file() or not 0 < path.stat().st_size <= MAX_PNG_BYTES:
                raise LocalTrialRenderError("crop_output_limit")
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise LocalTrialRenderError("crop_changed")
            item["png"] = data
        return manifest


def _poppler_clip(path, page_number, box, output):
    with output.with_suffix(".log").open("wb") as diagnostics:
        try:
            completed = subprocess.run([
                "pdftoppm", "-f", str(page_number), "-l", str(page_number), "-singlefile",
                "-r", str(PDF_DPI), "-x", str(box[0]), "-y", str(box[1]),
                "-W", str(box[2]), "-H", str(box[3]),
                "-png", str(path), str(output.with_suffix("")),
            ], stdout=diagnostics, stderr=diagnostics, timeout=20, check=False)
        except subprocess.TimeoutExpired:
            raise LocalTrialRenderError("renderer_time_limit") from None
    if completed.returncode:
        raise LocalTrialRenderError("pdf_clip_failed_or_resource_limit")


def _verified_pdf_extent(path, page_number, estimated):
    from PIL import Image
    if any(not 1 <= value <= MAX_PAGE_EXTENT for value in estimated):
        raise LocalTrialRenderError("page_extent_limit")
    extent = []
    # Poppler's floating-point multiplication can round an exact integer edge
    # up by one pixel (e.g. 36.72 pt -> 103 px at 200 dpi). Measure only tiny
    # edge strips in the same renderer rather than allocate a full-page raster.
    for axis, value in enumerate(estimated):
        start = max(0, value - 2)
        box = [start, 0, 4, 1] if axis == 0 else [0, start, 1, 4]
        output = path.parent / f"extent-{axis}.png"
        _poppler_clip(path, page_number, box, output)
        if not output.is_file() or output.stat().st_size > 65536:
            raise LocalTrialRenderError("pdf_extent_unverified")
        with Image.open(output) as probe:
            actual = start + probe.size[axis]
            if (probe.size[1 - axis] != 1 or not 1 <= probe.size[axis] < 4
                    or abs(actual - value) > 1 or actual > MAX_PAGE_EXTENT):
                raise LocalTrialRenderError("pdf_extent_unverified")
            probe.verify()
        extent.append(actual)
    return extent


def _pdf_metadata(path, page_number):
    from pypdf import PdfReader, __version__
    from pypdf.generic import BooleanObject
    reader = PdfReader(path, strict=True)
    if reader.is_encrypted:
        raise LocalTrialRenderError("encrypted_pdf_not_supported")
    count = len(reader.pages)
    if not 1 <= page_number <= count <= 100000:
        raise LocalTrialRenderError("page_unavailable")
    page = reader.pages[page_number - 1]
    unit = page.get("/UserUnit", 1)
    if isinstance(unit, BooleanObject) or float(unit) != 1:
        raise LocalTrialRenderError("pdf_user_unit_not_supported")
    rotation = page.get("/Rotate", 0)
    if isinstance(rotation, BooleanObject) or rotation not in (0, 90, 180, 270):
        raise LocalTrialRenderError("pdf_rotation_not_supported")
    box = [float(v) for v in page.mediabox]
    if len(box) != 4 or any(not math.isfinite(v) or abs(v) > 1_000_000 for v in box):
        raise LocalTrialRenderError("invalid_pdf_media_box")
    x0, y0, x1, y1 = box
    if not (x0 < x1 and y0 < y1):
        raise LocalTrialRenderError("invalid_pdf_media_box")
    extent = [math.ceil((x1 - x0) * PDF_DPI / 72), math.ceil((y1 - y0) * PDF_DPI / 72)]
    if rotation in (90, 270):
        extent.reverse()
    extent = _verified_pdf_extent(path, page_number, extent)
    return {"page_count": count, "page_extent_px": extent, "dpi": PDF_DPI,
            "coordinate_basis": "rotated_media_box", "media_box_pt": box,
            "rotation": int(rotation), "user_unit": 1, "parser_version": __version__}


def _normalize_image(path, page_number):
    import warnings
    from PIL import Image, ImageOps
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path) as source:
            count = getattr(source, "n_frames", 1)
            if not 1 <= page_number <= count <= 256:
                raise LocalTrialRenderError("page_unavailable")
            source.seek(page_number - 1)
            if source.width * source.height > MAX_RASTER_PIXELS:
                raise LocalTrialRenderError("source_raster_limit")
            image = ImageOps.exif_transpose(source.copy())
            if "A" in image.getbands() or "transparency" in image.info:
                rgba = image.convert("RGBA")
                image = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("RGB")
            else:
                image = image.convert("RGB")
    return image, {"page_count": count, "page_extent_px": list(image.size), "dpi": None,
                   "coordinate_basis": "exif_oriented_original_pixels"}


def _worker(root):
    import io
    from PIL import Image
    from src.services.drawing_preprocess_service import DrawingPreprocessService, SUPPORTED_IMAGE_MIMES
    from src.services.jww_preprocess_service import JWW_MIME, JwwPreprocessService
    request = json.loads((root / "request.json").read_text())
    page, regions = request["page"], _validated_regions(request["regions"])
    path = root / "source"
    with path.open("rb") as stream:
        mime = DrawingPreprocessService.detect_mime(stream.read(32))
    raster = None
    if mime == "application/pdf":
        metadata = _pdf_metadata(path, page)
    elif mime in SUPPORTED_IMAGE_MIMES:
        # Pillow may decode truncated PNG/JPEG endings without rejecting them.
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 12))
            ending = stream.read()
        if ((mime == "image/png" and ending != b"\x00\x00\x00\x00IEND\xaeB`\x82")
                or (mime == "image/jpeg" and not ending.endswith(b"\xff\xd9"))):
            raise LocalTrialRenderError("source_image_incomplete")
        raster, metadata = _normalize_image(path, page)
    elif mime == JWW_MIME:
        if page != 1:
            raise LocalTrialRenderError("page_unavailable")
        # The viewer renders at 150 dpi-equivalent (3072 long side), then only
        # resizes for display. Reuse that raster to preserve its integer padding.
        png, _ = JwwPreprocessService.render_png(path.read_bytes(), long_side=3072)
        raster = Image.open(io.BytesIO(png)).convert("RGB")
        metadata = {"page_count": 1, "page_extent_px": list(raster.size), "dpi": None,
                    "coordinate_basis": "jww_view_raster_3072"}
    else:
        raise LocalTrialRenderError("unsupported_source_format")
    boxes = _pixel_boxes(regions, metadata["page_extent_px"])
    images = []
    for index, box in enumerate(boxes):
        output = root / f"crop-{index}.png"
        if mime == "application/pdf":
            _poppler_clip(path, page, [box[0], box[1], box[2] - box[0], box[3] - box[1]], output)
        else:
            raster.crop(box).save(output, format="PNG")
        if not output.is_file() or not 0 < output.stat().st_size <= MAX_PNG_BYTES:
            raise LocalTrialRenderError("crop_output_limit")
        with Image.open(output) as crop:
            if crop.size != (box[2] - box[0], box[3] - box[1]) or crop.mode != "RGB":
                raise LocalTrialRenderError("rendered_geometry_mismatch")
            crop.load()
        data = output.read_bytes()
        images.append({"pixel_bbox": box, "width": box[2] - box[0], "height": box[3] - box[1],
                       "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)})
    return {"source_mime": mime, "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "page": page, "renderer_version": RENDERER_VERSION,
            "resampled": False, "color": "RGB", "background": "white",
            "images": images, **metadata}


def _worker_main(root):
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (1024 * 1024**2, 1024 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CPU, (40, 40))
    resource.setrlimit(resource.RLIMIT_FSIZE, (128 * 1024**2, 128 * 1024**2))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        result = _worker(root)
    except LocalTrialRenderError as exc:
        result = {"error": exc.code, "details": exc.details}
    except Exception:
        result = {"error": "source_decode_failed_or_resource_limit"}
    (root / "result.json").write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--worker":
        raise SystemExit(2)
    _worker_main(Path(sys.argv[2]))
