"""拾いの基準（設計図/施工図）と現場紐付けの回帰テスト（2026-08-10 P0）

固定する仕様（docs/proposals/2026-08-10-dual-quantity-basis.md）:
- 案件は作成時に拾いの基準を宣言する。既定は 'design'（設計図＝構造寸法＝組向け）
- 基準はラベル＝宣言であって計算入力ではない（変更しても要再計算は立てない）。
  ただし出力物の意味が変わるため、変更は監査ログ（SETTINGS_UPDATE）に残す
- 現場の対の紐付け（related_project_id）は同一組織内に限る（他社案件への紐付け＝
  情報漏えいの入口を作らない）。自己参照は拒否
- 帳票（国交省様式）のヘッダに「数量の基準」を必ず刷る＝出し先の取り違え防止
"""
import io
from uuid import uuid4

from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Floor, Member, Organization, Project, User


async def _audit_entries(db: AsyncSession, project_id) -> list:
    rows = (await db.execute(text("""
        SELECT action_type, old_value, new_value FROM operation_logs
        WHERE project_id = CAST(:pid AS uuid)
        ORDER BY created_at DESC
    """), {"pid": str(project_id)})).all()
    return rows


class TestQuantityBasisCreate:
    async def test_default_is_design(self, client: AsyncClient, auth_cookies: dict):
        """基準を指定しない作成は設計図（既存の呼び出し元を壊さない後方互換でもある）"""
        resp = await client.post("/api/projects", cookies=auth_cookies,
                                 json={"name": "基準未指定の現場"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["quantity_basis"] == "design"
        assert resp.json()["related_project_id"] is None

    async def test_create_with_shop_basis(self, client: AsyncClient, auth_cookies: dict):
        """施工図拾いを宣言して作成できる"""
        resp = await client.post("/api/projects", cookies=auth_cookies,
                                 json={"name": "施工図の現場", "quantity_basis": "shop"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["quantity_basis"] == "shop"

    async def test_invalid_basis_rejected(self, client: AsyncClient, auth_cookies: dict):
        """語彙外の基準は 422（黙って design に落とさない）"""
        resp = await client.post("/api/projects", cookies=auth_cookies,
                                 json={"name": "不正な基準", "quantity_basis": "actual"})
        assert resp.status_code == 422

    async def test_existing_rows_backfilled_design(self, async_db_session: AsyncSession,
                                                   test_organization: Organization,
                                                   test_user: User):
        """ORM で基準を渡さず INSERT しても DB 既定で design が入る
        （migration の server_default＝既存案件の全件バックフィルと同じ機構）"""
        project = Project(id=uuid4(), name="既定確認", organization_id=test_organization.id,
                          created_by=test_user.id)
        async_db_session.add(project)
        await async_db_session.commit()
        basis = (await async_db_session.execute(
            text("SELECT quantity_basis FROM projects WHERE id = :pid"),
            {"pid": str(project.id)})).scalar()
        assert basis == "design"


class TestQuantityBasisUpdate:
    async def test_change_is_audited_but_not_stale(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session: AsyncSession):
        """基準の訂正は監査ログに残る。要再計算は立てない（数量計算の入力ではない）"""
        created = await client.post("/api/projects", cookies=auth_cookies,
                                    json={"name": "訂正テスト"})
        pid = created.json()["id"]

        resp = await client.put(f"/api/projects/{pid}", cookies=auth_cookies,
                                json={"quantity_basis": "shop"})
        assert resp.status_code == 200, resp.text
        assert resp.json()["quantity_basis"] == "shop"
        # 宣言の変更で数量は変わらない＝要再計算バッジを出さない
        assert resp.json()["calculation_stale_at"] is None

        entries = await _audit_entries(async_db_session, pid)
        basis_logs = [e for e in entries if e[0] == "SETTINGS_UPDATE"
                      and "quantity_basis" in str(e[2])]
        assert basis_logs, f"基準の変更が監査ログに無い: {entries}"

    async def test_same_value_not_audited(self, client: AsyncClient, auth_cookies: dict,
                                          async_db_session: AsyncSession):
        """同じ値での保存し直しはログを汚さない"""
        created = await client.post("/api/projects", cookies=auth_cookies,
                                    json={"name": "同値保存"})
        pid = created.json()["id"]
        await client.put(f"/api/projects/{pid}", cookies=auth_cookies,
                         json={"quantity_basis": "design"})
        entries = await _audit_entries(async_db_session, pid)
        assert not [e for e in entries if "quantity_basis" in str(e[2])]


class TestRelatedProject:
    async def test_link_and_unlink_same_org(self, client: AsyncClient, auth_cookies: dict,
                                            async_db_session: AsyncSession):
        """同一組織の案件は対にでき、None で解除できる。変更は監査ログに残る"""
        a = (await client.post("/api/projects", cookies=auth_cookies,
                               json={"name": "設計図案件"})).json()
        b = (await client.post("/api/projects", cookies=auth_cookies,
                               json={"name": "施工図案件",
                                     "quantity_basis": "shop"})).json()

        resp = await client.put(f"/api/projects/{a['id']}", cookies=auth_cookies,
                                json={"related_project_id": b["id"]})
        assert resp.status_code == 200, resp.text
        assert resp.json()["related_project_id"] == b["id"]

        # None で解除（「未指定」とは区別される）
        resp = await client.put(f"/api/projects/{a['id']}", cookies=auth_cookies,
                                json={"related_project_id": None})
        assert resp.status_code == 200
        assert resp.json()["related_project_id"] is None

        # 張り・外しの両方が監査ログに残る（2026-08-10 敵対レビュー是正:
        # 基準は記録されるのに紐付けは無記録だった）
        entries = await _audit_entries(async_db_session, a["id"])
        link_logs = [e for e in entries if e[0] == "SETTINGS_UPDATE"
                     and "related_project_id" in str(e[2])]
        assert len(link_logs) >= 2, f"紐付けの変更が監査ログに無い: {entries}"

    async def test_unrelated_update_keeps_link(self, client: AsyncClient, auth_cookies: dict):
        """related_project_id を送らない更新は紐付けを消さない"""
        a = (await client.post("/api/projects", cookies=auth_cookies,
                               json={"name": "紐付け維持A"})).json()
        b = (await client.post("/api/projects", cookies=auth_cookies,
                               json={"name": "紐付け維持B"})).json()
        await client.put(f"/api/projects/{a['id']}", cookies=auth_cookies,
                         json={"related_project_id": b["id"]})
        resp = await client.put(f"/api/projects/{a['id']}", cookies=auth_cookies,
                                json={"name": "紐付け維持A改"})
        assert resp.json()["related_project_id"] == b["id"]

    async def test_self_link_rejected(self, client: AsyncClient, auth_cookies: dict):
        """自分自身を対にはできない"""
        a = (await client.post("/api/projects", cookies=auth_cookies,
                               json={"name": "自己参照"})).json()
        resp = await client.put(f"/api/projects/{a['id']}", cookies=auth_cookies,
                                json={"related_project_id": a["id"]})
        assert resp.status_code == 400

    async def test_partner_deletion_leaves_trace_in_delete_detail(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session: AsyncSession):
        """対案件を削除すると、参照元の紐付けは SET NULL で外れる（設計どおり）。

        その変更自体は承認済みガードも監査ログも通らないため、唯一書ける場所である
        **削除証跡（org_audit_logs.detail.related_from）に参照元を名指しで残す**
        （2026-08-10 敵対レビュー是正）。これが無いと「Aの対はいつ・なぜ消えたか」を
        後から辿る手段がゼロになる。
        """
        a = (await client.post("/api/projects", cookies=auth_cookies,
                               json={"name": "対の参照元A"})).json()
        b = (await client.post("/api/projects", cookies=auth_cookies,
                               json={"name": "削除される対B",
                                     "quantity_basis": "shop"})).json()
        await client.put(f"/api/projects/{a['id']}", cookies=auth_cookies,
                         json={"related_project_id": b["id"]})

        resp = await client.delete(f"/api/projects/{b['id']}", cookies=auth_cookies)
        assert resp.status_code in (200, 204), resp.text

        # A の紐付けは DB レベルで外れている
        rid = (await async_db_session.execute(text(
            "SELECT related_project_id FROM projects WHERE id = CAST(:pid AS uuid)"
        ), {"pid": a["id"]})).scalar()
        assert rid is None, "SET NULL が効いていない"

        # 削除証跡に参照元Aが名指しで残っている（project_id 列で B の削除行を引く）
        row = (await async_db_session.execute(text("""
            SELECT detail FROM org_audit_logs
            WHERE action_type = 'PROJECT_DELETE'
              AND project_id = CAST(:pid AS uuid)
            ORDER BY created_at DESC LIMIT 1
        """), {"pid": b["id"]})).first()
        assert row is not None, "削除証跡が無い"
        related_from = (row[0] or {}).get("related_from") or []
        assert any(r.get("id") == a["id"] for r in related_from), \
            f"削除証跡に参照元Aが無い: {related_from}"

    async def test_cross_org_link_blocked(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session: AsyncSession, other_organization: Organization,
            other_user: User):
        """他組織の案件への紐付けは 404（存在の有無も漏らさない）"""
        theirs = Project(id=uuid4(), name="他社の現場",
                         organization_id=other_organization.id,
                         created_by=other_user.id)
        async_db_session.add(theirs)
        await async_db_session.commit()

        mine = (await client.post("/api/projects", cookies=auth_cookies,
                                  json={"name": "自社の現場"})).json()
        resp = await client.put(f"/api/projects/{mine['id']}", cookies=auth_cookies,
                                json={"related_project_id": str(theirs.id)})
        assert resp.status_code == 404


class TestBasisOnExports:
    async def _seed_with_member(self, db, org, user, basis):
        project = Project(id=uuid4(), name=f"帳票基準テスト_{basis}",
                          organization_id=org.id, created_by=user.id,
                          quantity_basis=basis)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        member = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                        width=0.8, height=3.0, depth=0.8,
                        pos_x=0.0, pos_y=0.0, pos_z=1.5, formwork_area=9.6,
                        concrete_volume=1.92)  # 完了済み合成数量。0.8×0.8×3.0
        db.add_all([project, floor, member])
        await db.commit()
        return project

    async def test_mlit_sheets_show_basis(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session: AsyncSession, test_organization: Organization,
            test_user: User):
        """国交省様式の3帳票すべてのヘッダに「数量の基準」が刷られる。

        帳票は組（元請）へ渡る紙そのもの。設計図ベースの数字か施工図ベースの数字かを
        紙の側が言わないと、受け取った側は取り違えても気づけない。
        """
        for basis, expected in (("design", "設計図（構造寸法）ベース"),
                                ("shop", "施工図ベース")):
            project = await self._seed_with_member(
                async_db_session, test_organization, test_user, basis)
            for report_type in ("summary", "detail", "floor"):
                resp = await client.get(
                    f"/api/projects/{project.id}/export/mlit/{report_type}",
                    cookies=auth_cookies)
                assert resp.status_code == 200, f"{basis}/{report_type}: {resp.text}"
                ws = load_workbook(io.BytesIO(resp.content), data_only=True).active
                header_cells = [str(c.value) for row in ws.iter_rows(max_row=4)
                                for c in row if c.value]
                joined = " / ".join(header_cells)
                assert f"数量の基準: {expected}" in joined, \
                    f"{basis}/{report_type} のヘッダに基準が無い: {joined}"

    async def test_breakdown_and_audit_report_show_basis(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session: AsyncSession, test_organization: Organization,
            test_user: User):
        """内訳書ヘッダと根拠書PDFの内容データにも基準が入る。

        根拠書はPDF（バイナリで検証不能）のため、既存の設計どおり
        build_report_data の戻り値で内容を固定する。
        """
        from src.services.audit_report_service import AuditReportService

        project = await self._seed_with_member(
            async_db_session, test_organization, test_user, "shop")

        # 内訳書（Excel）: タイトルへ基準を併記（檀社長フォーマットの行構成は
        # 契約のため独立行にしない。SUMMARY_ROW の註を参照）
        resp = await client.get(
            f"/api/projects/{project.id}/export/internal-breakdown",
            cookies=auth_cookies)
        assert resp.status_code == 200, resp.text
        ws = load_workbook(io.BytesIO(resp.content), data_only=True).active
        title = str(ws.cell(row=1, column=1).value)
        assert title == "型枠工事 内訳書【施工図ベース】", \
            f"内訳書タイトルに基準が無い: {title}"

        # 根拠書PDF: 内容決定データに基準ラベル
        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        assert data["quantity_basis_label"] == "施工図ベース"
