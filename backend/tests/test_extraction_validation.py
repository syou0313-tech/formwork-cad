"""受け入れ検証ゲートの回帰テスト（2026-07-30 import-trust WS-B）

固定する仕様:
- AIの空応答・矛盾応答を「成功」として受け入れない（沈黙の根絶）
- ハード却下は明確な破綻のみ。判断が割れるものは要確認/警告で受理（業務を止めない）
- 2026-07-30 実測の実応答（8頁目クラッシュ・X5〜X7範囲外）を却下ケースとして固定
"""
from src.services.ai_vision_service import AIVisionService
from src.services.extraction_validation_service import ExtractionValidationService


def _validate(result, x=None, y=None):
    return ExtractionValidationService.validate(result, x or [0.0], y or [0.0])


def _grid(x_spacings, y_spacings):
    """テスト用: 間隔リスト→累積座標"""
    xs = [0.0]
    for s in x_spacings:
        xs.append(xs[-1] + s)
    ys = [0.0]
    for s in y_spacings:
        ys.append(ys[-1] + s)
    return xs, ys


def _member(type_="COL", name="C1", rx=0.0, ry=0.0, **kw):
    return {"type": type_, "name": name, "relative_x": rx, "relative_y": ry, **kw}


class TestRejects:
    def test_empty_members_rejected(self):
        r = _validate({"members": [], "building_dimensions": {"width": 10, "depth": 8}})
        assert r.verdict == "REJECT"
        assert any(f.code == "E_NO_MEMBERS" for f in r.findings)

    def test_zero_dims_rejected(self):
        # 2026-07-30 実測: 8頁目の実応答（width=0.0, depth=0.0, grids=None）
        r = _validate({
            "members": [_member()],
            "building_dimensions": {"width": 0.0, "depth": 0.0,
                                    "grid_spacings_x": None, "grid_spacings_y": None},
        })
        assert r.verdict == "REJECT"
        assert any(f.code == "E_DIM_ZERO" for f in r.findings)

    def test_no_grids_with_beam_refs_rejected(self):
        r = _validate({
            "members": [_member(), _member("GIR", "G1", from_grid="X1", to_grid="X2", direction="X")],
            "building_dimensions": {"width": 10, "depth": 8},
        })
        assert r.verdict == "REJECT"
        assert any(f.code == "E_GRID_NONE" for f in r.findings)

    def test_out_of_range_labels_rejected(self):
        # 2026-07-30 実測: 通り芯3本しか読めていないのに梁が X5〜X7 を参照（全梁が未解決）
        x, y = _grid([3.65, 3.925], [2.525, 2.35, 2.35, 2.525])
        members = [_member()] + [
            _member("GIR", "G1A", from_grid="X5", to_grid="X7", direction="X"),
            _member("BEM", "B2A", from_grid="X5", to_grid="X7", direction="X"),
            _member("BEM", "B1A", from_grid="X5", to_grid="X6", direction="X"),
        ]
        r = _validate({"members": members,
                       "building_dimensions": {"width": 7.575, "depth": 9.75}}, x, y)
        assert r.verdict == "REJECT"
        f = next(f for f in r.findings if f.code == "E_GRID_RANGE")
        assert "X5" in f.message  # 何が見つからないかを人間に言う

    def test_page_not_plan_rejected_when_self_reported(self):
        # WS-D でプロンプトに page_type 自己申告を追加した後の応答形
        r = _validate({
            "page_type": "SCHEDULE",
            "members": [_member()],
            "building_dimensions": {"width": 10, "depth": 8},
        })
        assert r.verdict == "REJECT"
        assert any(f.code == "E_PAGE_NOT_PLAN" for f in r.findings)


class TestReviewAndWarnings:
    def test_no_columns_is_review_not_reject(self):
        x, y = _grid([7.0], [6.0])
        r = _validate({
            "members": [_member("WAL", "W1"), _member("SLB", "S1", ry=3.0)],
            "building_dimensions": {"width": 7.0, "depth": 6.0},
        }, x, y)
        assert r.verdict == "NEEDS_REVIEW"
        assert any(f.code == "W_NO_COLUMNS" for f in r.findings)

    def test_partial_unresolved_below_threshold_is_review(self):
        # 未解決 1/4 = 25% ≤ 30% → 要確認（却下しない）
        x, y = _grid([7.0, 6.5, 7.0, 6.0], [6.0])
        beams = [
            _member("GIR", f"G{i}", from_grid="X1", to_grid="X2", direction="X")
            for i in range(3)
        ] + [_member("GIR", "G9", from_grid="X9", to_grid="X1", direction="X")]
        r = _validate({"members": [_member()] + beams,
                       "building_dimensions": {"width": 26.5, "depth": 6.0}}, x, y)
        assert r.verdict == "NEEDS_REVIEW"
        assert any(f.code == "W_GRID_REF_PARTIAL" for f in r.findings)
        assert not any(f.code == "E_GRID_RANGE" for f in r.findings)

    def test_no_grids_without_beam_refs_is_warning(self):
        r = _validate({
            "members": [_member(), _member("WAL", "W1", ry=1.0)],
            "building_dimensions": {"width": 7.0, "depth": 6.0},
        })
        assert r.verdict in ("ACCEPT_WITH_WARNINGS", "NEEDS_REVIEW")
        assert any(f.code == "W_GRID_NONE" for f in r.findings)

    def test_duplicates_removed_and_flagged(self):
        # 2026-07-30 実測: 同一位置に同名スラブ2枚（FS40A/S20A は別名なので残る想定の逆）
        x, y = _grid([7.0], [6.0])
        members = [
            _member(), _member("SLB", "S1", rx=-3.5, ry=3.0),
            _member("SLB", "S1", rx=-3.5, ry=3.0),  # 完全重複
        ]
        r = _validate({"members": members,
                       "building_dimensions": {"width": 7.0, "depth": 6.0}}, x, y)
        assert len(r.members_data) == 2
        assert any(f.code == "W_DUP_MEMBER" for f in r.findings)

    def test_model_fallback_surfaces_as_warning(self):
        x, y = _grid([7.0], [6.0])
        r = _validate({
            "members": [_member()],
            "building_dimensions": {"width": 7.0, "depth": 6.0},
            "model_fallback": True, "model_used": "gemini-flash-latest",
        }, x, y)
        assert any(f.code == "W_MODEL_FALLBACK" for f in r.findings)


class TestAccept:
    def test_mock_extraction_passes_clean(self):
        """モック応答（既存テスト群の入力）はゲートを素通りする＝後方互換の要"""
        mock = AIVisionService(api_key=None).mock_extraction()
        xs = [0.0]
        for s in mock["building_dimensions"]["grid_spacings_x"]:
            xs.append(xs[-1] + s)
        ys = [0.0]
        for s in mock["building_dimensions"]["grid_spacings_y"]:
            ys.append(ys[-1] + s)
        r = ExtractionValidationService.validate(mock, xs, ys)
        assert r.verdict == "ACCEPT", [f.code for f in r.findings]
        assert len(r.members_data) == len(mock["members"])

    def test_threshold_boundary_30_percent_not_rejected(self):
        # ちょうど30%は「超」ではない → 却下しない（境界の仕様固定）
        x, y = _grid([7.0] * 9, [6.0])
        beams = [
            _member("GIR", f"G{i}", from_grid="X1", to_grid="X2", direction="X")
            for i in range(7)
        ] + [
            _member("GIR", f"GX{i}", from_grid="X99", to_grid="X1", direction="X")
            for i in range(3)
        ]  # 未解決 3/10 = 30%
        r = _validate({"members": [_member()] + beams,
                       "building_dimensions": {"width": 63.0, "depth": 6.0}}, x, y)
        assert r.verdict == "NEEDS_REVIEW"
        assert not any(f.code == "E_GRID_RANGE" for f in r.findings)
