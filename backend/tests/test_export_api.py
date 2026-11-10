"""
エクスポート API テスト（IDOR防止 + レスポンス検証 + 出力の読み取り専用性）
"""
from datetime import datetime
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, Organization, Project, Snapshot, User
from src.services.audit_report_service import AuditReportService
from src.services.estimation_service import EstimationService
from src.utils.jis_round import jis_round


async def run_estimation(db: AsyncSession, project_id) -> dict:
    """積算を1回だけ走らせて数量を保存する（帳票の前提を作る）

    2026-08-03 段階4-2 以降、帳票は**保存値を読むだけ**になったので、
    「まだ一度も積算していないプロジェクト」は出力できない（409）。
    帳票の中身を検証するテストは、まずここで数量を保存してから出力する。
    """
    return await EstimationService.calculate_project(db, project_id)


async def member_state(db: AsyncSession, project_id) -> list[tuple]:
    """数量に関わる列 ＋ **行のバージョン(xmin)** を丸ごと読む

    なぜ xmin か:
        members に updated_at は無い（実測: \\d members に列なし）。
        xmin は PostgreSQL がその行を最後に書いたトランザクションの ID で、
        **同じ値で UPDATE し直しただけでも変わる**。
        「値は同じだが書き込みは起きていた」を見逃さないための物差し。
    """
    rows = await db.execute(text("""
        SELECT m.id::text AS id, m.xmin::text AS row_version,
               m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume,
               m.effective_area, m.needs_review, m.review_reason,
               m.is_locked, m.is_locked_by_approval
        FROM members m
        JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :pid
        ORDER BY m.id
    """), {"pid": str(project_id)})
    return [tuple(r) for r in rows.fetchall()]


async def reason_counts(db: AsyncSession, project_id) -> dict:
    """calculation_reasons の行数 ＋ **行の id**

    行数だけでは足りない。旧実装は DELETE してから同じ本数を INSERT し直すので、
    件数は一致したまま「監査証跡が別物に入れ替わっている」を見逃す。
    id まで見て初めて「証跡がそのまま残っている」と言える。
    """
    rows = await db.execute(text("""
        SELECT id::text AS id, calculation_type
        FROM calculation_reasons
        WHERE project_id = CAST(:pid AS uuid)
        ORDER BY id
    """), {"pid": str(project_id)})
    ids = [(r.id, r.calculation_type) for r in rows.fetchall()]
    counts: dict = {}
    for _, ctype in ids:
        counts[ctype] = counts.get(ctype, 0) + 1
    return {"counts": counts, "ids": ids}


@pytest.fixture
async def project_with_member(
    async_db_session: AsyncSession,
    test_organization: Organization,
    test_user: User,
) -> Project:
    """部材付き **かつ積算済み** のプロジェクト（エクスポートに最低限必要なデータ）"""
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
    await run_estimation(async_db_session, project.id)
    await async_db_session.refresh(project)
    return project


@pytest.fixture
async def uncalculated_project(
    async_db_session: AsyncSession,
    test_organization: Organization,
    test_user: User,
) -> Project:
    """部材はあるが**一度も積算していない**プロジェクト"""
    project = Project(id=uuid4(), name="未計算プロジェクト",
                      organization_id=test_organization.id, created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    member = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                    width=0.8, height=3.0, depth=0.8,
                    pos_x=5.0, pos_y=5.0, pos_z=0.0)
    async_db_session.add_all([project, floor, member])
    await async_db_session.commit()
    return project


@pytest.fixture
async def viewer_auth_cookies(async_db_session: AsyncSession,
                              test_organization: Organization) -> dict:
    """**同じ組織**の閲覧専用（viewer）ユーザーの認証Cookie

    他組織のユーザーだと 404 で止まり、役割チェックまで到達しない。
    「閲覧専用でも出力できる」を確かめるには同一組織の viewer が要る。
    """
    from src.core.security import create_access_token, get_password_hash

    user = User(id=uuid4(), organization_id=test_organization.id,
                email=f"viewer-{uuid4()}@example.com",
                hashed_password=get_password_hash("password123"),
                full_name="閲覧専用ユーザー", role="viewer")
    async_db_session.add(user)
    await async_db_session.commit()
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role)}


@pytest.fixture
async def unknown_role_auth_cookies(async_db_session: AsyncSession,
                                    test_organization: Organization) -> dict:
    """役割が判定できないユーザー（role が未知の文字列）の認証Cookie"""
    from src.core.security import create_access_token, get_password_hash

    user = User(id=uuid4(), organization_id=test_organization.id,
                email=f"broken-{uuid4()}@example.com",
                hashed_password=get_password_hash("password123"),
                full_name="役割不明ユーザー", role="pending_invitation")
    async_db_session.add(user)
    await async_db_session.commit()
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role)}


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

    async def test_mlit_uses_adopted_area_rule(
        self, client: AsyncClient, auth_cookies: dict,
        async_db_session: AsyncSession, test_organization: Organization,
        test_user: User,
    ):
        """国交省様式が採用値規則（ロック優先→B→A）を通ること（2026-08-10 是正の回帰）

        旧実装は formwork_area_sfcgal の直読で、
        ①ロック部材は人間確定値でなく古いB値が出る
        ②B値を持たない部材（特殊型枠・未計算のB対象）は 0 で出る
        ＝内訳書・画面（採用値CASE）と数字が食い違う帳票だった。
        3分岐（locked / B対象のAフォールバック / A専用型）を1部材ずつ置いて
        合計 10.00 + 7.50 + 3.25 = 20.75 を合計行で確認する。
        旧実装ならこの合計は 99.0（ロック部材の古いB値だけ）になる。
        """
        import io

        from openpyxl import load_workbook

        project = Project(id=uuid4(), name="採用値規則テスト",
                          organization_id=test_organization.id,
                          created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        members = [
            # ロック＝人間確定値 10.0 が正。古いB値 99.0 を拾ったら旧バグ
            Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                   width=0.8, height=3.0, depth=0.8, pos_x=0.0, pos_y=0.0, pos_z=1.5,
                   is_locked=True, formwork_area=10.0, formwork_area_sfcgal=99.0,
                   concrete_volume=1.92),  # 合成の完了数量。0.8×0.8×3.0
            # B対象だがB値なし＝A式 7.5 へフォールバック。直読なら 0
            Member(id=uuid4(), floor_id=floor.id, type="COL", name="C2",
                   width=0.8, height=3.0, depth=0.8, pos_x=5.0, pos_y=0.0, pos_z=1.5,
                   formwork_area=7.5, formwork_area_sfcgal=None, concrete_volume=1.92),
            # A専用型（特殊型枠・HYBRID_B_TYPES 外）＝A式 3.25。直読なら 0
            Member(id=uuid4(), floor_id=floor.id, type="MIZ", name="M1",
                   width=1.0, height=1.0, depth=1.0, pos_x=10.0, pos_y=0.0, pos_z=0.5,
                   formwork_area=3.25, formwork_area_sfcgal=None, concrete_volume=1.0),
        ]
        async_db_session.add_all([project, floor, *members])
        await async_db_session.commit()

        resp = await client.get(
            f"/api/projects/{project.id}/export/mlit/summary", cookies=auth_cookies)
        assert resp.status_code == 200, resp.text

        wb = load_workbook(io.BytesIO(resp.content), data_only=True)
        ws = wb.active
        total = None
        for row in ws.iter_rows():
            if row[0].value == "合計":
                total = row[2].value  # 3列目=型枠面積(m²)
        assert total is not None, "合計行が見つからない"
        assert abs(float(total) - 20.75) < 0.005, \
            f"採用値規則を通っていない: 合計={total}（期待 20.75・旧バグなら 99.0）"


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
                  is_locked=True, formwork_area=30.0, formwork_area_sfcgal=99.0,
                  concrete_volume=3.0)  # 人が確定した合成数量。5.0×3.0×0.2
    # estimation_a: HYBRID_B対象外の形状特異型 → 積算式Aが採用される
    stair = Member(id=uuid4(), floor_id=floor.id, type="STR", name="ST1",
                   width=1.2, height=3.0, depth=1.0,
                   pos_x=10.0, pos_y=0.0, pos_z=1.5,
                   properties={"step_count": 10, "riser": 300, "tread": 100, "side_depth": 150, "landing_width": 1.2, "landing_depth": 1.5})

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

    # 帳票は保存値を読むだけになった（段階4-2）ので、先に一度だけ積算して
    # 数量と積算式Aの計算根拠を保存しておく。
    # ロック済みの W1 は書込ガードで守られ 30.0 のまま、
    # C1 は formwork_area（A値）が入るが採用は幾何B（12.0）のまま変わらない。
    await run_estimation(db, project.id)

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
        await run_estimation(async_db_session, project.id)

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
        await run_estimation(async_db_session, project.id)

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


class TestSafetyFactorIsVisibleForEverySource:
    """承認済み案件の明細は、採用系統に関係なく安全率の算式が出る（2026-08-03 段階4-3）

    なぜ要るか:
        旧実装の承認は全部材を is_locked にしていたため、承認済み案件の全行が
        locked 分岐に入り、そこでだけ「算出値 × 安全率 ＝ 確定値」が書かれていた。
        承認ロックを is_locked_by_approval に分離した結果、承認済みでも採用系統は
        geometry_b / estimation_a のまま残る。この網が無いと、明細の数量と
        根拠に書かれた算出値が食い違ったまま提出される状態に静かに戻る。
    """

    async def test_geometry_b_member_shows_safety_factor_derivation(
        self, async_db_session: AsyncSession, mixed_source_project, test_user: User,
    ):
        project, _ = mixed_source_project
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
        col = next(m for m in data["members"] if m["member_name"] == "C1")
        assert col["area_source"] == "geometry_b"
        joined = " / ".join(col["basis_lines"])
        assert "安全率 1.1" in joined, f"安全率の算式が根拠に無い: {col['basis_lines']}"
        assert f"確定値 {col['adopted_area']}" in joined

    async def test_no_safety_factor_means_no_derivation_line(
        self, async_db_session: AsyncSession, mixed_source_project,
    ):
        """安全率 1.0（未適用）のときは分解行を出さない（無い算式を書かない）"""
        project, _ = mixed_source_project
        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        for m in data["members"]:
            assert not any("安全率" in line for line in m["basis_lines"]), m


# ============================================================
# 帳票出力の読み取り専用化（2026-08-03 段階4-2）
# ============================================================


class TestExportDoesNotWriteToDatabase:
    """帳票を出しても DB が変わらないことを固定する

    何を固定する仕様か:
        旧実装の PDF / 内訳書は `EstimationService.calculate_project` を呼んでいた。
        あの関数は calculation_reasons を DELETE し、members を UPDATE し、commit する。
        つまり **元請へ提出した数字が、誰かが PDF を開き直しただけで動き得た**。
        承認済みでも数量列は書込ガードに守られるが、監査証跡（calculation_reasons）は
        毎回消えて作り直されていた＝「いつの根拠か」が出力のたびに失われていた。

        物差しは xmin（行のバージョン）。同じ値で UPDATE し直しただけでも変わるため、
        「値は同じだが書き込みは起きていた」を見逃さない。
    """

    async def test_pdf_export_changes_nothing(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
        async_db_session: AsyncSession,
    ):
        before_members = await member_state(async_db_session, project_with_member.id)
        before_reasons = await reason_counts(async_db_session, project_with_member.id)
        assert before_members, "前提: 部材が居ること"

        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/audit-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200

        assert await member_state(async_db_session, project_with_member.id) == before_members
        assert await reason_counts(async_db_session, project_with_member.id) == before_reasons

    async def test_internal_breakdown_export_changes_nothing(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
        async_db_session: AsyncSession,
    ):
        before_members = await member_state(async_db_session, project_with_member.id)
        before_reasons = await reason_counts(async_db_session, project_with_member.id)

        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/internal-breakdown",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200

        assert await member_state(async_db_session, project_with_member.id) == before_members
        assert await reason_counts(async_db_session, project_with_member.id) == before_reasons

    async def test_breakdown_preview_rows_change_nothing(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
        async_db_session: AsyncSession,
    ):
        """画面プレビュー（JSON）も同じ経路＝画面を開いただけで数量が動かない"""
        before_members = await member_state(async_db_session, project_with_member.id)
        before_reasons = await reason_counts(async_db_session, project_with_member.id)

        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/internal-breakdown/rows",
            cookies=auth_cookies,
        )
        assert resp.status_code == 200

        assert await member_state(async_db_session, project_with_member.id) == before_members
        assert await reason_counts(async_db_session, project_with_member.id) == before_reasons

    async def test_three_consecutive_exports_are_identical(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
        async_db_session: AsyncSession,
    ):
        """PDF・Excel を3回ずつ出しても DB も数量も1ミリも動かない

        1回だけの比較では「初回だけ書き換えて2回目以降は冪等」を見逃す。
        提出のたびに数字が動かないことを、実際の繰り返し出力で確かめる。
        """
        before_members = await member_state(async_db_session, project_with_member.id)
        before_reasons = await reason_counts(async_db_session, project_with_member.id)

        totals = []
        for _ in range(3):
            pdf = await client.get(
                f"/api/projects/{project_with_member.id}/export/audit-report",
                cookies=auth_cookies)
            assert pdf.status_code == 200
            xlsx = await client.get(
                f"/api/projects/{project_with_member.id}/export/internal-breakdown",
                cookies=auth_cookies)
            assert xlsx.status_code == 200
            rows = await client.get(
                f"/api/projects/{project_with_member.id}"
                f"/export/internal-breakdown/rows", cookies=auth_cookies)
            assert rows.status_code == 200
            core = next(s for s in rows.json()["sections"] if s["key"] == "core")
            totals.append(core["subtotal"])

        assert len(set(totals)) == 1, f"出力するたびに数量が動いている: {totals}"
        assert await member_state(async_db_session, project_with_member.id) == before_members
        assert await reason_counts(async_db_session, project_with_member.id) == before_reasons

    async def test_generic_export_does_not_add_calculation_history(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
        async_db_session: AsyncSession,
    ):
        """汎用出力（csv）が calculation_histories を増やさない

        `CalculationService.calculate_project_formwork` の既定は save_history=True で、
        履歴を1行 INSERT して commit する。出力しただけで履歴が増えると、
        「いつ誰が計算したか」の記録がダウンロード回数で埋まって使い物にならない。
        """
        async def history_count() -> int:
            return (await async_db_session.execute(text("""
                SELECT count(*) FROM calculation_histories
                WHERE project_id = CAST(:pid AS uuid)
            """), {"pid": str(project_with_member.id)})).scalar_one()

        before = await history_count()
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/csv", cookies=auth_cookies)
        assert resp.status_code == 200
        assert await history_count() == before


class TestUncalculatedProjectIsRefused:
    """未計算のプロジェクトは「未計算」と言って断る（黙って計算しない）

    旧実装は出力のついでに積算していた。利用者から見ると
    「いつ確定した数量なのか分からない数字」を元請へ出すことになる。
    """

    async def test_audit_report_refuses(
        self, client: AsyncClient, auth_cookies: dict, uncalculated_project: Project,
    ):
        resp = await client.get(
            f"/api/projects/{uncalculated_project.id}/export/audit-report",
            cookies=auth_cookies,
        )
        assert resp.status_code == 409
        body = resp.json()["error"]
        assert body["code"] == "PROJECT_NOT_CALCULATED"
        assert "未計算" in body["message"]

    async def test_internal_breakdown_refuses(
        self, client: AsyncClient, auth_cookies: dict, uncalculated_project: Project,
    ):
        resp = await client.get(
            f"/api/projects/{uncalculated_project.id}/export/internal-breakdown",
            cookies=auth_cookies,
        )
        assert resp.status_code == 409
        assert resp.json()["error"]["code"] == "PROJECT_NOT_CALCULATED"

    async def test_refusal_does_not_calculate_silently(
        self, client: AsyncClient, auth_cookies: dict, uncalculated_project: Project,
        async_db_session: AsyncSession,
    ):
        """断ったあとも DB は未計算のまま（＝裏で計算だけしていた、が無い）"""
        await client.get(
            f"/api/projects/{uncalculated_project.id}/export/audit-report",
            cookies=auth_cookies)

        row = (await async_db_session.execute(text("""
            SELECT count(*) FILTER (WHERE m.formwork_area IS NOT NULL) AS calculated,
                   (SELECT count(*) FROM calculation_reasons
                    WHERE project_id = CAST(:pid AS uuid)) AS reasons
            FROM members m JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = CAST(:pid AS uuid)
        """), {"pid": str(uncalculated_project.id)})).first()
        assert row.calculated == 0, "出力を断ったのに数量が書き込まれている"
        assert row.reasons == 0, "出力を断ったのに計算根拠が作られている"

    async def test_member_added_after_calculation_is_named(
        self, client: AsyncClient, auth_cookies: dict, project_with_member: Project,
        async_db_session: AsyncSession,
    ):
        """積算後に足した部材は 0 で埋めず、名指しで「未計算」と言う

        読込ハイブリッドの SQL は COALESCE(..., 0.0) で欠損を 0 に潰す。
        帳票がそれをそのまま刷ると、追加した部材が「数量ゼロの部材」に化けて
        合計だけが静かに小さくなる。
        """
        floor_id = (await async_db_session.execute(text("""
            SELECT id::text FROM floors WHERE project_id = CAST(:pid AS uuid) LIMIT 1
        """), {"pid": str(project_with_member.id)})).scalar_one()
        async_db_session.add(Member(
            id=uuid4(), floor_id=floor_id, type="COL", name="C99_あとから追加",
            width=0.5, height=3.0, depth=0.5, pos_x=1.0, pos_y=1.0, pos_z=0.0))
        await async_db_session.commit()

        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/audit-report",
            cookies=auth_cookies)
        assert resp.status_code == 409
        error = resp.json()["error"]
        assert "C99_あとから追加" in error["message"]
        assert error["details"]["missing_count"] == 1


class TestExportRolePermission:
    """出力の役割チェック（監査指摘: エクスポート経路に権限チェックが0件だった）"""

    async def test_viewer_can_export_and_quantities_do_not_change(
        self, client: AsyncClient, viewer_auth_cookies: dict,
        project_with_member: Project, async_db_session: AsyncSession,
    ):
        """閲覧専用ロールでも出力できる。そして数量は動かない

        旧実装では viewer が PDF を開くと calculate_project が走った＝
        **閲覧専用ユーザーが数量を書き換えられた**。
        """
        before_members = await member_state(async_db_session, project_with_member.id)
        before_reasons = await reason_counts(async_db_session, project_with_member.id)

        pdf = await client.get(
            f"/api/projects/{project_with_member.id}/export/audit-report",
            cookies=viewer_auth_cookies)
        assert pdf.status_code == 200, pdf.text
        xlsx = await client.get(
            f"/api/projects/{project_with_member.id}/export/internal-breakdown",
            cookies=viewer_auth_cookies)
        assert xlsx.status_code == 200

        assert await member_state(async_db_session, project_with_member.id) == before_members
        assert await reason_counts(async_db_session, project_with_member.id) == before_reasons

    async def test_unknown_role_is_refused(
        self, client: AsyncClient, unknown_role_auth_cookies: dict,
        project_with_member: Project,
    ):
        """役割が判定できないユーザーは出力できない（fail closed）"""
        resp = await client.get(
            f"/api/projects/{project_with_member.id}/export/audit-report",
            cookies=unknown_role_auth_cookies)
        assert resp.status_code == 403


class TestReadOnlyPathMatchesAdoptionRule:
    """読み取り専用経路の採用値が、計測の物差し（quantity_snapshot）と1円もずれない

    採用値の確定規則は calculation_service.py / scripts/quantity_snapshot.py /
    本経路の3箇所に同じ CASE が写経されている。片方だけ直すと
    「API の合計と提出帳票の合計が違う」が即座に起きるので、ここで縛る。
    """

    async def test_adopted_values_equal_snapshot_tool(
        self, async_db_session: AsyncSession, mixed_source_project,
    ):
        from scripts.quantity_snapshot import fetch_quantities, total_adopted_area
        from src.services.quantity_read_service import QuantityReadService

        project, _ = mixed_source_project
        snapshot = {r.member_id: r for r in
                    await fetch_quantities(async_db_session, project.id)}
        report = await QuantityReadService.read_project_quantities(
            async_db_session, project.id)

        assert len(report["results"]) == len(snapshot)
        for r in report["results"]:
            ref = snapshot[r["member_id"]]
            assert r["adopted_area"] == ref.adopted_area, ref.name
            assert r["area_source"] == ref.area_source, ref.name

        assert report["summary"]["total_formwork"] == total_adopted_area(
            list(snapshot.values()))

    async def test_summary_equals_calculate_project(
        self, async_db_session: AsyncSession, mixed_source_project,
    ):
        """読み取り専用経路の summary が、計算実行の summary と丸ごと一致する

        帳票が使うのは summary の全ブロック（区分別・部位別×階・特殊型枠・補助項目・
        金物手間・合計）で、金額はここから出る。1ブロックでも別値になれば
        「画面は合っているのに提出Excelだけ違う」が起きる。
        """
        from src.services.quantity_read_service import QuantityReadService

        project, _ = mixed_source_project
        computed = await run_estimation(async_db_session, project.id)
        stored = await QuantityReadService.read_project_quantities(
            async_db_session, project.id)

        assert stored["summary"] == computed["summary"]
        assert [
            (r["member_id"], r["adopted_area"], r["area_source"],
             r["net_area"], r["gross_area"], r["deduction"], r["has_error"])
            for r in stored["results"]
        ] == [
            (r["member_id"], r["adopted_area"], r["area_source"],
             r["net_area"], r["gross_area"], r["deduction"], r["has_error"])
            for r in computed["results"]
        ]


class TestApprovedProjectReportsFrozenQuantity:
    """承認済み案件は、採用系統に関係なく**凍結された数量**が帳票に出る

    何を固定する仕様か:
        安全率は保存値方式（承認時に formwork_area と formwork_area_sfcgal の
        両方へ乗算済み・段階4-3）。旧経路は estimation_a 系統だけ
        **その場で計算し直した安全率適用前の値**を明細に出していたため、
        階段・特殊型枠などが提出帳票でだけ安全率の分（例 1.1 倍）過小になっていた。
    """

    async def test_estimation_a_member_includes_safety_factor(
        self, async_db_session: AsyncSession, mixed_source_project, test_user: User,
    ):
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

        project, _ = mixed_source_project
        before = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        stair_before = next(m for m in before["members"] if m["member_name"] == "ST1")
        assert stair_before["area_source"] == "estimation_a"
        assert stair_before["adopted_area"] > 0, "前提: 積算式A採用の部材に数量があること"

        # 承認と同じ処理（元値の退避 → 安全率の乗算 → 承認ロック）
        await SpatialCalculationServiceV2.apply_approval_lock(
            async_db_session, project.id, 1.1)
        project.settings = {
            **(project.settings or {}),
            "status": "approved", "safety_factor": 1.1,
            "approved_by": str(test_user.id),
            "approved_at": datetime.utcnow().isoformat(),
        }
        await async_db_session.commit()

        after = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        stair_after = next(m for m in after["members"] if m["member_name"] == "ST1")

        assert stair_after["adopted_area"] == jis_round(
            stair_before["adopted_area"] * 1.1, 2), (
            "承認で凍結された数量（安全率適用後）が帳票に出ていない"
        )
        # 表紙と明細も承認後の値で閉じたまま
        assert after["detail_total"] == after["cover_total"]
        joined = " / ".join(stair_after["basis_lines"])
        assert "安全率 1.1" in joined
