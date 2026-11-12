"""耐圧盤・土間の底面型枠ポリシーの回帰テスト（2026-08-06 S3）

固定する仕様:
- 実案件（エースベーカリー春日井）で耐圧盤の底面約165㎡が採用値に混入した教訓。
  実務は捨てコン直打ちで底面型枠を組まないのが通例だが、どの板を「不要」と
  するかは檀社長未決のため、基準はソフトに固定しない
- **未設定（NULL）は現状維持＝計上する**（人が選ぶまで数字を勝手に動かさない）
- 人が部材ごとに 'exclude' を選んだ底面だけ外す＝**数量は減る方向にしか動かない**
- A式（_calc_slab: net=0・理由文）と B式（面SQL is_excluded_bottom → 集計 continue）を
  同時に入れる＝A/B対称（calculation_constants の教訓）
- コンクリート体積は型枠と無関係に打つので不変
- 全面が除外で消えた部材も B=0 を明示的に書く（旧値の無言残置と
  FLAG_UNQUANTIFIABLE「計算不可」誤爆の両方を防ぐ）
"""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2


def _slab(policy=None, w=15.0, d=11.0, h=0.5):
    """A式に渡す最小の部材スタブ（DB不要・_calc_slab は m.id/m.name と属性しか見ない）"""
    return SimpleNamespace(
        id=uuid4(), name="FS1", bottom_face_policy=policy,
    ), w, h, d


class TestBottomFacePolicyModel:
    def test_column_is_nullable_string(self):
        """members.bottom_face_policy は VARCHAR(10) NULL（additive・既存行は従来動作）"""
        from src.db.models import Member
        col = Member.__table__.columns["bottom_face_policy"]
        assert col.nullable is True
        assert col.type.length == 10


class TestCalcSlabAFormula:
    def test_default_null_keeps_current_numbers(self):
        """未設定（NULL）は現状維持＝底面を計上する"""
        m, w, h, d = _slab(policy=None)
        r = EstimationService._calc_slab(m, w, h, d, openings=[])
        assert r.net_area == pytest.approx(w * d)
        assert r.has_error is False

    def test_exclude_zeroes_formwork_but_keeps_volume(self):
        """'exclude' で net=0。コンクリート体積は不変（型枠と無関係に打つ）"""
        m, w, h, d = _slab(policy="exclude")
        r = EstimationService._calc_slab(m, w, h, d, openings=[])
        assert r.net_area == 0
        assert r.gross_area == 0
        assert r.deduction == 0
        assert r.has_error is False
        assert r.concrete_volume == pytest.approx(w * d * h)

    def test_exclude_reason_names_the_policy_and_area(self):
        """理由文に「耐圧盤指定」と除外した面積が残る（人が検算できる）"""
        m, w, h, d = _slab(policy="exclude", w=15.0, d=11.0)
        r = EstimationService._calc_slab(m, w, h, d, openings=[])
        joined = "".join(r.reasons)
        assert "耐圧盤指定" in joined
        assert "底面型枠不要" in joined
        assert "165" in joined  # 15.0 × 11.0 = 165.00 m²

    def test_base_slab_zeroes_formwork_and_names_the_base_slab(self):
        """'base'（底盤・2026-11-12）も底面を計上しない。理由文は「底盤指定」と基準の箇所（(1)4)②）"""
        m, w, h, d = _slab(policy="base", w=15.0, d=11.0)
        r = EstimationService._calc_slab(m, w, h, d, openings=[])
        assert r.net_area == 0 and r.gross_area == 0 and r.deduction == 0
        assert r.concrete_volume == pytest.approx(w * d * h)
        joined = "".join(r.reasons)
        assert "底盤指定" in joined and "(1)4)②" in joined and "165" in joined

    def test_unknown_policy_value_keeps_current_numbers(self):
        """未知の値は 'exclude' ではない＝現状維持（黙って数字を動かさない）"""
        m, w, h, d = _slab(policy="unknown")
        r = EstimationService._calc_slab(m, w, h, d, openings=[])
        assert r.net_area == pytest.approx(w * d)

    def test_a_formula_read_path_selects_policy(self):
        """A式のロードSQL（列挙式）が bottom_face_policy を選んでいる。
        落とすと _calc_slab の getattr が既定 None を拾い、人が選んだ「底面不要」が
        A式だけ黙って無視される＝A/Bが食い違う（2026-08-06 実測で一度嵌った）"""
        import inspect
        src = inspect.getsource(EstimationService.calculate_project)
        assert "m.bottom_face_policy" in src


class TestBFormulaSql:
    def test_sql_flags_excluded_bottom(self):
        """面SQLが is_excluded_bottom を返し、条件は「底面×人の指定」の AND"""
        from src.db.queries import spatial_queries as sq
        src = sq.CALC_FACE_CONTACTS.text
        assert "is_excluded_bottom" in src
        # 人の「計上しない」と「底盤」（2026-11-12）のどちらでも底面を外す
        assert "bottom_face_policy IN ('exclude', 'base')" in src
        # 底面判定（法線が下向き）と組み合わせている＝側面には効かない
        assert "ST_Z(fp.outward_normal) < -0.9" in src

    def test_one_floor_variant_has_same_flag(self):
        """階別クエリ（実運用経路）も同じフラグを持つ（テンプレート共有の確認）"""
        from src.db.queries import spatial_queries as sq
        assert "is_excluded_bottom" in sq.CALC_FACE_CONTACTS_ONE_FLOOR.text


class TestBFormulaAggregation:
    def test_exclude_only_reduces(self):
        """除外は continue（集計に入れない）であって、面積を足す実装になっていない"""
        import inspect
        src = inspect.getsource(SpatialCalculationServiceV2.compute_formwork_breakdown)
        assert 'getattr(r, "is_excluded_bottom", False)' in src
        assert "excluded_bottom_area += float(r.face_area)" in src
        assert "excluded_bottom_area -=" not in src

    def test_excluded_faces_are_deduplicated(self):
        """同一面が接触相手ごとに複数行来ても、除外面積を二重に数えない"""
        import inspect
        src = inspect.getsource(SpatialCalculationServiceV2.compute_formwork_breakdown)
        assert "excluded_bottom_faces" in src
        assert "if fkey not in excluded_bottom_faces" in src

    def test_fully_excluded_member_still_gets_zero(self):
        """全面が除外で消えた部材も area_map に載る＝B=0 を明示的に書く。
        載せないと旧 formwork_area_sfcgal が無言残置され、旧値 NULL の部材は
        A式=0 と合わさって FLAG_UNQUANTIFIABLE が「計算不可」を誤って立てる"""
        import inspect
        src = inspect.getsource(SpatialCalculationServiceV2.compute_formwork_breakdown)
        assert "for mid in bottom_excluded_members" in src
        assert "raw.setdefault(mid" in src
        assert "or mid in bottom_excluded_members" in src

    def test_breakdown_records_excluded_area(self):
        """除外した面積が根拠（breakdown）に残る＝「なぜ0か」を人が図面と突き合わせられる"""
        import inspect
        src = inspect.getsource(SpatialCalculationServiceV2.compute_formwork_breakdown)
        assert "bottom_excluded_area" in src


class TestBulkUpdateApi:
    def test_bulk_accepts_exclude(self):
        from src.api.members import _validate_bulk_updates
        safe = _validate_bulk_updates({"bottom_face_policy": "exclude"})
        assert safe == {"bottom_face_policy": "exclude"}

    def test_bulk_accepts_null_to_revert(self):
        """NULL（自動へ戻す）を受ける＝人が誤操作から戻れる道がある"""
        from src.api.members import _validate_bulk_updates
        safe = _validate_bulk_updates({"bottom_face_policy": None})
        assert safe == {"bottom_face_policy": None}
        assert safe["bottom_face_policy"] is None

    def test_bulk_rejects_unknown_value(self):
        """綴り違いを 500 でなく 422 で「何が正しいか」つきで返す（既存規約の踏襲）"""
        from src.api.members import _validate_bulk_updates
        with pytest.raises(HTTPException) as exc:
            _validate_bulk_updates({"bottom_face_policy": "EXCLUDE"})
        assert exc.value.status_code == 422

    def test_null_not_allowed_for_not_null_enum_columns(self):
        """NULL 許可は bottom_face_policy だけ。NOT NULL 列（型枠区分）は従来どおり拒否"""
        from src.api.members import _validate_bulk_updates
        with pytest.raises(HTTPException) as exc:
            _validate_bulk_updates({"formwork_type": None})
        assert exc.value.status_code == 422

    def test_policy_is_human_decision_field(self):
        """人が選んだポリシーは is_confirmed 自動付与の対象＝再取込 DELETE から守られる"""
        from src.api.members import _HUMAN_DECISION_FIELDS
        assert "bottom_face_policy" in _HUMAN_DECISION_FIELDS


class TestSchemas:
    def test_member_create_has_field(self):
        from src.api.members import MemberCreate
        assert "bottom_face_policy" in MemberCreate.model_fields
        assert MemberCreate.model_fields["bottom_face_policy"].default is None

    def test_member_responses_have_field(self):
        """members.py と projects.py（エディタ読込経路）の両レスポンスに載る。
        載せないと保存済みの「底面不要」印が再読込で消えたように見える"""
        from src.api.members import MemberResponse as MembersApiResponse
        from src.api.projects import MemberResponse as ProjectsApiResponse
        assert "bottom_face_policy" in MembersApiResponse.model_fields
        assert "bottom_face_policy" in ProjectsApiResponse.model_fields
