"""部材符号表（AI 2段階読み取りの第1段）の回帰テスト（2026-07-28 フェーズ1-2）

固定する仕様:
- 符号の正規化: 全角/空白/ハイフンを吸収して C1 に寄せる
- 保存: mm→m 換算・同一符号は上書き・人間上書き行（is_manual）は再読取から保護
- 引当: 完全一致優先→階プレフィクス付き（2C1→C1）の一意フォールバック・
  曖昧（2C1/3C1 併存）なら引当てない・引当部材は確信度0.9へ
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import MemberSchedule, Project
from src.services.member_schedule_service import (
    MemberScheduleService, _infer_type, normalize_symbol,
)


class TestNormalizeSymbol:
    def test_variants_converge(self):
        assert normalize_symbol("C1") == "C1"
        assert normalize_symbol("c-1") == "C1"
        assert normalize_symbol("Ｃ１") == "C1"
        assert normalize_symbol(" C 1 ") == "C1"

    def test_floor_prefix_preserved(self):
        assert normalize_symbol("2C1") == "2C1"

    def test_empty(self):
        assert normalize_symbol("") == ""
        assert normalize_symbol(None) == ""


class TestInferType:
    def test_prefixes(self):
        assert _infer_type("C1", None) == "COL"
        assert _infer_type("G3", "INVALID") == "GIR"
        assert _infer_type("FG1", None) == "FGB"
        assert _infer_type("2C1", None) == "COL"   # 階プレフィクスを外して判定
        assert _infer_type("W15", None) == "WAL"

    def test_ai_type_wins_when_valid(self):
        assert _infer_type("X9", "SLB") == "SLB"

    def test_unknown(self):
        assert _infer_type("Z9", None) == "OTH"


async def _make_project(db, org, user):
    project = Project(id=uuid4(), organization_id=org.id,
                      name="符号表テスト", created_by=user.id)
    db.add(project)
    await db.commit()
    return project


class TestSaveExtracted:
    async def test_mm_to_m_and_upsert(self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        stats = await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 600, "depth_mm": 600},
             {"symbol": "G1", "member_type": "GIR", "width_mm": 400, "depth_mm": 700}],
            source_page=12)
        assert stats == {"saved": 2, "skipped_manual": 0}

        rows = {r.symbol: r for r in (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == project.id)
        )).scalars().all()}
        assert rows["C1"].width == 0.6 and rows["C1"].depth == 0.6
        assert rows["G1"].width == 0.4 and rows["G1"].depth == 0.7

        # 再読取で上書き（is_manual=False の行）
        pid = project.id  # expire_all 後の ORM 属性アクセス（同期リフレッシュ）を避ける
        await MemberScheduleService.save_extracted(
            async_db_session, pid,
            [{"symbol": "C-1", "member_type": "COL", "width_mm": 650, "depth_mm": 650}])
        async_db_session.expire_all()
        c1 = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == pid,
                                         MemberSchedule.symbol == "C1")
        )).scalar_one()
        assert c1.width == 0.65, "C-1 は正規化されて C1 行を上書きする"

    async def test_manual_rows_protected(self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 600, "depth_mm": 600}])
        row = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == project.id)
        )).scalar_one()
        row.is_manual = True
        row.width = 0.7
        await async_db_session.commit()

        pid = project.id  # expire_all 後の ORM 属性アクセスを避ける
        stats = await MemberScheduleService.save_extracted(
            async_db_session, pid,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 600, "depth_mm": 600}])
        assert stats["skipped_manual"] == 1
        async_db_session.expire_all()
        row2 = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == pid)
        )).scalar_one()
        assert row2.width == 0.7, "人間の上書きはAI再読取で消えない"


class TestApplyToMembers:
    async def test_exact_and_prefix_fallback(self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 600, "depth_mm": 600},
             {"symbol": "2G1", "member_type": "GIR", "width_mm": 400, "depth_mm": 700}])

        members = [
            {"name": "C1", "type": "COL", "width": 0.0, "depth": 0.0, "confidence": 0.4},
            {"name": "G1", "type": "GIR", "confidence": 0.4},   # 2G1 が一意→引当
            {"name": "B9", "type": "BEM", "confidence": 0.4},   # 表になし
        ]
        out, matched, table_rows = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, members)
        assert matched == 2
        assert table_rows == 2
        assert out[0]["width"] == 0.6 and out[0]["confidence"] == 0.9
        assert out[1]["width"] == 0.4 and out[1]["depth"] == 0.7
        assert "width" not in out[2] or out[2].get("width") is None or out[2].get("confidence") == 0.4

    async def test_wall_thickness_does_not_destroy_length(
            self, async_db_session, test_organization, test_user):
        """壁の符号表は「厚み」しか持たない。厚みを長さ側へ書くと長さが消える

        旧実装は型を見ずに width_mm を width へ入れており、伏図が
        「長さ=width / 厚=depth」で返した壁の長さが厚みで潰れていた
        （実測: 長さ6.0×高さ3.0 の壁が 36.0m² → 1.08m²）
        """
        project = await _make_project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "W1", "member_type": "WAL", "width_mm": 180, "depth_mm": None}])

        members = [
            # 伏図が「長さ=width / 厚=depth」で返した壁
            {"name": "W1", "type": "WAL", "width": 6.0, "depth": 0.2, "height": 3.0},
        ]
        out, matched, _ = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, members)
        assert matched == 1
        assert out[0]["width"] == 6.0      # 長さは保持
        assert out[0]["depth"] == 0.18     # 厚みだけ符号表で更新

    async def test_wall_thickness_when_flat_axes_reversed(
            self, async_db_session, test_organization, test_user):
        """伏図が「厚=width / 長さ=depth」で返しても同じ結果になる"""
        project = await _make_project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "W1", "member_type": "WAL", "width_mm": 180, "depth_mm": None}])

        members = [{"name": "W1", "type": "WAL", "width": 0.2, "depth": 6.0, "height": 3.0}]
        out, _, _ = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, members)
        assert out[0]["depth"] == 6.0      # 長さは保持
        assert out[0]["width"] == 0.18     # 厚みだけ更新

    async def test_slab_thickness_goes_to_height(
            self, async_db_session, test_organization, test_user):
        """スラブ厚は height。平面寸法（width/depth）を潰さない"""
        project = await _make_project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "S1", "member_type": "SLB", "width_mm": 180, "depth_mm": None}])

        members = [{"name": "S1", "type": "SLB", "width": 7.0, "depth": 6.0, "height": 0.15}]
        out, _, _ = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, members)
        assert (out[0]["width"], out[0]["depth"]) == (7.0, 6.0)
        assert out[0]["height"] == 0.18

    async def test_beam_depth_also_updates_height(
            self, async_db_session, test_organization, test_user):
        """梁のせいは height が正典。符号表の D を height にも反映する

        反映しないと側面積（せい×スパン×2）だけ伏図読みの古い値で計算される
        """
        project = await _make_project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "G1", "member_type": "GIR", "width_mm": 400, "depth_mm": 700}])

        members = [{"name": "G1", "type": "GIR", "width": 0.3, "depth": 0.6, "height": 0.6}]
        out, _, _ = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, members)
        assert out[0]["width"] == 0.4
        assert out[0]["depth"] == 0.7
        assert out[0]["height"] == 0.7

    async def test_column_height_untouched(
            self, async_db_session, test_organization, test_user):
        """柱の depth は断面寸法。height（階高側）を書き換えてはいけない"""
        project = await _make_project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 800, "depth_mm": 800}])

        members = [{"name": "C1", "type": "COL", "width": 0.6, "depth": 0.6, "height": 3.0}]
        out, _, _ = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, members)
        assert (out[0]["width"], out[0]["depth"]) == (0.8, 0.8)
        assert out[0]["height"] == 3.0

    async def test_ambiguous_prefix_not_applied(self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "2C1", "member_type": "COL", "width_mm": 600, "depth_mm": 600},
             {"symbol": "3C1", "member_type": "COL", "width_mm": 550, "depth_mm": 550}])
        members = [{"name": "C1", "type": "COL", "confidence": 0.4}]
        out, matched, table_rows = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, members)
        assert matched == 0, "階違いで曖昧な符号は誤寸法を入れず未確定のまま"
        assert table_rows == 2
        assert out[0]["confidence"] == 0.4


class TestUnitPrices:
    """単価マスタ（2026-07-28 フェーズ1-5）の回帰"""

    async def test_catalog_merge_and_upsert(self, async_db_session, test_organization):
        from src.services.unit_price_service import UnitPriceService, CATALOG
        oid = test_organization.id

        items = await UnitPriceService.list_with_catalog(async_db_session, oid)
        assert len(items) == len(CATALOG)
        assert all(i["price"] is None for i in items)

        saved = await UnitPriceService.upsert_bulk(async_db_session, oid, [
            {"item_key": "CORE:NORMAL:ABOVE_GROUND", "price": 1200},
            {"item_key": "AUX:止水板", "price": 800},
        ])
        assert saved == 2
        pm = await UnitPriceService.get_price_map(async_db_session, oid)
        assert pm == {"CORE:NORMAL:ABOVE_GROUND": 1200.0, "AUX:止水板": 800.0}

        # None で未設定に戻す（get_price_map から消える）
        await UnitPriceService.upsert_bulk(async_db_session, oid, [
            {"item_key": "AUX:止水板", "price": None},
        ])
        pm2 = await UnitPriceService.get_price_map(async_db_session, oid)
        assert "AUX:止水板" not in pm2

    async def test_org_scoped(self, async_db_session, test_organization, other_organization):
        from src.services.unit_price_service import UnitPriceService
        await UnitPriceService.upsert_bulk(async_db_session, test_organization.id, [
            {"item_key": "CORE:NORMAL:FOUNDATION", "price": 999},
        ])
        pm_other = await UnitPriceService.get_price_map(async_db_session, other_organization.id)
        assert pm_other == {}, "単価は組織スコープ（他組織に漏れない）"
