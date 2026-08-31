"""Pure image tiling geometry for large, already-rendered drawing pages.

This module deliberately owns only pixel geometry and image crops.  AI merge policy
belongs to :mod:`tiled_extraction_service`, so PDF/JWW rendering remains a single
upstream operation and every scheduled window is cropped exactly once.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Sequence

from PIL import Image

DEFAULT_TILE_SIZE = 3072
# 320px avoids a near-empty third row for the known 8192x~5786 JWW page while
# retaining roughly ten percent overlap for symbols crossing a crop boundary.
DEFAULT_TILE_OVERLAP = 320
DEFAULT_MAX_TILES = 12
DEFAULT_OVERVIEW_MAX_SIDE = 4096

WindowPx = tuple[int, int, int, int]
CorePx = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class TileDescriptor:
    """Immutable row-major tile geometry.

    ``window_px`` is the source crop ``(left, top, right, bottom)``.  ``core_px``
    is its ownership region in page pixels.  Cores use half-open semantics; an
    observation whose bbox centre lies on a shared boundary belongs to the tile
    on the right/bottom.
    """

    tile_id: int
    row: int
    col: int
    page_size: tuple[int, int]
    window_px: WindowPx
    core_px: CorePx

    def as_metadata(self) -> dict[str, int | list[int | float]]:
        """Return the content-free geometry passed to the tile AI call."""

        return {
            "tile_id": self.tile_id,
            "row": self.row,
            "col": self.col,
            "page_size": list(self.page_size),
            "window_px": list(self.window_px),
            "core_px": list(self.core_px),
        }


@dataclass(frozen=True, slots=True)
class TileCrop:
    tile: TileDescriptor
    image_data: bytes


class ImageTilingService:
    """Plan deterministic tiles, crop PNGs, and map tile-local bboxes."""

    def __init__(
        self,
        tile_size: int = DEFAULT_TILE_SIZE,
        overlap: int = DEFAULT_TILE_OVERLAP,
        max_tiles: int = DEFAULT_MAX_TILES,
    ) -> None:
        if isinstance(tile_size, bool) or not isinstance(tile_size, int) or tile_size <= 0:
            raise ValueError("tile_size must be a positive integer")
        if isinstance(overlap, bool) or not isinstance(overlap, int) or overlap < 0:
            raise ValueError("overlap must be a nonnegative integer")
        if overlap >= tile_size:
            raise ValueError("overlap must be smaller than tile_size")
        if isinstance(max_tiles, bool) or not isinstance(max_tiles, int) or max_tiles <= 0:
            raise ValueError("max_tiles must be a positive integer")
        self.tile_size = tile_size
        self.overlap = overlap
        self.max_tiles = max_tiles

    def _axis_windows(self, length: int) -> list[tuple[int, int]]:
        if length <= self.tile_size:
            return [(0, length)]

        step = self.tile_size - self.overlap
        windows: list[tuple[int, int]] = []
        start = 0
        while True:
            end = min(start + self.tile_size, length)
            windows.append((start, end))
            if end == length:
                break
            start += step
        return windows

    @staticmethod
    def _axis_cores(
        windows: Sequence[tuple[int, int]], length: int
    ) -> list[tuple[float, float]]:
        boundaries: list[float] = []
        for previous, current in zip(windows, windows[1:]):
            # The overlap is [current.start, previous.end).  Its exact midpoint
            # can be a half pixel for odd overlap, which is valid for bbox centres.
            boundaries.append((previous[1] + current[0]) / 2)

        cores: list[tuple[float, float]] = []
        for index in range(len(windows)):
            start = 0 if index == 0 else boundaries[index - 1]
            end = length if index == len(windows) - 1 else boundaries[index]
            cores.append((start, end))
        return cores

    def plan(self, page_size: tuple[int, int]) -> tuple[TileDescriptor, ...]:
        """Return a gap-free row-major plan or fail before any external call."""

        if (
            not isinstance(page_size, tuple)
            or len(page_size) != 2
            or any(isinstance(value, bool) or not isinstance(value, int) for value in page_size)
        ):
            raise ValueError("page_size must be a (width, height) integer tuple")
        page_width, page_height = page_size
        if page_width <= 0 or page_height <= 0:
            raise ValueError("page dimensions must be positive")

        x_windows = self._axis_windows(page_width)
        y_windows = self._axis_windows(page_height)
        tile_count = len(x_windows) * len(y_windows)
        if tile_count > self.max_tiles:
            raise ValueError(
                f"tile plan requires {tile_count} tiles, exceeding max_tiles={self.max_tiles}"
            )

        x_cores = self._axis_cores(x_windows, page_width)
        y_cores = self._axis_cores(y_windows, page_height)
        tiles: list[TileDescriptor] = []
        for row, ((top, bottom), (core_top, core_bottom)) in enumerate(
            zip(y_windows, y_cores)
        ):
            for col, ((left, right), (core_left, core_right)) in enumerate(
                zip(x_windows, x_cores)
            ):
                tiles.append(
                    TileDescriptor(
                        tile_id=len(tiles),
                        row=row,
                        col=col,
                        page_size=page_size,
                        window_px=(left, top, right, bottom),
                        core_px=(core_left, core_top, core_right, core_bottom),
                    )
                )
        return tuple(tiles)

    @staticmethod
    def _open_png(page_png: bytes) -> Image.Image:
        try:
            with Image.open(io.BytesIO(page_png)) as source:
                if source.format != "PNG":
                    raise ValueError("page image must be an already-rendered PNG")
                source.load()
                return source.copy()
        except ValueError:
            raise
        except (OSError, EOFError, SyntaxError) as exc:
            raise ValueError("page PNG could not be decoded") from exc

    def crop_png(
        self, page_png: bytes, tiles: Sequence[TileDescriptor]
    ) -> tuple[TileCrop, ...]:
        """Decode once and crop each declared source window exactly once."""

        page = self._open_png(page_png)
        try:
            crops: list[TileCrop] = []
            for tile in tiles:
                if tile.page_size != page.size:
                    raise ValueError("tile page_size does not match the PNG")
                left, top, right, bottom = tile.window_px
                if not (0 <= left < right <= page.width and 0 <= top < bottom <= page.height):
                    raise ValueError("tile window is outside the page")
                crop = page.crop(tile.window_px)
                try:
                    output = io.BytesIO()
                    crop.save(output, format="PNG")
                    crops.append(TileCrop(tile=tile, image_data=output.getvalue()))
                finally:
                    crop.close()
            return tuple(crops)
        finally:
            page.close()

    @staticmethod
    def png_size(page_png: bytes) -> tuple[int, int]:
        """Validate an already-rendered PNG and return its positive dimensions."""

        image = ImageTilingService._open_png(page_png)
        try:
            if image.width <= 0 or image.height <= 0:
                raise ValueError("page dimensions must be positive")
            return image.size
        finally:
            image.close()

    @staticmethod
    def map_bbox_to_page(
        bbox: Sequence[float] | None, tile: TileDescriptor
    ) -> tuple[float, float, float, float]:
        """Map a strict tile-local normalized bbox to page-normalized coordinates."""

        if bbox is None or isinstance(bbox, (str, bytes)) or len(bbox) != 4:
            raise ValueError("bbox must contain four normalized numbers")
        values: list[float] = []
        for value in bbox:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("bbox values must be finite numbers")
            number = float(value)
            if not math.isfinite(number):
                raise ValueError("bbox values must be finite numbers")
            values.append(number)
        x_min, y_min, x_max, y_max = values
        if not (
            0 <= x_min < x_max <= 1
            and 0 <= y_min < y_max <= 1
        ):
            raise ValueError("bbox must be a positive-area box inside [0, 1]")

        page_width, page_height = tile.page_size
        left, top, right, bottom = tile.window_px
        window_width = right - left
        window_height = bottom - top
        if page_width <= 0 or page_height <= 0 or window_width <= 0 or window_height <= 0:
            raise ValueError("bbox cannot be mapped with invalid tile geometry")
        return (
            (left + x_min * window_width) / page_width,
            (top + y_min * window_height) / page_height,
            (left + x_max * window_width) / page_width,
            (top + y_max * window_height) / page_height,
        )

    @staticmethod
    def overview_png(
        page_png: bytes, max_side: int = DEFAULT_OVERVIEW_MAX_SIDE
    ) -> bytes:
        """Create a same-page PNG overview whose long side is at most ``max_side``."""

        if isinstance(max_side, bool) or not isinstance(max_side, int) or max_side <= 0:
            raise ValueError("max_side must be a positive integer")
        image = ImageTilingService._open_png(page_png)
        try:
            if max(image.size) > max_side:
                image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()
        finally:
            image.close()
