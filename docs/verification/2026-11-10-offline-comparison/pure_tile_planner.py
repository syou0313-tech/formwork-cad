"""Offline integer geometry only. No renderer, filesystem, network, or runtime imports."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

MAX_PIXEL_EXTENT = 1_000_000
MAX_PLANNED_TILES = 10_000


@dataclass(frozen=True)
class InputCap:
    model: str
    revision: str
    evidence: str
    max_long_edge: int
    max_pixels: int
    verified: bool = False


def positive_int(value, name):
    if type(value) is not int or value <= 0:
        raise ValueError(name + " must be a positive integer")


def pixel_extent(points, dpi):
    """Extent only; renderer must verify actual pixel dimensions and transform."""
    positive_int(dpi, "dpi")
    if isinstance(points, bool) or not isinstance(points, (str, int, float, Decimal)):
        raise ValueError("invalid points")
    if len(str(points)) > 64 or dpi > 10000:
        raise ValueError("point/dpi resource limit")
    try:
        n = Decimal(str(points))
    except InvalidOperation as exc:
        raise ValueError("invalid points") from exc
    if not n.is_finite() or n <= 0:
        raise ValueError("invalid points")
    if len(n.as_tuple().digits) > 32 or abs(n.as_tuple().exponent) > 12:
        raise ValueError("point precision resource limit")
    numerator, denominator = n.as_integer_ratio()
    numerator *= dpi
    denominator *= 72
    extent = (numerator + denominator - 1) // denominator
    if extent > MAX_PIXEL_EXTENT:
        raise ValueError("pixel extent resource limit")
    return extent


def axis_count(length, side, overlap):
    return 1 if length <= side else 1 + (length-side+side-overlap-1)//(side-overlap)


def axis_windows(length, side, overlap):
    positive_int(length, "length")
    positive_int(side, "side")
    if type(overlap) is not int or not 0 <= overlap < side:
        raise ValueError("invalid overlap")
    if length > MAX_PIXEL_EXTENT or axis_count(length, side, overlap) > MAX_PLANNED_TILES:
        raise ValueError("axis resource limit")
    result = []
    start = 0
    while True:
        end = min(start + side, length)
        result.append((start, end))
        if end == length:
            return result
        start += side - overlap


def plan(width, height, *, side, overlap, cap=None, run_limit=12):
    """Never drop windows or lower DPI. Budget/cap failure returns no executable plan.

    Cap is caller-supplied, model/version-specific evidence, not provider discovery.
    Doubled core coordinates avoid half-pixel rounding and define half-open ownership.
    Geometry remains available on a budget block, but executable is always False.
    """
    for value, name in [(width, "width"), (height, "height"), (side, "side"), (run_limit, "run_limit")]:
        positive_int(value, name)
    if type(overlap) is not int or not 0 <= overlap < side:
        raise ValueError("invalid overlap")
    if max(width, height) > MAX_PIXEL_EXTENT:
        raise ValueError("pixel extent resource limit")
    if cap is None or type(cap.verified) is not bool or not cap.verified:
        return {"status": "unverified_model_cap", "executable": False, "tiles": []}
    if not all(isinstance(s, str) and s.strip() for s in (cap.model, cap.revision, cap.evidence)):
        raise ValueError("model, revision and evidence required")
    positive_int(cap.max_long_edge, "max_long_edge")
    positive_int(cap.max_pixels, "max_pixels")
    count = axis_count(width, side, overlap) * axis_count(height, side, overlap)
    if count > MAX_PLANNED_TILES:
        return {"status": "planning_resource_limit", "executable": False,
                "required_tiles": count, "tiles": []}
    xs = axis_windows(width, side, overlap)
    ys = axis_windows(height, side, overlap)
    def bounds(windows, length):
        return [0] + [a[1] + b[0] for a, b in zip(windows, windows[1:])] + [2 * length]
    bx, by = bounds(xs, width), bounds(ys, height)
    tiles = []
    for row, (top, bottom) in enumerate(ys):
        for col, (left, right) in enumerate(xs):
            w, h = right-left, bottom-top
            if max(w, h) > cap.max_long_edge or w*h > cap.max_pixels:
                return {"status": "crop_exceeds_model_cap", "executable": False, "tiles": []}
            tiles.append({"id": len(tiles), "window_px": [left,top,right,bottom],
                          "core_half_px": [bx[col],by[row],bx[col+1],by[row+1]]})
    blocked = len(tiles) > run_limit
    return {"status": "budget_blocked" if blocked else "geometry_ready",
            "executable": False, "reason": "offline_geometry_is_not_execution_authorization",
            "budget_fits": not blocked, "required_tiles": len(tiles), "tiles": tiles,
            "page_px": [width,height], "model": cap.model, "cap_revision": cap.revision}
