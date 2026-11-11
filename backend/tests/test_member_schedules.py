"""部材符号表（AI 2段階読み取りの第1段）の回帰テスト（2026-07-28 フェーズ1-2）

固定する仕様:
- 符号の正規化: 全角/空白/ハイフンを吸収して C1 に寄せる
- 保存: mm→m 換算・同一符号は上書き・人間上書き行（is_manual）は再読取から保護
- 引当: 完全一致優先→階プレフィクス付き（2C1→C1）の一意フォールバック・
  曖昧（2C1/3C1 併存）なら引当てない・符号一致だけで読取確信度を上げない

2026-11-11（実務の構造図での実測）で追加:
- AI の答えの行ごとの階（1 枚に 2 階〜R 階が並ぶ大梁リスト・柱リスト）を、階ごとに保存して引き当てる
- 鉄骨の部材は種類 STL・寸法なしで残し、伏図の同じ符号を型枠の部材にしない
- 大梁か小梁かは表の見出し（符号表の種類）に合わせる。柱と梁などの食い違いは従来どおり要確認
- 大文字と小文字だけが違う符号は、黙って上書きしない

2026-08-02 段階2-3（階別断面）で追加:
- 同一符号C1を階ごとに保存できる（一意キーは (project_id, floor_scope, symbol)）
- 引当は「その階 → 共通」の順。どちらを使ったかを記録に残す
- 階も共通も無い符号は既定値で埋めず needs_review を立てる（他階の断面を流用しない）
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import FLOOR_SCOPE_COMMON, Floor, MemberSchedule, Project
from src.services.member_schedule_service import (
    MemberScheduleService, _infer_type, normalize_floor_scope, normalize_symbol,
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
        assert stats == {"saved": 2, "skipped_manual": 0, "steel": 0,
                         "floors": [FLOOR_SCOPE_COMMON], "case_collisions": []}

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
        assert out[0]["width"] == 0.6 and out[0]["confidence"] == 0.4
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


class TestNormalizeFloorScope:
    def test_empty_is_common(self):
        assert normalize_floor_scope(None) == FLOOR_SCOPE_COMMON
        assert normalize_floor_scope("") == FLOOR_SCOPE_COMMON
        assert normalize_floor_scope("  ") == FLOOR_SCOPE_COMMON

    def test_variants_converge(self):
        assert normalize_floor_scope("2f") == "2F"
        assert normalize_floor_scope("２Ｆ") == "2F"
        assert normalize_floor_scope(" 2F ") == "2F"

    def test_hyphen_kept(self):
        # 符号と違いハイフンは残す（"B-1F" と "B1F" を寄せる根拠が無い）
        assert normalize_floor_scope("B-1F") == "B-1F"


class TestFloorScopedSchedules:
    """段階2-3: 実図面の柱リストは同一符号が階ごとに違う断面を持つ

    UACJ p36 柱リスト: C1 が 9F=900×900 / 2F=900×1000 / 1F=1000×1050
    """

    async def _save_three_floors(self, db, project_id):
        for scope, (w, d) in (("9F", (900, 900)), ("2F", (900, 1000)), ("1F", (1000, 1050))):
            await MemberScheduleService.save_extracted(
                db, project_id,
                [{"symbol": "C1", "member_type": "COL", "width_mm": w, "depth_mm": d}],
                source_page=36, floor_scope=scope)

    async def test_same_symbol_saved_for_three_floors(
            self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        pid = project.id
        await self._save_three_floors(async_db_session, pid)

        async_db_session.expire_all()
        rows = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == pid,
                                         MemberSchedule.symbol == "C1")
        )).scalars().all()
        sections = {r.floor_scope: (r.width, r.depth) for r in rows}
        assert sections == {"9F": (0.9, 0.9), "2F": (0.9, 1.0), "1F": (1.0, 1.05)}, \
            "同一符号C1が階ごとに保持される（旧一意キーでは3行目で落ちていた）"

    async def test_floor_section_wins(self, async_db_session, test_organization, test_user):
        """2F伏図の取込は C1 の 2F 断面（900×1000）を引き当てる"""
        project = await _make_project(async_db_session, test_organization, test_user)
        pid = project.id
        await self._save_three_floors(async_db_session, pid)

        members = [{"name": "C1", "type": "COL", "width": 0.0, "depth": 0.0, "confidence": 0.4}]
        out, matched, rows = await MemberScheduleService.apply_to_members(
            async_db_session, pid, members, floor_scope="2F")
        assert matched == 1 and rows == 3
        assert (out[0]["width"], out[0]["depth"]) == (0.9, 1.0)
        assert out[0]["_schedule_scope"] == "2F"
        assert out[0]["_schedule_scope_source"] == "floor"

        # 9F では 900×900 が引き当たる（同じ符号で違う断面）
        members9 = [{"name": "C1", "type": "COL", "width": 0.0, "depth": 0.0}]
        out9, _, _ = await MemberScheduleService.apply_to_members(
            async_db_session, pid, members9, floor_scope="9F")
        assert (out9[0]["width"], out9[0]["depth"]) == (0.9, 0.9)

    async def test_falls_back_to_common_and_records_it(
            self, async_db_session, test_organization, test_user):
        """該当階が無ければ「共通」を使い、共通を使ったことが記録に残る"""
        project = await _make_project(async_db_session, test_organization, test_user)
        pid = project.id
        await MemberScheduleService.save_extracted(
            async_db_session, pid,
            [{"symbol": "G1", "member_type": "GIR", "width_mm": 400, "depth_mm": 700}])
        # 共通で保存されている（階指定なしの既定）
        async_db_session.expire_all()
        row = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == pid)
        )).scalar_one()
        assert row.floor_scope == FLOOR_SCOPE_COMMON

        members = [{"name": "G1", "type": "GIR", "width": 0.3, "depth": 0.6, "height": 0.6}]
        out, matched, _ = await MemberScheduleService.apply_to_members(
            async_db_session, pid, members, floor_scope="3F")
        assert matched == 1
        assert (out[0]["width"], out[0]["depth"]) == (0.4, 0.7)
        assert out[0]["_schedule_scope"] == FLOOR_SCOPE_COMMON
        assert out[0]["_schedule_scope_source"] == "common", "共通で代用した事実が残る"

    async def test_other_floor_section_is_not_borrowed(
            self, async_db_session, test_organization, test_user):
        """階も共通も無ければ既定値で埋めない（他階の断面を流用しない）"""
        project = await _make_project(async_db_session, test_organization, test_user)
        pid = project.id
        await self._save_three_floors(async_db_session, pid)

        members = [{"name": "C1", "type": "COL", "width": 0.55, "depth": 0.55,
                    "confidence": 0.4}]
        out, matched, rows = await MemberScheduleService.apply_to_members(
            async_db_session, pid, members, floor_scope="5F")
        assert matched == 0 and rows == 3
        assert (out[0]["width"], out[0]["depth"]) == (0.55, 0.55), "他階の断面で上書きしない"
        assert out[0]["confidence"] == 0.4, "根拠が無いのに確信度を上げない"
        assert out[0]["_schedule_status"] == "unresolved_floor"
        assert out[0]["_schedule_other_scopes"] == ["1F", "2F", "9F"]

    async def test_symbol_absent_everywhere_is_not_floor_miss(
            self, async_db_session, test_organization, test_user):
        """表にその符号自体が無い場合は従来どおり（要確認の対象にしない）"""
        project = await _make_project(async_db_session, test_organization, test_user)
        pid = project.id
        await self._save_three_floors(async_db_session, pid)

        members = [{"name": "B9", "type": "BEM", "confidence": 0.4}]
        out, matched, _ = await MemberScheduleService.apply_to_members(
            async_db_session, pid, members, floor_scope="2F")
        assert matched == 0
        assert out[0]["_schedule_status"] == "missing"


class TestFloorScopedImport:
    """伏図取込（パイプライン）が階別断面を引き当てるところまでの一気通貫"""

    async def _make_floor(self, db, org, user, floor_name: str):
        project = Project(id=uuid4(), organization_id=org.id,
                          name="階別断面テスト", created_by=user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name=floor_name, elevation=3.5)
        db.add_all([project, floor])
        await db.commit()
        return project, floor

    async def test_import_uses_this_floor_section(
            self, async_db_session, test_organization, test_user):
        from src.services.import_pipeline_service import ImportPipelineService
        project, floor = await self._make_floor(
            async_db_session, test_organization, test_user, "2F")
        pid, fid = project.id, floor.id
        for scope, (w, d) in (("9F", (900, 900)), ("2F", (900, 1000))):
            await MemberScheduleService.save_extracted(
                async_db_session, pid,
                [{"symbol": "C1", "member_type": "COL", "width_mm": w, "depth_mm": d}],
                source_page=36, floor_scope=scope)

        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=pid, image_data=b"", floor_id=fid,
            use_mock=True, mode="replace", run_calculation=False)
        assert result["status"] == "SUCCESS"

        from src.db.models import Member
        async_db_session.expire_all()
        c1 = (await async_db_session.execute(
            select(Member).where(Member.floor_id == fid, Member.name == "C1")
        )).scalar_one()
        assert (c1.width, c1.depth) == (0.9, 1.0), "2F の断面が入る（9F の 900×900 ではない）"
        assert c1.ai_extracted["schedule_scope"] == "2F"
        assert c1.ai_extracted["schedule_scope_source"] == "floor"
        assert c1.needs_review is True, "断面表が一致しても配置・高さを含めた人の照合は必要"
        assert c1.is_confirmed is False

    async def test_import_flags_needs_review_when_no_section_for_floor(
            self, async_db_session, test_organization, test_user):
        """階も共通も無ければ既定値で埋めず needs_review を立てる（沈黙させない）"""
        from src.services.import_pipeline_service import ImportPipelineService
        project, floor = await self._make_floor(
            async_db_session, test_organization, test_user, "2F")
        pid, fid = project.id, floor.id
        # C1 は 9F の断面しか無い（2F も共通も無い）
        await MemberScheduleService.save_extracted(
            async_db_session, pid,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 900, "depth_mm": 900}],
            source_page=36, floor_scope="9F")

        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=pid, image_data=b"", floor_id=fid,
            use_mock=True, mode="replace", run_calculation=False)
        assert result["status"] == "SUCCESS"
        codes = [w["code"] for w in (result.get("warnings") or [])]
        assert "W_SCHEDULE_FLOOR_MISS" in codes, "人に届く警告として出す"

        from src.db.models import Member
        async_db_session.expire_all()
        c1 = (await async_db_session.execute(
            select(Member).where(Member.floor_id == fid, Member.name == "C1")
        )).scalar_one()
        assert (c1.width, c1.depth) == (0.6, 0.6), "9F の 900×900 を流用しない（伏図の読取値のまま）"
        assert c1.needs_review is True
        assert c1.review_reason and "2F" in c1.review_reason
        assert c1.ai_extracted["schedule_status"] == "unresolved_floor"


class TestFloorBeatsCommon:
    """中核仕様: 同じ符号が「共通」と「その階」の両方にあるとき、その階が勝つ

    2026-08-02 敵対検証の指摘: この優先順位を検証するテストが1件も無く、
    member_schedule_service の探索順を [共通, その階] へ入れ替えても全件緑だった。
    入れ替わると、階別断面を持つ実案件で全部材が共通断面（＝誤った断面）に確定する。
    """

    async def _save_common_and_floor(self, db, pid):
        # 共通 C1=600×600（階別に分かれていない表からの値）
        await MemberScheduleService.save_extracted(
            db, pid,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 600, "depth_mm": 600}])
        # 2F C1=900×1000（その階の柱リスト）
        await MemberScheduleService.save_extracted(
            db, pid,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 900, "depth_mm": 1000}],
            floor_scope="2F")

    async def test_this_floor_wins_over_common(
            self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        pid = project.id
        await self._save_common_and_floor(async_db_session, pid)

        members = [{"name": "C1", "type": "COL", "width": 0.0, "depth": 0.0}]
        out, matched, rows = await MemberScheduleService.apply_to_members(
            async_db_session, pid, members, floor_scope="2F")
        assert matched == 1 and rows == 2, "共通とその階の2行が併存している前提"
        assert (out[0]["width"], out[0]["depth"]) == (0.9, 1.0), \
            "共通(600×600)が優先されている＝探索順が逆（階別断面が効かない）"
        assert out[0]["_schedule_scope"] == "2F"
        assert out[0]["_schedule_scope_source"] == "floor"

    async def test_common_is_used_only_where_the_floor_has_none(
            self, async_db_session, test_organization, test_user):
        """同じ表で、断面がある階はその階・無い階は共通、と使い分かれる"""
        project = await _make_project(async_db_session, test_organization, test_user)
        pid = project.id
        await self._save_common_and_floor(async_db_session, pid)

        out2, _, _ = await MemberScheduleService.apply_to_members(
            async_db_session, pid,
            [{"name": "C1", "type": "COL", "width": 0.0, "depth": 0.0}], floor_scope="2F")
        out3, _, _ = await MemberScheduleService.apply_to_members(
            async_db_session, pid,
            [{"name": "C1", "type": "COL", "width": 0.0, "depth": 0.0}], floor_scope="3F")

        assert (out2[0]["width"], out2[0]["depth"]) == (0.9, 1.0)
        assert out2[0]["_schedule_scope_source"] == "floor"
        assert (out3[0]["width"], out3[0]["depth"]) == (0.6, 0.6), \
            "3F は自階の断面が無いので共通へ落ちる"
        assert out3[0]["_schedule_scope_source"] == "common"


class TestBatchImportPassesFloorScope:
    """一括取込（ImportWizard の本番経路）が符号表頁の階を渡していること

    2026-08-02 敵対検証の指摘: batch_import_service の `sched_floor_id` を None へ
    潰しても既存テスト37件が全て緑だった（save_extracted をモックして floor_scope を
    一切見ていなかった）。ここが切れると、階を選んで読ませても全部「共通」に入り、
    階別断面がまるごと無効化される。save_extracted をモックせず、**実際に保存された
    行の floor_scope** で固定する。
    """

    async def test_schedule_page_is_saved_under_its_floor(
            self, async_db_session, test_organization, test_user, monkeypatch):
        from src.services.batch_import_service import BatchImportService
        from src.services.drawing_preprocess_service import DrawingPreprocessService
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
        from src.services.task_progress import NullProgressReporter

        project = Project(id=uuid4(), organization_id=test_organization.id,
                          name="一括取込_階別断面", created_by=test_user.id)
        f2 = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.5)
        f9 = Floor(id=uuid4(), project_id=project.id, name="9F", elevation=28.0)
        async_db_session.add_all([project, f2, f9])
        await async_db_session.commit()
        pid = project.id

        received_floor_names = []

        class FakeAI:
            async def extract_member_schedule(self, image_bytes, mime_type="image/png", floor_names=None):
                received_floor_names.append(floor_names)
                # 同じ符号・違う断面を、階ちがいの2頁で読ませる
                return {"success": True, "schedules": [
                    {"symbol": "C1", "member_type": "COL",
                     "width_mm": 900, "depth_mm": 1000}]}

        async def _noop_pipeline(**kwargs):
            return {"status": "SUCCESS", "extracted_count": 0,
                    "schedule_matched": 0, "warnings": []}

        monkeypatch.setattr(DrawingPreprocessService, "prepare_image",
                            staticmethod(lambda content, page=1: (b"png", "image/png", {})))
        monkeypatch.setattr(ImportPipelineService, "run_import_pipeline",
                            staticmethod(_noop_pipeline))
        monkeypatch.setattr(SpatialCalculationServiceV2, "run_full_pipeline",
                            staticmethod(lambda db, project_id: _noop_pipeline()))

        await BatchImportService.run(
            db=async_db_session, ai=FakeAI(), content=b"pdf", project_id=pid,
            default_floor_id=f2.id, drawing_id=uuid4(), mode="replace",
            pages_plan=[
                {"page": 36, "role": "SCHEDULE", "floor_id": str(f2.id)},
                {"page": 37, "role": "SCHEDULE", "floor_id": str(f9.id)},
                {"page": 38, "role": "SCHEDULE", "floor_id": None},
            ],
            reporter=NullProgressReporter())

        async_db_session.expire_all()
        rows = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == pid)
        )).scalars().all()
        assert rows, "符号表頁から1行も保存されていない（経路が繋がっていない）"
        scopes = sorted({r.floor_scope for r in rows})
        assert scopes == sorted({FLOOR_SCOPE_COMMON, "2F", "9F"}), (
            f"符号表頁の階が渡っていない（保存された階: {scopes}）。"
            "階指定つきの頁はその階へ、指定なしの頁は共通へ入るのが仕様")
        # 2026-11-11: 行ごとの階を答えさせるため、案件の階の名前（低い順）を AI へ渡す
        assert received_floor_names == [["2F", "9F"]] * 3


class TestScheduleGapSurvivesCalculation:
    """「断面の根拠が無い」警告が積算実行で消えないこと

    2026-08-02 敵対検証の指摘: 取込が立てた needs_review を
    EstimationService.calculate_project が needs_review=FALSE で無条件に上書きし、
    取込→計算という標準フローの直後に必ず消えていた。唯一の人向け通知が消えると
    「断面の根拠が無い部材」が画面上で普通の部材と区別できなくなる。
    """

    async def test_needs_review_is_kept_after_estimation(
            self, async_db_session, test_organization, test_user):
        from src.db.models import Member
        from src.services.estimation_service import EstimationService
        from src.services.import_pipeline_service import ImportPipelineService

        project = Project(id=uuid4(), organization_id=test_organization.id,
                          name="断面欠落_積算後", created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.5)
        async_db_session.add_all([project, floor])
        await async_db_session.commit()
        pid, fid = project.id, floor.id

        # C1 は 9F の断面しか無い（2F も共通も無い）
        await MemberScheduleService.save_extracted(
            async_db_session, pid,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 900, "depth_mm": 900}],
            source_page=36, floor_scope="9F")
        await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=pid, image_data=b"", floor_id=fid,
            use_mock=True, mode="replace", run_calculation=False)

        async_db_session.expire_all()
        c1 = (await async_db_session.execute(
            select(Member).where(Member.floor_id == fid, Member.name == "C1")
        )).scalar_one()
        assert c1.needs_review is True, "前提が崩れている（取込時点で要確認が立っていない）"

        await EstimationService.calculate_project(async_db_session, pid)

        async_db_session.expire_all()
        c1 = (await async_db_session.execute(
            select(Member).where(Member.floor_id == fid, Member.name == "C1")
        )).scalar_one()
        assert c1.needs_review is True, \
            "積算が『断面の根拠が無い』警告を消している（人に届かない沈黙）"
        assert c1.review_reason, "理由まで消えている"

    async def test_confirmed_member_stops_being_flagged(
            self, async_db_session, test_organization, test_user, monkeypatch, tmp_path):
        """人が原図の根拠を確認済みにしたら断面不足を再掲しない。"""
        from copy import deepcopy
        import hashlib

        from reportlab.pdfgen import canvas

        from src.db.models import Drawing, Member
        from src.services.ai_vision_service import AIVisionService
        from src.services.estimation_service import EstimationService
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.member_evidence_review import (
            attach_evidence_source_contexts, register_evidence_resolutions,
        )
        from src.services.member_input_review import build_input_status, confirm_input

        # この試験はC1の断面不足警告の出口を扱う。同階の別部材の未解決根拠で
        # 数量が保留される契約は維持し、試験用の読取応答だけC1単体に絞る。
        original_mock = AIVisionService.mock_extraction

        def only_c1(service):
            extraction = original_mock(service)
            extraction["members"] = [m for m in extraction["members"] if m["name"] == "C1"]
            return extraction

        monkeypatch.setattr(AIVisionService, "mock_extraction", only_c1)

        # AIが高さ・基準を読めなかった原図を、人が後から照合する合成資料。
        # 期待寸法と基準は製品の計算値から作らず、ここで明記しておく。
        drawing_path = tmp_path / "synthetic-c1-review.pdf"
        document = canvas.Canvas(str(drawing_path), pagesize=(600, 800))
        document.setFont("Helvetica", 11)
        document.drawString(40, 750, "SYNTHETIC ONLY - 2F C1 - design dimensions")
        document.drawString(40, 725, "Plan: X width 600 mm; Y depth 600 mm; center X=0 m, Y=0 m")
        document.drawString(40, 700, "Section: height 3000 mm; center level FL+0.000 m")
        document.drawString(40, 675, "Top FL+1.500 m; bottom FL-1.500 m; datum: 2F floor")
        document.rect(420, 256, 36, 48)  # 左上原点のmock bboxをPDFの左下原点へ変換
        document.drawString(420, 312, "C1")
        document.rect(75, 390, 36, 180)
        document.drawString(125, 480, "H=3000 mm; center FL+0.000 m")
        document.save()
        drawing_bytes = drawing_path.read_bytes()

        project = Project(id=uuid4(), organization_id=test_organization.id,
                          name="断面欠落_確認済み", created_by=test_user.id,
                          quantity_basis="design")
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.5)
        drawing = Drawing(
            id=uuid4(), project_id=project.id, filename=drawing_path.name,
            mime="application/pdf", size_bytes=len(drawing_bytes), page_count=1,
            path=str(drawing_path), content_sha256=hashlib.sha256(drawing_bytes).hexdigest(),
        )
        async_db_session.add(project)
        await async_db_session.flush()
        async_db_session.add_all([floor, drawing])
        await async_db_session.commit()
        pid, fid, did = project.id, floor.id, drawing.id
        confirmer_id, basis = test_user.id, project.quantity_basis

        await MemberScheduleService.save_extracted(
            async_db_session, pid,
            [{"symbol": "C1", "member_type": "COL", "width_mm": 900, "depth_mm": 900}],
            source_page=36, floor_scope="9F")
        imported = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=pid, image_data=drawing_bytes, floor_id=fid,
            use_mock=True, mode="replace", run_calculation=False, drawing_id=did, page=1)
        assert imported["members_created"] == 1

        async_db_session.expire_all()
        c1 = (await async_db_session.execute(
            select(Member).where(Member.floor_id == fid, Member.name == "C1")
        )).scalar_one()
        original_reading = deepcopy(c1.ai_extracted)
        c1.is_confirmed = True
        await async_db_session.commit()

        await EstimationService.calculate_project(async_db_session, pid)

        async_db_session.expire_all()
        c1 = (await async_db_session.execute(
            select(Member).where(Member.floor_id == fid, Member.name == "C1")
        )).scalar_one()
        assert c1.needs_review is True, "確認根拠のない旧フラグだけでは確認を終えない"
        assert c1.height == 0, "未読高さを既定値で補完しない"
        assert (c1.width, c1.depth, c1.pos_x, c1.pos_y, c1.pos_z) == (0.6, 0.6, 0.0, 0.0, 0.0)
        # 合成原図1頁のC1断面を照合して採用する。既定3m補完へは戻さない。
        c1.height = 3.0
        c1.properties = {**(c1.properties or {}), "input_review": {
            "basis": basis, "note": "合成原図1頁C1の構造寸法600×600mm・高さ3000mm・中心FL±0を照合",
            "dimensions_checked": True, "position_checked": True,
            "level_reference": "center", "level_datum": "floor", "level_value_m": 0.0,
        }}
        await async_db_session.flush()
        await attach_evidence_source_contexts(async_db_session, [c1], pid, include_unresolved=True)
        state = build_input_status(c1, basis)
        # 基準位置の専用入力項目はinput_reviewで扱い、原図根拠の登録と分ける。
        issues = [issue for issue in state["evidence_review"]["issues"]
                  if issue["resolution_kind"] == "drawing_evidence"]
        notes = {
            "dimensions.basis": "合成原図1頁C1の構造寸法はX幅600mm・Y奥行600mm。9Fの900mm断面を流用しない",
            "height": "合成原図1頁C1断面の高さ3000mm、天端FL+1500mm・下端FL-1500mmを照合",
            "level.center": "合成原図1頁C1の中心X=0m・Y=0m、高さ基準は2F階基準の中心FL±0m",
        }
        assert {issue["code"] for issue in issues} == set(notes)
        assert all(issue["resolution_kind"] == "drawing_evidence" and not issue["resolved"]
                   for issue in issues)
        assert not state["can_confirm"], "一般確認だけでは原図の未解決根拠を消さない"
        register_evidence_resolutions(c1, [
            {"issue_id": issue["id"], "note": notes[issue["code"]],
             "source_drawing_id": did, "source_page": 1}
            for issue in issues
        ], state["input_fingerprint"], confirmer_id)
        confirm_input(c1, confirmer_id, basis)
        await async_db_session.commit()
        await EstimationService.calculate_project(async_db_session, pid)
        async_db_session.expire_all()
        c1 = (await async_db_session.execute(
            select(Member).where(Member.floor_id == fid, Member.name == "C1")
        )).scalar_one()
        await attach_evidence_source_contexts(async_db_session, [c1], pid)
        assert build_input_status(c1, basis)["is_confirmed"]
        assert c1.ai_extracted == original_reading, "原読取の未解決項目は削除しない"
        assert c1.needs_review is False, \
            "人が確認済みにしても警告が消えない（閉じられないフラグになっている）"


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


class TestRowFloorListTitleAndSteel:
    """2026-11-11: 実務の構造図（大梁リスト・柱リストが 1 枚に全階ぶん載る）で見つかった 3 点"""

    GIRDER_LIST = [
        {"symbol": "B1", "list_title": "大梁リスト", "member_type": "GIR", "material": "RC", "floor": "RF",
         "width_mm": 500, "depth_mm": 1000, "remarks": "500×1,000"},
        {"symbol": "B1", "list_title": "大梁リスト", "member_type": "GIR", "material": "RC", "floor": "2F",
         "width_mm": 650, "depth_mm": 1000, "remarks": "650×1,000"},
        {"symbol": "CB1", "list_title": "小梁リスト（1）", "member_type": "BEM", "material": "RC", "floor": None,
         "width_mm": 350, "depth_mm": 1000},
    ]

    async def test_row_floor_is_saved_and_resolved_per_floor(
            self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        stats = await MemberScheduleService.save_extracted(
            async_db_session, project.id, self.GIRDER_LIST, source_page=58)
        assert stats["saved"] == 3 and stats["steel"] == 0
        assert stats["floors"] == sorted(["2F", "RF", FLOOR_SCOPE_COMMON])

        rows = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == project.id))).scalars().all()
        by_key = {(r.floor_scope, r.symbol): r for r in rows}
        assert by_key[("RF", "B1")].width == 0.5 and by_key[("2F", "B1")].width == 0.65
        assert by_key[("2F", "B1")].remarks == "650×1,000 ［大梁リスト］"

        for floor, expected in (("2F", 0.65), ("RF", 0.5)):
            out, matched, _ = await MemberScheduleService.apply_to_members(
                async_db_session, project.id,
                [{"name": "B1", "type": "GIR", "confidence": 0.9},
                 {"name": "CB1", "type": "BEM", "confidence": 0.9}], floor_scope=floor)
            assert matched == 2
            assert out[0]["width"] == expected and out[0]["_schedule_scope_source"] == "floor"
            assert out[1]["width"] == 0.35 and out[1]["_schedule_scope_source"] == "common"

        # 表に無い階（3F）の B1 は、他の階の断面を流用しない
        out, matched, _ = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, [{"name": "B1", "type": "GIR"}], floor_scope="3F")
        assert matched == 0 and out[0]["_schedule_status"] == "unresolved_floor"

    async def test_steel_rows_are_kept_as_out_of_scope(
            self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        stats = await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "sb20", "list_title": "鉄骨二次部材リスト", "member_type": "BEM", "material": "S",
              "width_mm": 100, "depth_mm": 200, "remarks": "H-200×100"},
             {"symbol": "b70", "list_title": "小梁リスト（2）", "member_type": "BEM", "material": "RC",
              "width_mm": 350, "depth_mm": 700}])
        assert stats["saved"] == 2 and stats["steel"] == 1
        steel = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == project.id,
                                         MemberSchedule.symbol == "SB20"))).scalar_one()
        assert steel.member_type == "STL" and steel.width is None and steel.depth is None
        assert steel.remarks == "鉄骨（型枠の対象外） H-200×100 ［鉄骨二次部材リスト］"

        members = [{"name": "sb20", "type": "BEM", "width": 0.2, "confidence": 0.8},
                   {"name": "b70", "type": "BEM", "confidence": 0.8}]
        out, matched, _ = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, members)
        assert matched == 1, "鉄骨の符号は引き当ての件数に数えない"
        assert out[0]["_schedule_status"] == "steel" and out[0]["width"] == 0.2
        assert out[1]["_schedule_status"] == "matched" and out[1]["depth"] == 0.7

    async def test_girder_or_beam_follows_the_list_title(
            self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "B1", "list_title": "大梁リスト", "member_type": "GIR", "material": "RC",
              "width_mm": 650, "depth_mm": 1000},
             {"symbol": "C1", "list_title": "RC柱リスト", "member_type": "COL", "material": "RC",
              "width_mm": 1100, "depth_mm": 1100}])
        members = [{"name": "B1", "type": "BEM", "confidence": 0.9},   # 伏図では小梁と読んだ
                   {"name": "C1", "type": "GIR", "confidence": 0.9}]   # 柱と梁の食い違いは寄せない
        out, matched, _ = await MemberScheduleService.apply_to_members(
            async_db_session, project.id, members)
        assert matched == 1
        assert out[0]["type"] == "GIR" and out[0]["_type_before_schedule"] == "BEM"
        assert out[0]["width"] == 0.65 and out[0]["height"] == 1.0
        assert out[1]["type"] == "GIR" and out[1]["_schedule_status"] == "type_mismatch"
        assert "width" not in out[1]

    async def test_case_only_difference_is_not_silently_overwritten(
            self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        stats = await MemberScheduleService.save_extracted(
            async_db_session, project.id,
            [{"symbol": "b1", "member_type": "BEM", "width_mm": 300, "depth_mm": 600},
             {"symbol": "B1", "member_type": "GIR", "width_mm": 600, "depth_mm": 900},
             {"symbol": "ｂ-1", "member_type": "BEM", "width_mm": 300, "depth_mm": 600}])  # 表記の揺れは同じ符号
        assert stats["saved"] == 2, "同じ符号の 2 度目は上書き、大文字だけ違う符号は保存しない"
        assert stats["case_collisions"] == [{"floor_scope": FLOOR_SCOPE_COMMON, "kept": "b1", "skipped": "B1"}]
        row = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == project.id))).scalar_one()
        assert row.member_type == "BEM" and row.width == 0.3
