"""案件削除に耐える監査証跡（org_audit_logs・2026-08-06 S6）

operation_logs は projects への ON DELETE CASCADE で案件ごと消える（設計どおり）。
その結果「誰がいつどの案件を消したか」はどこにも残らなかった
（2026-08-06 実案件投入で、旧案件の削除操作者を demo アカウント以上に
特定できなかった実測が起点）。

固定する仕様:
- 案件削除（DELETE /api/projects/{id}）が org_audit_logs へ PROJECT_DELETE を1件追記する
  （操作者・案件名・消えた内容の件数サマリ・部材一覧つき）
- 案件と operation_logs が CASCADE で消えた後も org_audit_logs の行は残る
  （project_id に FK を張らないことがこのテーブルの存在理由）
- 閲覧 API（GET /api/audit/organizations/audit-events）は admin 以上・自組織のみ
- 記録の挿入に失敗したら削除ごと巻き戻る（記録の無い削除を DB に残さない）
"""
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import bindparam, select, text
from sqlalchemy.dialects.postgresql import JSONB

from src.db.models import (
    Floor,
    Grid,
    Member,
    OperationLog,
    OrgAuditLog,
    Project,
)
from src.services import operation_log_service


async def _seed_project(db, org, user, *, name=None):
    """最小の案件（階1・部材1・通り芯1・操作ログ1）を作り ID を返す

    操作ログを1件入れておくのは「案件削除で operation_logs は消えるが
    org_audit_logs は残る」の対比を実測するため。
    """
    project = Project(id=uuid4(), organization_id=org.id,
                      name=name or f"削除監査_{uuid4().hex[:6]}",
                      created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    member = Member(
        id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
        pos_x=1.5, pos_y=0.0, pos_z=1.25,
        width=3.0, height=2.5, depth=0.2,
        formwork_area=15.0, formwork_area_sfcgal=14.5,
    )
    grid = Grid(id=uuid4(), floor_id=floor.id, axis_type="X",
                label="X1", coordinate=0.0)
    db.add_all([project, floor, member, grid])
    await db.commit()
    # OperationLog は Project と relationship を持たず、同一 flush に混ぜると
    # INSERT 順が保証されない（FK違反を実測）ため案件確定後に入れる
    op_log = OperationLog(
        id=uuid4(), user_id=user.id, project_id=project.id,
        action_type="UPDATE", target_table="members", target_id=member.id,
    )
    db.add(op_log)
    await db.commit()
    return project.id


async def _org_audit_rows(db, org_id):
    db.expire_all()
    return (await db.execute(
        select(OrgAuditLog)
        .where(OrgAuditLog.organization_id == org_id)
        .order_by(OrgAuditLog.seq)
    )).scalars().all()


class TestProjectDeleteRecordsAudit:
    """削除で記録される"""

    async def test_delete_writes_project_delete_event(
        self, client: AsyncClient, async_db_session, test_organization,
        test_user, auth_cookies,
    ):
        """削除すると PROJECT_DELETE が操作者・案件名・件数サマリつきで残る"""
        org_id, user_id = test_organization.id, test_user.id
        project_id = await _seed_project(
            async_db_session, test_organization, test_user, name="削除される案件")

        response = await client.delete(
            f"/api/projects/{project_id}", cookies=auth_cookies)
        assert response.status_code == 200

        rows = await _org_audit_rows(async_db_session, org_id)
        assert len(rows) == 1
        log = rows[0]
        assert log.action_type == "PROJECT_DELETE"
        assert log.user_id == user_id
        assert log.project_id == project_id
        assert log.project_name == "削除される案件"

        counts = log.detail["counts"]
        assert counts["floors"] == 1
        assert counts["members"] == 1
        assert counts["grids"] == 1
        assert counts["operation_logs"] == 1
        # 消えた案件の作成者・作成日も残る
        assert log.detail["project_created_by"] == str(user_id)
        assert log.detail["project_created_at"] is not None
        # 部材5,000件以下なので一覧つき（保存値をそのまま写す）
        assert log.detail["members_omitted"] is False
        assert log.detail["members"] == [{
            "floor": "1F", "name": "W1", "type": "WAL",
            "area_a": 15.0, "area_b": 14.5,
        }]

    async def test_audit_survives_cascade(
        self, client: AsyncClient, async_db_session, test_organization,
        test_user, auth_cookies,
    ):
        """案件・operation_logs が CASCADE で消えた後も org_audit_logs は残る"""
        org_id = test_organization.id
        project_id = await _seed_project(
            async_db_session, test_organization, test_user)

        response = await client.delete(
            f"/api/projects/{project_id}", cookies=auth_cookies)
        assert response.status_code == 200

        async_db_session.expire_all()
        # 案件は消えている
        assert (await async_db_session.execute(
            select(Project).where(Project.id == project_id)
        )).scalar_one_or_none() is None
        # 人手修正の記録も CASCADE で消えている（設計どおり）
        assert (await async_db_session.execute(
            select(OperationLog).where(OperationLog.project_id == project_id)
        )).scalars().all() == []
        # それでも削除の証跡だけは残る（project_id は FK なしの生値）
        rows = await _org_audit_rows(async_db_session, org_id)
        assert len(rows) == 1
        assert rows[0].project_id == project_id


class TestOrgAuditEventsApi:
    """閲覧 API（admin 限定・org-scoped）"""

    async def test_org_isolation(
        self, client: AsyncClient, async_db_session,
        test_organization, test_user, auth_cookies,
        other_organization, other_user, other_auth_cookies,
    ):
        """他組織の削除記録は見えない（テナント境界）"""
        project_id = await _seed_project(
            async_db_session, test_organization, test_user, name="自組織の案件")
        assert (await client.delete(
            f"/api/projects/{project_id}", cookies=auth_cookies
        )).status_code == 200

        # 自組織の admin（owner）には見える
        mine = await client.get(
            "/api/audit/organizations/audit-events", cookies=auth_cookies)
        assert mine.status_code == 200
        assert mine.json()["total"] == 1
        event = mine.json()["events"][0]
        assert event["action_type"] == "PROJECT_DELETE"
        assert event["project_name"] == "自組織の案件"
        assert event["user_email"] == test_user.email

        # 他組織の admin には1件も見えない
        other = await client.get(
            "/api/audit/organizations/audit-events", cookies=other_auth_cookies)
        assert other.status_code == 200
        assert other.json()["total"] == 0
        assert other.json()["events"] == []

    async def test_requires_admin(
        self, client: AsyncClient, test_member_user, member_auth_cookies,
    ):
        """member ロールは閲覧できない（admin 以上）"""
        response = await client.get(
            "/api/audit/organizations/audit-events", cookies=member_auth_cookies)
        assert response.status_code == 403


class TestInsertFailureRollsBackDelete:
    """記録できなければ削除ごと巻き戻す（log_operations と同じ契約）"""

    async def test_insert_failure_rolls_back_delete(
        self, client: AsyncClient, async_db_session, test_organization,
        test_user, auth_cookies, monkeypatch,
    ):
        """INSERT が失敗したら 500 を返し、案件は消えていない"""
        org_id = test_organization.id
        project_id = await _seed_project(
            async_db_session, test_organization, test_user)

        # 実在しないテーブルへの INSERT に差し替えて実 DB エラーを起こす
        # （バインド列は本物と同じ＝失敗するのは実行時だけ）
        broken_sql = text("""
            INSERT INTO org_audit_logs_broken
            (organization_id, user_id, action_type, project_id, project_name, detail)
            VALUES
            (:organization_id, :user_id, :action_type, :project_id,
             :project_name, :detail)
        """).bindparams(bindparam("detail", type_=JSONB))
        monkeypatch.setattr(operation_log_service, "_ORG_INSERT_SQL", broken_sql)

        response = await client.delete(
            f"/api/projects/{project_id}", cookies=auth_cookies)
        assert response.status_code == 500
        # 統一エラーフォーマット（core/error_handlers.http_exception_handler）
        assert "記録できなかった" in response.json()["error"]["message"]

        # 削除は巻き戻っている（記録の無い削除を DB に残さない）
        async_db_session.expire_all()
        assert (await async_db_session.execute(
            select(Project).where(Project.id == project_id)
        )).scalar_one_or_none() is not None
        # もちろん証跡も入っていない
        assert await _org_audit_rows(async_db_session, org_id) == []
