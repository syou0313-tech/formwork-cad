"""JWW原本の直接検証・内部描画に対する安全性回帰テスト。"""
from __future__ import annotations

import os
import sys
from unittest.mock import patch

import pytest

from src.core.exceptions import ServiceUnavailableError
from src.services.jww_preprocess_service import (
    DEFAULT_JWW_LONG_SIDE,
    JWW_MAGIC,
    TILED_JWW_ENTITY_THRESHOLD,
    TILED_JWW_LONG_SIDE,
    JwwPreprocessService,
)


class FakeDrawing:
    def __init__(
        self,
        *,
        entities: list[dict] | None = None,
        audit: dict | None = None,
        jww_document: dict | None = None,
    ):
        self._entities = entities or [
            {"type": "LINE", "x1": 0, "y1": 0, "x2": 10, "y2": 5},
        ]
        self._audit = audit or {"has_issues": False, "issue_codes": []}
        self.jww_document = jww_document or {
            "entities": [{"type": "LINE"}],
            "block_defs": [],
        }
        self.to_dxf_calls = 0

    def to_dxf(self, **_kwargs):
        self.to_dxf_calls += 1
        return {"entities": self._entities}

    def audit(self, **_kwargs):
        return self._audit

    def bbox(self, **_kwargs):
        return {
            "min_x": 0, "min_y": 0, "max_x": 10, "max_y": 5,
            "width": 10, "height": 5,
        }


def test_runtime_dependency_exports_real_readfile():
    """正式イメージに実依存と利用する公開APIが入っていることをmockなしで固定する。"""
    from ezjww import readfile

    assert callable(readfile)


def test_missing_runtime_dependency_is_not_reported_as_corrupt_input():
    with patch.dict(sys.modules, {"ezjww": None}):
        with pytest.raises(ServiceUnavailableError) as caught:
            JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert caught.value.status_code == 503
    assert caught.value.code == "SERVICE_UNAVAILABLE"
    assert "入力ファイルの問題ではない" in caught.value.message


def test_lazily_loaded_expansion_dependency_is_server_error():
    drawing = FakeDrawing()
    drawing.to_dxf = lambda **_kwargs: (_ for _ in ()).throw(
        ImportError("late converter dependency missing")
    )
    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        with pytest.raises(ServiceUnavailableError) as caught:
            JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert caught.value.status_code == 503
    assert caught.value.details["stage"] == "entity_expansion"


def test_rejects_non_jww_magic_before_parser_call():
    with patch("src.services.jww_preprocess_service._read_jww") as readfile_mock:
        with pytest.raises(ValueError, match="実体を確認できません"):
            JwwPreprocessService.validate(b"not-a-jww")
    readfile_mock.assert_not_called()


def test_temporary_source_is_deleted_after_validation():
    observed_path: list[str] = []

    def load(path: str):
        observed_path.append(path)
        assert os.path.exists(path)
        return FakeDrawing()

    with patch("src.services.jww_preprocess_service._read_jww", side_effect=load):
        JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert len(observed_path) == 1
    assert not os.path.exists(observed_path[0])


def test_partial_temporary_source_is_deleted_when_write_fails(tmp_path):
    partial_path = tmp_path / "partial-source.jww"

    class FailingTemporary:
        name = str(partial_path)

        def __enter__(self):
            self.stream = partial_path.open("wb")
            return self

        def write(self, data: bytes):
            self.stream.write(data[:4])
            self.stream.flush()
            raise OSError("simulated disk failure")

        def __exit__(self, *_args):
            self.stream.close()

    with patch(
        "src.services.jww_preprocess_service.tempfile.NamedTemporaryFile",
        return_value=FailingTemporary(),
    ):
        with pytest.raises(OSError, match="simulated disk failure"):
            JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert not partial_path.exists()


def test_audit_issue_is_not_silently_rendered():
    drawing = FakeDrawing(audit={
        "has_issues": True,
        "issue_codes": ["UNRESOLVED_BLOCK_REFERENCES"],
        "warnings": ["unresolved block references detected"],
    })
    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        with pytest.raises(ValueError, match="欠落なく解釈できません"):
            JwwPreprocessService.render_png(JWW_MAGIC + b"fixture", long_side=512)


def test_unknown_converted_entity_is_not_silently_omitted():
    drawing = FakeDrawing(entities=[{"type": "UNSUPPORTED_SHAPE"}])
    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        with pytest.raises(ValueError, match="現在描画できない要素"):
            JwwPreprocessService.render_png(JWW_MAGIC + b"fixture", long_side=512)


def _pixel(png: bytes, x: int, y: int) -> tuple[int, int, int]:
    from io import BytesIO
    from PIL import Image
    with Image.open(BytesIO(png)) as image:
        return image.convert("RGB").getpixel((x, y))


def test_solid_fill_is_rendered_instead_of_stopping_the_import():
    """構造図の断面の塗り（JWW のソリッド）があっても取込を止めず、塗って描く（2026-12-08 檀さんの取込で停止）。"""
    drawing = FakeDrawing(entities=[
        # 蝶ネクタイの順（DXF の SOLID の 3・4 点目が入れ替わった並び）でも四角に塗る
        {"type": "SOLID", "x1": 0, "y1": 0, "x2": 10, "y2": 0, "x3": 0, "y3": 5, "x4": 10, "y4": 5},
        {"type": "LINE", "x1": 0, "y1": 2.5, "x2": 10, "y2": 2.5},
    ])
    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        png, meta = JwwPreprocessService.render_png(JWW_MAGIC + b"fixture", long_side=512)
    assert meta["entity_types"] == {"LINE": 1, "SOLID": 1}
    # 四隅寄り（線から離れた所）が塗られている＝蝶ネクタイの三角 2 つではなく四角
    # 画像は 512×256・余白 16・縮尺 min(480/10, 224/5)=44.8 → 図形は x 16〜464・y 16〜240
    for x, y in ((19, 19), (461, 19), (19, 237), (461, 237)):
        assert _pixel(png, x, y) == (170, 170, 170)
    # 線は塗りの上に描く（y=2.5 → 16 + 2.5×44.8 = 128）
    assert _pixel(png, 240, 128) == (24, 24, 24)


def test_filled_polygon_is_rendered():
    drawing = FakeDrawing(entities=[{"type": "FILLED_POLYGON", "points": [
        {"x": 0, "y": 0}, {"x": 10, "y": 0}, {"x": 10, "y": 5}, {"x": 0, "y": 5}]}])
    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        png, _meta = JwwPreprocessService.render_png(JWW_MAGIC + b"fixture", long_side=512)
    assert _pixel(png, 240, 60) == (170, 170, 170)


def test_filled_polygon_without_enough_points_is_not_silently_dropped():
    drawing = FakeDrawing(entities=[{"type": "FILLED_POLYGON", "points": [{"x": 0, "y": 0}, {"x": 1, "y": 1}]}])
    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        with pytest.raises(ValueError, match="塗りつぶしの頂点"):
            JwwPreprocessService.render_png(JWW_MAGIC + b"fixture", long_side=512)


def test_jww_specific_file_size_limit(monkeypatch):
    monkeypatch.setattr("src.services.jww_preprocess_service.MAX_JWW_BYTES", 8)
    with pytest.raises(ValueError, match="大きすぎます"):
        JwwPreprocessService.validate(JWW_MAGIC + b"over-limit")


def _block_ref(number: int) -> dict:
    return {"type": "BLOCK", "def_number": number}


def _block_def(number: int, entities: list[dict]) -> dict:
    return {"number": number, "entities": entities}


def test_nested_block_budget_is_checked_before_expansion(monkeypatch):
    monkeypatch.setattr(
        "src.services.jww_preprocess_service.MAX_JWW_RENDER_ENTITIES", 100
    )
    drawing = FakeDrawing(jww_document={
        "entities": [_block_ref(1) for _ in range(11)],
        "block_defs": [
            _block_def(1, [_block_ref(2) for _ in range(11)]),
            _block_def(2, [{"type": "LINE"}]),
        ],
    })

    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        with pytest.raises(ValueError, match="展開前見積要素数が多すぎます"):
            JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert drawing.to_dxf_calls == 0


def test_nested_block_cycle_is_rejected_before_expansion():
    drawing = FakeDrawing(jww_document={
        "entities": [_block_ref(1)],
        "block_defs": [
            _block_def(1, [_block_ref(2)]),
            _block_def(2, [_block_ref(1)]),
        ],
    })

    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        with pytest.raises(ValueError, match="循環参照"):
            JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert drawing.to_dxf_calls == 0


def test_nested_block_depth_is_rejected_before_expansion(monkeypatch):
    monkeypatch.setattr("src.services.jww_preprocess_service.MAX_BLOCK_NESTING", 2)
    drawing = FakeDrawing(jww_document={
        "entities": [_block_ref(1)],
        "block_defs": [
            _block_def(1, [_block_ref(2)]),
            _block_def(2, [_block_ref(3)]),
            _block_def(3, [{"type": "LINE"}]),
        ],
    })

    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        with pytest.raises(ValueError, match="階層が深すぎます"):
            JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert drawing.to_dxf_calls == 0


def test_normal_nested_blocks_report_conservative_preflight_budget():
    drawing = FakeDrawing(
        entities=[
            {"type": "LINE", "x1": 0, "y1": 0, "x2": 10, "y2": 5}
            for _ in range(7)
        ],
        jww_document={
            "entities": [{"type": "LINE"}, _block_ref(1), _block_ref(1)],
            "block_defs": [
                _block_def(1, [{"type": "LINE"}, _block_ref(2)]),
                _block_def(2, [{"type": "LINE"}, {"type": "LINE"}]),
            ],
        },
    )

    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        meta = JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert meta["expansion_entity_upper_bound"] == 7
    assert meta["block_nesting_depth"] == 2
    assert meta["reachable_block_definition_count"] == 2
    assert drawing.to_dxf_calls == 1


def test_tiled_jww_rollout_constants_are_explicit_code_configuration():
    assert TILED_JWW_ENTITY_THRESHOLD == 200_000
    assert TILED_JWW_LONG_SIDE == 8192


@pytest.mark.parametrize(
    ("entity_count", "upper_bound", "expected"),
    [
        (TILED_JWW_ENTITY_THRESHOLD - 1, TILED_JWW_ENTITY_THRESHOLD + 50_000,
         DEFAULT_JWW_LONG_SIDE),
        (TILED_JWW_ENTITY_THRESHOLD, TILED_JWW_ENTITY_THRESHOLD,
         TILED_JWW_LONG_SIDE),
    ],
)
def test_adaptive_render_size_uses_exact_expanded_count_not_preflight_upper_bound(
    entity_count, upper_bound, expected,
):
    meta = {
        "entity_count": entity_count,
        "expansion_entity_upper_bound": upper_bound,
    }

    selected, tiled = JwwPreprocessService._select_render_long_side(
        meta,
        requested_long_side=DEFAULT_JWW_LONG_SIDE,
        enable_large_jww_tiling=True,
    )

    assert selected == expected
    assert tiled is (entity_count >= TILED_JWW_ENTITY_THRESHOLD)


def test_adaptive_render_expands_and_renders_only_once(monkeypatch):
    monkeypatch.setattr(
        "src.services.jww_preprocess_service.TILED_JWW_ENTITY_THRESHOLD", 1,
    )
    monkeypatch.setattr(
        "src.services.jww_preprocess_service.TILED_JWW_LONG_SIDE", 1024,
    )
    drawing = FakeDrawing()

    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        _png, meta = JwwPreprocessService.render_png(
            JWW_MAGIC + b"fixture",
            long_side=512,
            enable_large_jww_tiling=True,
        )

    assert drawing.to_dxf_calls == 1
    assert meta["render_long_side"] == 1024
    assert meta["image_width"] == 1024
    assert meta["use_tiled_extraction"] is True
