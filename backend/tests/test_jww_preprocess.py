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


# ---------------------------------------------------------------------------
# 円弧の展開数の見積もり（2026-12-11）
# 円弧1つを角度に関係なく最大（真円弧96・楕円弧256）と数えていたため、ブロックの無い
# 実図面（円弧 約1.9万個）が見積もり180万件超で止まった。実際の展開は51.7万件だった。
# 期待値は ezjww 0.2.12（crates/ezjww-core/src/dxf.rs）の分割の式を、製品のコードを
# 使わずに写したもの: 真円弧は jww_arc_to_ccw_span → 度へ正規化 → end<start なら +360
# → ceil(sweep/360*96) を 8〜192 に収める。楕円弧は end<=start なら +2π → ceil(span/2π*128)
# を 12〜256 に収める。
# ---------------------------------------------------------------------------
import math as _math


def _ezjww_true_arc_segments(start: float, arc_angle: float) -> int:
    s, e = (start + arc_angle, start) if arc_angle < 0 else (start, start + arc_angle)
    s_deg = _math.degrees(s) % 360.0
    e_deg = _math.degrees(e) % 360.0
    if e_deg < s_deg:
        e_deg += 360.0
    return min(max(_math.ceil((e_deg - s_deg) / 360.0 * 96.0), 8), 192)


def _ezjww_ellipse_arc_segments(start: float, arc_angle: float, full: bool) -> int:
    if full:
        s, e = 0.0, 2 * _math.pi
    else:
        s, e = (start + arc_angle, start) if arc_angle < 0 else (start, start + arc_angle)
    if e <= s:
        e += 2 * _math.pi
    return min(max(_math.ceil((e - s) / (2 * _math.pi) * 128.0), 12), 256)


def _arc(start: float, arc_angle: float, *, flatness: float = 1.0, full: bool = False) -> dict:
    return {
        "type": "ARC", "start_angle": start, "arc_angle": arc_angle,
        "flatness": flatness, "is_full_circle": full, "radius": 1.0,
        "center_x": 0.0, "center_y": 0.0, "tilt_angle": 0.0,
    }


_ARC_ANGLES = [
    1e-9, 0.001, _math.pi / 64, _math.pi / 8, _math.pi / 4, _math.pi / 2, 2.0,
    _math.pi, 4.5, 3 * _math.pi / 2, 2 * _math.pi - 1e-9,
]
_ARC_STARTS = [0.0, 0.3, _math.pi / 2, 3.0, 5.9, -1.2, 2 * _math.pi - 1e-12]


@pytest.mark.parametrize("start", _ARC_STARTS)
@pytest.mark.parametrize("angle", _ARC_ANGLES + [-a for a in _ARC_ANGLES])
def test_true_arc_bound_is_never_below_ezjww_segments(start, angle):
    from src.services.jww_preprocess_service import _primitive_expansion_upper_bound

    bound = _primitive_expansion_upper_bound(_arc(start, angle))
    assert bound >= _ezjww_true_arc_segments(start, angle)
    assert bound <= 192


@pytest.mark.parametrize("start", _ARC_STARTS)
@pytest.mark.parametrize("angle", _ARC_ANGLES + [-a for a in _ARC_ANGLES])
def test_ellipse_arc_bound_is_never_below_ezjww_segments(start, angle):
    from src.services.jww_preprocess_service import _primitive_expansion_upper_bound

    bound = _primitive_expansion_upper_bound(_arc(start, angle, flatness=0.5))
    assert bound >= _ezjww_ellipse_arc_segments(start, angle, False)
    full = _primitive_expansion_upper_bound(_arc(start, angle, flatness=0.5, full=True))
    assert full >= _ezjww_ellipse_arc_segments(start, angle, True)


def test_short_arcs_are_estimated_by_their_angle_not_the_full_circle():
    from src.services.jww_preprocess_service import _primitive_expansion_upper_bound

    # 90° の真円弧は ezjww で 24 本。最大の 96 本ではなく、角度に見合う数で見積もる
    assert _primitive_expansion_upper_bound(_arc(0.3, _math.pi / 2)) <= 25
    # 小さな円弧は最低の 8 本
    assert _primitive_expansion_upper_bound(_arc(0.3, _math.pi / 64)) <= 9
    # 楕円の半周は 64 本
    assert _primitive_expansion_upper_bound(_arc(0.3, _math.pi, flatness=0.5)) <= 65


def test_drawing_with_many_short_arcs_is_not_rejected_by_the_preflight(monkeypatch):
    monkeypatch.setattr(
        "src.services.jww_preprocess_service.MAX_JWW_RENDER_ENTITIES", 120
    )
    # 90° の円弧 4 つ。最大で数えると 384 件で止まるが、実際は 96 本
    drawing = FakeDrawing(jww_document={
        "entities": [_arc(0.0, _math.pi / 2) for _ in range(4)],
        "block_defs": [],
    })

    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        meta = JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert meta["expansion_entity_upper_bound"] <= 100
    assert drawing.to_dxf_calls == 1


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), "x", None])
def test_arc_with_unreadable_angle_falls_back_to_the_maximum(bad):
    from src.services.jww_preprocess_service import _primitive_expansion_upper_bound

    arc = _arc(0.0, 1.0)
    arc["arc_angle"] = bad
    assert _primitive_expansion_upper_bound(arc) == 96
    arc["flatness"] = 0.5
    assert _primitive_expansion_upper_bound(arc) == 256


# ---------------------------------------------------------------------------
# 画層の名前だけの文字化け（2026-12-11）
# 実図面3件が、画層の名前1か所の1文字を CP932 で読めないだけで取込ごと止まった。
# 図形は欠けていないので、画層・画層グループの名前だけの時は止めずに、化けた箇所を
# 記録に残して通す。図形の文字やブロックの名前の文字化けは、今までどおり止める。
# ---------------------------------------------------------------------------
def _decode_audit(fields: list[str], codes: list[str] | None = None) -> dict:
    return {
        "has_issues": True,
        "issue_codes": codes or ["CP932_DECODE_REPLACED"],
        "decode_affected_fields": fields,
        "decode_replacement_characters": len(fields),
        "warnings": [f"CP932 decoding replaced 1 undecodable character sequence(s) in {f}." for f in fields],
    }


@pytest.mark.parametrize("fields", [
    ["header.layer_groups[11].layers[12].name"],
    ["header.layer_groups[3].name", "header.layer_groups[0].layers[15].name"],
])
def test_garbled_layer_names_are_recorded_but_do_not_stop_the_import(fields):
    drawing = FakeDrawing(audit=_decode_audit(fields))

    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        meta = JwwPreprocessService.validate(JWW_MAGIC + b"fixture")

    assert meta["audit_issue_codes"] == ["CP932_DECODE_REPLACED"]
    assert meta["tolerated_decode_fields"] == fields


@pytest.mark.parametrize(("fields", "codes"), [
    (["entities[10].text"], None),
    (["block_definition.name"], None),
    (["header.layer_groups[11].layers[12].name", "entities[3].text"], None),
    (["header.layer_groups[11].layers[12].name.extra"], None),
    ([], None),
    (["header.layer_groups[11].layers[12].name"], ["CP932_DECODE_REPLACED", "UNRESOLVED_BLOCK_REFERENCES"]),
])
def test_other_decode_issues_still_stop_the_import(fields, codes):
    drawing = FakeDrawing(audit=_decode_audit(fields, codes))

    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        with pytest.raises(ValueError, match="欠落なく解釈できませんでした"):
            JwwPreprocessService.validate(JWW_MAGIC + b"fixture")


# ---------------------------------------------------------------------------
# ブロック定義の時刻の形（2026-12-11）
# 他のCADから変換した JWW では、ブロック定義（CDataList）の時刻が「目印 0x8000000A
# ＋ 8バイトの時刻」で書かれている。ezjww 0.2.12 は4バイトの時刻と読み、その後ろの
# 名前の長さから読み違えて、ブロック参照を解決できずに止まった（実図面35件）。
# ezjww が未解決の参照を報告した時だけ、4バイトの時刻へ直して読み直し、全部の参照が
# 解決し、直した数と定義の数が一致し、新しい種類の警告が無い時だけ使う。
# ---------------------------------------------------------------------------
import struct as _struct

from src.services.jww_preprocess_service import _normalize_block_definition_times


def _block_def_bytes(number: int, name: bytes, *, when: int = 1600000000,
                     referenced: int = 0, high: int = 0) -> bytes:
    return (
        _struct.pack("<II", number, referenced)
        + b"\x0a\x00\x00\x80" + _struct.pack("<II", when, high)
        + bytes([len(name)]) + name + b"\x01\x00\x00\x00"
    )


def _legacy_block_def_bytes(number: int, name: bytes, *, when: int = 1600000000) -> bytes:
    return (
        _struct.pack("<II", number, 0) + _struct.pack("<I", when)
        + bytes([len(name)]) + name + b"\x01\x00\x00\x00"
    )


def test_marked_block_times_are_rewritten_to_four_bytes():
    head = JWW_MAGIC + b"header-bytes"
    data = head + _block_def_bytes(1, b"BLK-A") + _block_def_bytes(2, b"BLK-B", when=1500000000)

    fixed, count = _normalize_block_definition_times(data)

    assert count == 2
    assert fixed == head + _legacy_block_def_bytes(1, b"BLK-A") + _legacy_block_def_bytes(
        2, b"BLK-B", when=1500000000,
    )


@pytest.mark.parametrize("block", [
    _block_def_bytes(1, b"A", high=1),               # 時刻の上位4バイトが0でない
    _block_def_bytes(1, b"A", when=100),             # 1980年より前
    _block_def_bytes(1, b"A", when=4_200_000_000),   # 2100年より後
    _block_def_bytes(1, b"A", referenced=5),         # 参照ありの欄が0・1でない
    _block_def_bytes(1, b"A\x00B"),                   # 名前にNULを含む
])
def test_marker_like_bytes_that_are_not_block_times_are_left_alone(block):
    data = JWW_MAGIC + block

    fixed, count = _normalize_block_definition_times(data)

    assert count == 0
    assert fixed == data


def test_marker_without_room_for_a_name_is_left_alone():
    data = JWW_MAGIC + _struct.pack("<II", 1, 0) + b"\x0a\x00\x00\x80" + _struct.pack("<I", 1600000000)

    assert _normalize_block_definition_times(data) == (data, 0)


def _doc(*, unresolved: bool, defs: int, diagnostics: list[str] | None = None) -> dict:
    return {
        "entities": [_block_ref(n) for n in range(1, defs + 1)] if not unresolved else [_block_ref(9)],
        "block_defs": [_block_def(n, [{"type": "LINE"}]) for n in range(1, defs + 1)],
        "validation": {"has_unresolved": unresolved},
        "diagnostics": [{"code": c} for c in diagnostics or []],
    }


def _reader(*drawings):
    """呼ばれるたびに次の図面を返し、渡されたファイルの中身を残す。"""
    seen: list[bytes] = []
    queue = list(drawings)

    def read(path):
        with open(path, "rb") as fh:
            seen.append(fh.read())
        return queue.pop(0)

    return read, seen


def test_unresolved_blocks_are_read_again_after_fixing_the_times():
    raw = JWW_MAGIC + _block_def_bytes(1, b"A") + _block_def_bytes(2, b"B")
    broken = FakeDrawing(jww_document=_doc(unresolved=True, defs=0, diagnostics=["CP932_DECODE_REPLACED"]))
    fixed = FakeDrawing(entities=[{"type": "LINE", "x1": 0, "y1": 0, "x2": 1, "y2": 1}] * 2,
                        jww_document=_doc(unresolved=False, defs=2))
    read, seen = _reader(broken, fixed)

    with patch("src.services.jww_preprocess_service._read_jww", side_effect=read):
        meta = JwwPreprocessService.validate(raw)

    assert seen[0] == raw
    assert seen[1] == JWW_MAGIC + _legacy_block_def_bytes(1, b"A") + _legacy_block_def_bytes(2, b"B")
    assert meta["block_time_corrections"] == 2
    assert fixed.to_dxf_calls == 1 and broken.to_dxf_calls == 0


@pytest.mark.parametrize("after", [
    _doc(unresolved=True, defs=2),                                    # まだ解決しない
    _doc(unresolved=False, defs=3),                                   # 直した数と定義の数が違う
    _doc(unresolved=False, defs=2, diagnostics=["ENTITY_LIST_TRUNCATED"]),  # 新しい種類の警告
])
def test_correction_is_dropped_unless_every_guard_holds(after):
    raw = JWW_MAGIC + _block_def_bytes(1, b"A") + _block_def_bytes(2, b"B")
    broken = FakeDrawing(jww_document=_doc(unresolved=True, defs=0))
    candidate = FakeDrawing(jww_document=after)
    original_again = FakeDrawing(jww_document=_doc(unresolved=True, defs=0))
    read, seen = _reader(broken, candidate, original_again)

    with patch("src.services.jww_preprocess_service._read_jww", side_effect=read):
        with pytest.raises(ValueError, match="ブロック参照を解決できません"):
            JwwPreprocessService.validate(raw)

    # 直した版を捨て、元の中身で読み直してから今までどおり止める
    assert seen[2] == raw
    assert candidate.to_dxf_calls == 0


def test_drawings_without_unresolved_blocks_are_read_once():
    raw = JWW_MAGIC + _block_def_bytes(1, b"A")
    drawing = FakeDrawing()
    read, seen = _reader(drawing)

    with patch("src.services.jww_preprocess_service._read_jww", side_effect=read):
        meta = JwwPreprocessService.validate(raw)

    assert seen == [raw]
    assert meta["block_time_corrections"] == 0


# ---------------------------------------------------------------------------
# 描画の上限（2026-12-11 檀さんの指示で 100万→300万件）
# 実図面4件が展開後141万〜184万件で止まった。184万件は約3GB・15秒で描けた
# （62GB のパソコン）。最大の実図面の約1.6倍を上限にする。上限はタイルの数量の照合の
# 値の範囲にも流用されていたが、そちらは図形の数と意味が違うので100万のまま残す。
# ---------------------------------------------------------------------------
def test_render_limit_covers_the_largest_real_drawing_with_margin():
    from src.services import jww_preprocess_service as service

    assert service.MAX_JWW_RENDER_ENTITIES == 3_000_000
    assert service.MAX_JWW_RENDER_ENTITIES >= 1_840_301 * 1.5


def test_tile_quantity_bounds_do_not_follow_the_render_limit():
    from src.services import import_pipeline_service as pipeline

    assert pipeline._MAX_TILE_CONFLICT_QUANTITY_ABS == 1_000_000
    assert pipeline._MAX_TILED_OBSERVATION_COUNT == 1_000_000 * pipeline.DEFAULT_MAX_TILES


# ---------------------------------------------------------------------------
# 楕円（2026-12-11）
# ブロックの中の円を縦横で違う倍率で置くと、ezjww は ELLIPSE を出す。描けない種類として
# 取込ごと止まっていた（ブロックの時刻を直して読めるようになった実図面2件）。
# ezjww の楕円弧の分割（ceil(角度/2π×128)・12〜256）と同じ数の折れ線で描く。
# ---------------------------------------------------------------------------
from src.services.jww_preprocess_service import _ellipse_points


def _ellipse(**over) -> dict:
    base = {
        "type": "ELLIPSE", "center_x": 5.0, "center_y": 2.5,
        "major_axis_x": 4.0, "major_axis_y": 0.0, "minor_ratio": 0.5,
        "start_param": 0.0, "end_param": 2 * _math.pi,
    }
    base.update(over)
    return base


def test_full_ellipse_points_follow_the_axes():
    points = _ellipse_points(_ellipse())

    assert len(points) == 129
    assert points[0] == pytest.approx((9.0, 2.5))
    assert points[32] == pytest.approx((5.0, 4.5))   # 1/4 周で短軸の端
    assert points[-1] == pytest.approx(points[0])


def test_half_ellipse_uses_the_same_segment_count_as_ezjww():
    points = _ellipse_points(_ellipse(start_param=0.0, end_param=_math.pi))

    assert len(points) == 64 + 1
    assert points[-1] == pytest.approx((1.0, 2.5))


@pytest.mark.parametrize("bad", [
    {"minor_ratio": float("nan")}, {"major_axis_x": float("inf")},
    {"start_param": None}, {"center_x": "x"},
])
def test_unreadable_ellipse_stops_instead_of_drawing_something_else(bad):
    with pytest.raises(ValueError):
        _ellipse_points(_ellipse(**bad))


def test_drawing_with_an_ellipse_is_rendered():
    drawing = FakeDrawing(entities=[
        {"type": "LINE", "x1": 0, "y1": 0, "x2": 10, "y2": 5},
        _ellipse(),
    ])

    with patch("src.services.jww_preprocess_service._read_jww", return_value=drawing):
        png, meta = JwwPreprocessService.render_png(JWW_MAGIC + b"fixture", long_side=512)

    assert meta["entity_types"]["ELLIPSE"] == 1
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


# ---------------------------------------------------------------------------
# 点検の指摘（2026-12-11 夕）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("angle", [2 * _math.pi, 3 * _math.pi, 4 * _math.pi, 5 * _math.pi])
def test_ellipse_arc_over_a_full_turn_is_not_underestimated(angle):
    from src.services.jww_preprocess_service import _arc_expansion_upper_bound
    expected = min(max(_math.ceil(angle / (2 * _math.pi) * 128), 12), 256)

    bound = _arc_expansion_upper_bound(
        {"type": "ARC", "flatness": 0.5, "arc_angle": angle, "start_angle": 0.0})

    assert bound >= expected


@pytest.mark.parametrize("start", [1e16, -1e16, float("inf"), float("nan"), None, "x"])
@pytest.mark.parametrize("flatness, hard_max", [(1.0, 96), (0.5, 256)])
def test_arc_with_an_unusable_start_angle_uses_the_largest_bound(start, flatness, hard_max):
    from src.services.jww_preprocess_service import _arc_expansion_upper_bound

    bound = _arc_expansion_upper_bound(
        {"type": "ARC", "flatness": flatness, "arc_angle": 0.1, "start_angle": start})

    assert bound == hard_max


def test_failing_reread_of_the_corrected_bytes_restores_the_original():
    data = JWW_MAGIC + _struct.pack("<I", 0) + _block_def_bytes(1, b"BLK-A")
    seen: list[bytes] = []

    def reader(path):
        with open(path, "rb") as handle:
            seen.append(handle.read())
        if len(seen) == 2:
            raise ValueError("broken")
        return FakeDrawing(jww_document=_doc(unresolved=True, defs=0))

    with patch("src.services.jww_preprocess_service._read_jww", side_effect=reader):
        with pytest.raises(ValueError, match="ブロック参照を解決できません"):
            JwwPreprocessService.render_png(data, long_side=512)

    assert len(seen) == 3 and seen[2] == data and seen[1] != data
