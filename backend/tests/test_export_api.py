"""
エクスポート API テスト（IDOR防止 + レスポンス検証）
"""
from datetime import datetime
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, Organization, Project, Snapshot, User
from src.services.audit_report_service import AuditReportService
from src.utils.jis_round import jis_round


@pytest.fixture
async def project_with_member(
    async_db_session: AsyncSession,
    test_organization: Organization,
    test_user: User,
) -> Project:
    """部材付きプロジェクト（エクスポートに最低限必要なデータ）"""
    project = Project(
        id=uuid4(),
        name="エクスポートテスト",
        organization_id=test_organization.id,
        created_by=test_user.id,
    )
    async_db_session.add(project)
    await async_db_session.flush()

    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.flush()

    member = Member(
        id=uuid4(),
        floor_id=floor.id,
        type="COL",
        name="C1",
        width=0.8,
        height=3.0,
        depth=0.8,
        pos_x=5.0,
        pos_y=5.0,
        pos_z=0.0,
        formwork_type="NORMAL",
        location_type="ABOVE_GROUND",
    )
    async_db_session.add(member)
    await async_db_session.commit()
    await async_db_session.refresh(project)
    return project


@pytest.fixture
async def other_project_with_member(
    async_db_session: AsyncSession,
    other_organization: Organization,
    other_user: User,
) -> Project:
    """別組織のプロジェクト（IDOR テスト用）"""
    project = Project(
        id=uuid4(),
        name="他社プロジェクト",
        organization_id=other_organization.id,
        created_by=other_user.id,
    )
    async_db_session.add(project)
    await async_db_session.flush()

    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.commit()
    await async_db_session.refresh(project)
    return project


class TestCalculationReport:
    """計算根拠レポートテスト"""

    async def test_calculation_report_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """正常に計算根拠レポート取得"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/calculation-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "members" in data or "project_name" in data or isinstance(data, dict)

    async def test_calculation_report_unauthenticated(
        self, client: AsyncClient, project_with_member: Project,
    ):
        """未認証で拒否"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/calculation-report",
        )
        assert resp.status_code == 401

    async def test_calculation_report_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_project_with_member: Project,
    ):
        """別組織のプロジェクト → 404"""
        resp = await client.get(
            f"/api/projects/{other_project_with_member.id}/export/calculation-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404


class TestInternalBreakdown:
    """社内内訳書エクスポートテスト"""

    async def test_internal_breakdown_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """正常に内訳書Excel出力"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/internal-breakdown",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert "spreadsheetml" in resp.headers["content-type"]
        assert "filename*=UTF-8''" in resp.headers["content-disposition"]

    async def test_internal_breakdown_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_project_with_member: Project,
    ):
        """別組織のプロジェクト → 404"""
        resp = await client.get(
            f"/api/projects/{other_project_with_member.id}/export/internal-breakdown",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404


class TestAuditReport:
    """計算根拠PDFテスト"""

    async def test_audit_report_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """正常にPDF出力"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/audit-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/pdf"

    async def test_audit_report_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_project_with_member: Project,
    ):
        """別組織のプロジェクト → 404"""
        resp = await client.get(
            f"/api/projects/{other_project_with_member.id}/export/audit-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404


class TestMLITExport:
    """官公庁フォーマットテスト"""

    async def test_mlit_invalid_type(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """無効なレポート種別 → 422"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/mlit/invalid",
            cookies=auth_cookies,
        )
        assert resp.status_code == 422

    async def test_mlit_summary_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """数量集計表（summary）の正常出力"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/mlit/summary",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert "spreadsheetml" in resp.headers["content-type"]


class TestGenericExport:
    """汎用フォーマットテスト"""

    async def test_invalid_format(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """無効なフォーマット → 422"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/invalid_format",
            cookies=auth_cookies,
        )
        assert resp.status_code == 422

    async def test_csv_export_success(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
    ):
        """CSV出力"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/csv",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200
        assert "csv" in resp.headers["content-type"]

    async def test_export_idor_blocked(
        self, client: AsyncClient, auth_cookies: dict,
        other_project_with_member: Project,
    ):
        """別組織のプロジェクト → 404"""
        resp = await client.get(
            f"/api/projects/{other_project_with_member.id}/export/csv",
            cookies=auth_cookies,
        )
        assert resp.status_code == 404


# ============================================================
# 計算根拠PDF: 採用値の単一系統（2026-08-01 段階1-1）
# ============================================================

async def _seed_mixed_source_project(
    db: AsyncSession, org: Organization, user: User, settings: dict | None = None,
) -> tuple[Project, dict]:
    """採用値の出所が3種類（locked / geometry_b / estimation_a）混在する案件を作る

    出所ごとに採用規則が違うため、1種類だけの案件では
    「明細＝採用値」への統一が全経路で効いているかを確かめられない。
    """
    project = Project(id=uuid4(), name="採用値単一系統テスト",
                      organization_id=org.id, created_by=user.id, settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)

    # geometry_b: HYBRID_B型 かつ formwork_area_sfcgal あり → 幾何Bが採用される
    col = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                 width=0.9, height=3.5, depth=1.0,
                 pos_x=0.0, pos_y=0.0, pos_z=1.75,
                 formwork_area_sfcgal=12.0)
    # locked: 人が確定済み → 再計算で上書きされず、その値が採用される
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
                  width=5.0, height=3.0, depth=0.2,
                  pos_x=5.0, pos_y=3.0, pos_z=1.5,
                  is_locked=True, formwork_area=30.0, formwork_area_sfcgal=99.0)
    # estimation_a: HYBRID_B対象外の形状特異型 → 積算式Aが採用される
    stair = Member(id=uuid4(), floor_id=floor.id, type="STR", name="ST1",
                   width=1.2, height=3.0, depth=1.0,
                   pos_x=10.0, pos_y=0.0, pos_z=1.5)

    db.add_all([project, floor, col, wall, stair])
    await db.commit()

    # 幾何B（SpatialCalculationServiceV2 が書く）の計算根拠を1件仕込む。
    # 採用値が幾何B由来の部材は、この行がPDFに載らないと根拠が文書上存在しない
    await db.execute(text("""
        INSERT INTO calculation_reasons
        (id, project_id, member_id, calculation_type, rule_applied,
         input_values, output_value, reasoning)
        VALUES (gen_random_uuid(), :pid, :mid, 'formwork_b',
                '3D幾何接触×積算基準補正層', CAST('{}' AS jsonb), 12.0, :reason)
    """), {"pid": project.id, "mid": col.id,
           "reason": "型枠面積 12.0 m² ＝ 面合計 13.3 − 接続部控除 1.3（4面）"})
    await db.commit()

    return project, {"col": col, "wall": wall, "stair": stair}


@pytest.fixture
async def mixed_source_project(
    async_db_session: AsyncSession, test_organization: Organization, test_user: User,
):
    """出所3種混在の案件（小口ポリシー未設定）"""
    return await _seed_mixed_source_project(async_db_session, test_organization, test_user)


class TestAuditReportSingleSource:
    """計算根拠PDFが採用値の単一系統になっていることを固定する

    何を固定する仕様か:
        表紙の合計（採用値）と明細の数量列が**同じ系統の数字**であること。
        旧実装は表紙＝採用値・明細＝積算式Aで、基準プロジェクト実測 3455.56 と
        3595.24（差 139.68 m²）が同一PDFに同居していた。提出文書の中で
        数字が食い違う状態を二度と作らないための回帰テスト。
    """

    async def test_detail_total_equals_cover_total(
        self, async_db_session: AsyncSession, mixed_source_project,
    ):
        """明細の数量合計＝表紙の合計（丸めまで一致）"""
        project, members = mixed_source_project
        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)

        detail_sum = jis_round(sum(m["adopted_area"] for m in data["members"]), 2)
        assert data["detail_total"] == detail_sum
        assert data["detail_total"] == data["cover_total"]
        assert data["totals_match"] is True

        # 採用規則どおりの値が明細に出ていること（積算式Aの値ではない）
        by_name = {m["member_name"]: m for m in data["members"]}
        assert by_name["C1"]["adopted_area"] == 12.0, "幾何Bの値を採用する"
        assert by_name["W1"]["adopted_area"] == 30.0, "ロック値を採用する"
        assert by_name["C1"]["net_area"] != by_name["C1"]["adopted_area"], (
            "積算式Aとは別値であること（このテストが素通りしない前提条件）"
        )

    async def test_area_source_always_present(
        self, async_db_session: AsyncSession, mixed_source_project,
    ):
        """全部材に出所（locked / geometry_b / estimation_a）が必ず出る"""
        project, _ = mixed_source_project
        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)

        allowed = {"locked", "geometry_b", "estimation_a"}
        for m in data["members"]:
            assert m["area_source"] in allowed, f"{m['member_name']} の出所が不正"
            assert m["area_source_label"], f"{m['member_name']} の出所ラベルが空"

        by_name = {m["member_name"]: m["area_source"] for m in data["members"]}
        assert by_name == {"C1": "geometry_b", "W1": "locked", "ST1": "estimation_a"}

    async def test_geometry_b_member_has_b_side_basis(
        self, async_db_session: AsyncSession, mixed_source_project,
    ):
        """採用値が幾何Bの部材は、B系統の計算根拠が本文に1行以上載る

        A系統の根拠だけを載せると「提出した数量の根拠が文書上どこにも無い」状態になる。
        """
        project, _ = mixed_source_project
        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)

        col = next(m for m in data["members"] if m["member_name"] == "C1")
        assert len(col["basis_lines"]) >= 1
        assert any("面合計" in line for line in col["basis_lines"]), (
            "B系統(calculation_reasons.formwork_b)の根拠文が載ること"
        )
        # 不採用のA系統は「参考」として区別され、採用値の根拠と混ざらない
        assert any("参考（積算式A・不採用）" in line for line in col["reference_lines"])

    async def test_geometry_b_without_reason_record_still_states_basis(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """B系統の根拠レコードが無い場合も、根拠欄を空にしない

        「幾何B採用だが根拠未生成」という事実をそのまま書く。
        もっともらしい説明を作って数量の出所を偽らない。
        """
        project = Project(id=uuid4(), name="根拠未生成テスト",
                          organization_id=test_organization.id, created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        col = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C9",
                     width=0.9, height=3.5, depth=1.0,
                     pos_x=0.0, pos_y=0.0, pos_z=1.75, formwork_area_sfcgal=7.5)
        async_db_session.add_all([project, floor, col])
        await async_db_session.commit()

        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        target = next(m for m in data["members"] if m["member_name"] == "C9")
        assert target["area_source"] == "geometry_b"
        assert len(target["basis_lines"]) >= 1
        assert "未生成" in target["basis_lines"][0]
        assert data["detail_total"] == data["cover_total"]

    async def test_edge_face_exclude_project_totals_match(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """小口を拾わない設定の案件でも 明細合計＝表紙合計 が崩れない"""
        project, _ = await _seed_mixed_source_project(
            async_db_session, test_organization, test_user,
            settings={"edge_face_policy": "exclude"},
        )
        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)

        assert data["detail_total"] == data["cover_total"]
        assert data["totals_match"] is True

    async def test_approved_project_imprints_approver_and_snapshot(
        self, async_db_session: AsyncSession, mixed_source_project, test_user: User,
    ):
        """承認済み案件は承認者・承認日時・参照スナップショットIDがPDFデータに載る"""
        project, _ = mixed_source_project
        approved_at = datetime.utcnow().isoformat()
        snapshot = Snapshot(id=uuid4(), project_id=project.id,
                            name="提出版 (2026-08-01)", description="承認時点の凍結",
                            data={"members": []})
        async_db_session.add(snapshot)
        project.settings = {
            **(project.settings or {}),
            "status": "approved",
            "safety_factor": 1.0,
            "approved_by": str(test_user.id),
            "approved_at": approved_at,
        }
        await async_db_session.commit()

        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        approval = data["approval"]
        assert approval["status"] == "approved"
        assert approval["approved_by_email"] == test_user.email
        assert approval["approved_at"] == approved_at
        assert approval["snapshot_id"] == str(snapshot.id)

    async def test_draft_project_is_not_shown_as_approved(
        self, async_db_session: AsyncSession, mixed_source_project,
    ):
        """未承認案件は承認者欄が空（未承認を承認済みに見せない）"""
        project, _ = mixed_source_project
        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        assert data["approval"]["status"] == "draft"
        assert data["approval"]["approved_by_email"] is None
        assert data["approval"]["snapshot_id"] is None

    async def test_draft_project_with_settings_is_not_shown_as_approved(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """settings が非NULLでも status を読んで未承認と判定する

        なぜ settings=None と別に要るのか:
            旧実装は `if not row.settings: return` で早期 return しており、
            status を読む行は settings が NULL の案件でしか実行されなかった。
            実運用の案件は settings が非 NULL（例: edge_face_policy）なので、
            「未承認を承認済みに見せない」保証が本番経路を一度も通っていなかった。
            この状態では status の判定を `"approved"` 固定に書き換えても
            テストが全部通る（＝網に識別力が無い）。
        """
        project, _ = await _seed_mixed_source_project(
            async_db_session, test_organization, test_user,
            settings={"edge_face_policy": "exclude"},
        )
        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        assert data["approval"]["status"] == "draft"
        assert data["approval"]["approved_by_email"] is None
        assert data["approval"]["snapshot_id"] is None

    async def test_approved_locked_member_basis_connects_the_numbers(
        self, async_db_session: AsyncSession, mixed_source_project, test_user: User,
    ):
        """確定値の根拠が「人が確定したから」で終わらず、算出値と安全率で繋がる

        承認処理は全部材をロックするため、承認済み案件＝実際に提出するPDFでは
        全行の出所が locked になる。根拠が
        「人が確定しロックした数量」だけだとトートロジーで、
        さらに安全率が掛かると参考欄の算出値（27.27）と明細の数量（30.0）が
        可視的に食い違ったまま、両者を結ぶ算式が文書のどこにも無い状態になる。
        """
        project, members = mixed_source_project
        project.settings = {
            **(project.settings or {}),
            "status": "approved",
            "safety_factor": 1.1,
            "approved_by": str(test_user.id),
            "approved_at": datetime.utcnow().isoformat(),
        }
        await async_db_session.commit()

        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        wall = next(m for m in data["members"] if m["member_name"] == "W1")
        assert wall["area_source"] == "locked"

        joined = " / ".join(wall["basis_lines"])
        assert "安全率 1.1" in joined, f"安全率が根拠に出ていない: {wall['basis_lines']}"
        # 30.0 / 1.1 = 27.27（採用値と参考値を結ぶ算式が本文に出ること）
        assert "27.27" in joined, f"算出値が根拠に出ていない: {wall['basis_lines']}"
        assert f"確定値 {wall['adopted_area']}" in joined
        assert any("確定前の算出根拠" in line for line in wall["basis_lines"]), (
            "何を確定した値なのかが根拠に出ること"
        )

    async def test_special_formwork_block_reconciles_with_cover_total(
        self, async_db_session: AsyncSession, test_organization, test_user,
    ):
        """特殊型枠を含む案件で「区分別＋特殊型枠＝表紙合計」が文書上で閉じる

        by_classification は estimation_service で特殊型枠7種を除外し、
        表紙合計（total_formwork）は無条件に加算する。区分別集計だけを刷ると
        表紙と合わない集計ブロックが同じPDFに残り、その差分の数量が
        どの表にも現れない（本タスクが潰したはずの食い違いが場所を変えて残る）。
        """
        project = Project(id=uuid4(), name="特殊型枠つき案件",
                          organization_id=test_organization.id, created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        col = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                     width=0.9, height=3.5, depth=1.0,
                     pos_x=0.0, pos_y=0.0, pos_z=1.75, formwork_area_sfcgal=12.0)
        # MIZ（溝型枠）= 特殊型枠7種。by_classification からは除外される
        mizo = Member(id=uuid4(), floor_id=floor.id, type="MIZ", name="MIZ1",
                      width=0.3, height=0.3, depth=3.0,
                      pos_x=5.0, pos_y=0.0, pos_z=0.15)
        async_db_session.add_all([project, floor, col, mizo])
        await async_db_session.commit()

        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)

        assert data["special_formwork"], "特殊型枠がPDFデータに出ていない"
        assert data["special_total"] > 0
        # 区分別だけでは表紙合計に届かない＝このテストが素通りしない前提条件
        assert data["classification_total"] < data["cover_total"]
        assert data["classification_sum"] == jis_round(
            data["classification_total"] + data["special_total"], 2)
        assert data["classification_matches_cover"] is True, (
            f"区分別 {data['classification_total']} ＋ 特殊型枠 {data['special_total']} が"
            f" 表紙合計 {data['cover_total']} と合わない"
        )

        # 特殊型枠ブロックを実際に刷る経路（改ページ判定を含む）が落ちないこと。
        # ※ 刷られた文字列そのものの検証はできていない（PDF からテキストを
        #   取り出すライブラリがこの環境に無い）。ここは「描画が落ちない」までの保証
        pdf = await AuditReportService.export(
            async_db_session, project.id, project.name)
        assert pdf.startswith(b"%PDF") and len(pdf) > 1000

    async def test_pdf_binary_is_generated(
        self, async_db_session: AsyncSession, mixed_source_project,
    ):
        """新しい描画経路（出所ラベル・承認欄・折り返し）でもPDFが生成できる"""
        project, _ = mixed_source_project
        pdf = await AuditReportService.export(
            async_db_session, project.id, project.name)
        assert pdf.startswith(b"%PDF")
        assert len(pdf) > 1000
