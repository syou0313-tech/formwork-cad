"""
プロジェクトAPI テスト + IDOR防止テスト
"""
from uuid import uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Organization, Project, User


class TestProjectList:
    """プロジェクト一覧テスト"""

    async def test_list_projects_authenticated(
        self, client: AsyncClient, test_user: User, auth_cookies: dict
    ):
        """認証済みで一覧取得"""
        response = await client.get(
            "/api/projects",
            cookies=auth_cookies
        )

        assert response.status_code == 200
        data = response.json()
        assert "projects" in data
        assert "total" in data

    async def test_list_projects_unauthenticated(self, client: AsyncClient):
        """未認証でアクセス拒否"""
        response = await client.get("/api/projects")

        assert response.status_code == 401


class TestProjectCreate:
    """プロジェクト作成テスト"""

    async def test_create_project_success(
        self, client: AsyncClient, test_user: User, auth_cookies: dict
    ):
        """正常にプロジェクト作成"""
        response = await client.post(
            "/api/projects",
            cookies=auth_cookies,
            json={
                "name": "テストプロジェクト",
                "description": "テスト用",
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert data["name"] == "テストプロジェクト"
        assert "id" in data
        assert len(data["floors"]) == 1  # デフォルト階

    async def test_create_project_unauthenticated(self, client: AsyncClient):
        """未認証で作成拒否"""
        response = await client.post(
            "/api/projects",
            json={"name": "テスト", "description": ""}
        )

        assert response.status_code == 401


class TestIDORProtection:
    """IDOR防止テスト (他組織データへのアクセス遮断)"""

    @pytest.fixture
    async def other_project(
        self,
        async_db_session: AsyncSession,
        other_organization: Organization,
        other_user: User,
    ) -> Project:
        """別組織のプロジェクト"""
        project = Project(
            id=uuid4(),
            name="他社プロジェクト",
            description="IDOR テスト用",
            organization_id=other_organization.id,
            created_by=other_user.id,
        )
        async_db_session.add(project)
        await async_db_session.commit()
        await async_db_session.refresh(project)
        return project

    async def test_cannot_access_other_org_project(
        self,
        client: AsyncClient,
        auth_cookies: dict,  # 自組織ユーザーの認証
        other_project: Project,  # 他組織のプロジェクト
    ):
        """他組織のプロジェクトにアクセスできない"""
        response = await client.get(
            f"/api/projects/{other_project.id}",
            cookies=auth_cookies
        )

        # IDOR対策により404を返すべき (403ではなく404で存在自体を隠す)
        assert response.status_code == 404

    async def test_cannot_delete_other_org_project(
        self,
        client: AsyncClient,
        auth_cookies: dict,
        other_project: Project,
    ):
        """他組織のプロジェクトを削除できない"""
        response = await client.delete(
            f"/api/projects/{other_project.id}",
            cookies=auth_cookies
        )

        assert response.status_code == 404

    async def test_list_only_shows_own_org_projects(
        self,
        client: AsyncClient,
        async_db_session: AsyncSession,
        test_user: User,
        test_organization: Organization,
        auth_cookies: dict,
        other_project: Project,  # 他組織のプロジェクト（一覧に出てはいけない）
    ):
        """一覧には自組織のプロジェクトのみ表示"""
        # 自組織のプロジェクトを作成
        own_project = Project(
            id=uuid4(),
            name="自社プロジェクト",
            organization_id=test_organization.id,
            created_by=test_user.id,
        )
        async_db_session.add(own_project)
        await async_db_session.commit()

        response = await client.get(
            "/api/projects",
            cookies=auth_cookies
        )

        assert response.status_code == 200
        data = response.json()

        # 自組織のプロジェクトのみ含まれる
        project_ids = [p["id"] for p in data["projects"]]
        assert str(own_project.id) in project_ids
        assert str(other_project.id) not in project_ids


class TestPermissions:
    """権限テスト"""

    async def test_viewer_cannot_create_project(
        self,
        client: AsyncClient,
        async_db_session: AsyncSession,
        test_organization: Organization,
    ):
        """viewerはプロジェクト作成不可"""
        from src.core.security import create_access_token, get_password_hash

        # viewer ユーザー作成
        viewer = User(
            id=uuid4(),
            organization_id=test_organization.id,
            email="viewer@test.com",
            hashed_password=get_password_hash("password123"),
            role="viewer",
        )
        async_db_session.add(viewer)
        await async_db_session.commit()

        viewer_token = create_access_token(
            user_id=viewer.id,
            organization_id=viewer.organization_id,
            role=viewer.role,
        )

        response = await client.post(
            "/api/projects",
            cookies={"access_token": viewer_token},
            json={"name": "テスト", "description": ""}
        )

        assert response.status_code == 403

    async def test_viewer_cannot_update_project(
        self,
        client: AsyncClient,
        async_db_session: AsyncSession,
        test_organization: Organization,
        test_user: User,
        auth_cookies: dict,
    ):
        """viewerはプロジェクト更新不可（2026-08-10 敵対レビュー是正の回帰）

        作成・削除・承認には権限チェックが元からあるのに更新だけ無く、
        閲覧専用ユーザーが名前・案件設定・
        拾いの基準を書き換えられる状態だった。
        """
        from src.core.security import create_access_token, get_password_hash

        created = await client.post("/api/projects", cookies=auth_cookies,
                                    json={"name": "viewer更新テスト"})
        pid = created.json()["id"]

        viewer = User(
            id=uuid4(),
            organization_id=test_organization.id,
            email="viewer_update@test.com",
            hashed_password=get_password_hash("password123"),
            role="viewer",
        )
        async_db_session.add(viewer)
        await async_db_session.commit()
        viewer_token = create_access_token(
            user_id=viewer.id,
            organization_id=viewer.organization_id,
            role=viewer.role,
        )

        response = await client.put(
            f"/api/projects/{pid}",
            cookies={"access_token": viewer_token},
            json={"quantity_basis": "shop",
                  "settings": {"edge_face_policy": "exclude"}},
        )
        assert response.status_code == 403

        # 書き換わっていないこと（拒否の実効性）
        current = (await client.get(f"/api/projects/{pid}",
                                    cookies=auth_cookies)).json()
        assert current["quantity_basis"] == "design"
        assert (current.get("settings") or {}).get("edge_face_policy") is None


# =============================================================================
# 確定（承認）の不変性 — 2026-08-03 段階4-1 / 4-3 / 4-4
# =============================================================================
#
# 何を固定する仕様か:
#     「承認したら数量は1 m² も動かない」「取り消したら承認前の値に完全一致で戻る」。
#     ゼネコンへ提出した数字が後から黙って変わらないことが、この製品が成立する前提。
#     着手時の実測（grep -rn approved src/api/*.py）では承認済み判定が承認API自身に
#     しか無く、承認後に部材を1本足せば総数量が増える状態だった。

import asyncio  # noqa: E402

from fastapi.routing import APIRoute  # noqa: E402
from sqlalchemy import text  # noqa: E402

from src.api.deps import PROJECT_EDITABLE_GUARDS  # noqa: E402
from src.db.models import Floor, Member  # noqa: E402
from src.main import app  # noqa: E402


async def _seed_approvable_project(
    db: AsyncSession, org: Organization, user: User,
) -> tuple[Project, Floor, list[Member]]:
    """承認の往復（承認→取消）を検証できる最小構成の案件

    採用値の出所が2系統（geometry_b / estimation_a）混ざるように作る。
    1系統だけだと「片方の面積列にしか安全率が掛かっていない」欠陥を検出できない。
    """
    project = Project(id=uuid4(), name="承認不変性テスト案件",
                      organization_id=org.id, created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    # geometry_b: HYBRID_B型 かつ sfcgal あり → 採用値は formwork_area_sfcgal
    col = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                 width=0.9, height=3.5, depth=1.0, pos_x=0.0, pos_y=0.0, pos_z=1.75,
                 formwork_area=11.11, formwork_area_sfcgal=12.34, concrete_volume=3.15)
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
                  width=5.0, height=3.0, depth=0.2, pos_x=5.0, pos_y=3.0, pos_z=1.5,
                  formwork_area=29.97, formwork_area_sfcgal=30.03, concrete_volume=3.0)
    # estimation_a: HYBRID_B対象外 → 採用値は formwork_area
    stair = Member(id=uuid4(), floor_id=floor.id, type="STR", name="ST1",
                   width=1.2, height=3.0, depth=1.0, pos_x=10.0, pos_y=0.0, pos_z=1.5,
                   properties={"step_count": 10, "riser": 300, "tread": 100, "side_depth": 150, "landing_width": 1.2, "landing_depth": 1.5},
                   formwork_area=7.77, formwork_area_sfcgal=None, concrete_volume=3.6)
    db.add_all([project, floor, col, wall, stair])
    await db.commit()
    # 柱 C1 は下に何も無い合成の柱。最下階の柱の見張りの問い（2026-11-14）は承認の往復の主題でないので、柱は階の床から
    # 数える設定にして問いを出さない（承認の確かめが「計算の版の無い保存値」だけになる形を保つ）。ORM に値を覚えさせない
    # よう SQL で書く（試験の中で設定を SQL で書き替える試験があり、覚えた古い値が API に見える）
    await db.execute(text("UPDATE projects SET settings = CAST(:s AS jsonb) WHERE id = :p"),
                     {"s": '{"lowest_column_bottom": "floor"}', "p": str(project.id)})
    await db.commit()
    return project, floor, [col, wall, stair]


async def _quantities(db: AsyncSession, project_id) -> dict:
    """部材別の保存値（採用値の材料）を素の float のまま取る

    丸めてから比べると、往復で 0.005 ずれても緑になる。
    「完全一致」を検証したいので丸めない。
    """
    rows = (await db.execute(text("""
        SELECT m.id::text AS id, m.name, m.formwork_area, m.formwork_area_sfcgal,
               COALESCE(m.is_locked, false) AS is_locked,
               COALESCE(m.is_locked_by_approval, false) AS is_locked_by_approval
        FROM members m JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :pid ORDER BY m.name
    """), {"pid": str(project_id)})).fetchall()
    return {r.name: r for r in rows}


async def _approval_payload(client, project_id, cookies, safety_factor, **extra):
    """形状版を持たない保存値fixtureは、現在の数量を明示採用して往復契約を調べる。"""
    response = await client.get(f"/api/projects/{project_id}/calculation-scope", cookies=cookies)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["summary"]["blockers"] == 0, report
    assert {issue["code"] for issue in report["issues"]} <= {"UNVERSIONED_GEOMETRY"}, report
    result = {"safety_factor": safety_factor, "scope_fingerprint": report["fingerprint"], **extra}
    if report["summary"]["requires_scope_review"]:
        result["scope_review"] = {"fingerprint": report["fingerprint"], "reason":
            "合成の保存数量であり計算版と形状は未記録。C1のB12.34㎡、W1のB30.03㎡を"
            "係数・取消・凍結の検証用数量として明示採用。実形状の数量精度はこのfixtureの保証対象外"}
    return result


class TestApprovedProjectIsReadOnly:
    """4-1: 承認済みプロジェクトへの書き込みを共通の依存で拒否する"""

    async def test_add_member_to_approved_project_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """承認済みで部材追加 → 409（総数量が増えない）"""
        project, floor, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        approve = await client.post(f"/api/projects/{project.id}/approve",
                                    cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.0))
        assert approve.status_code == 200, approve.text

        before = await _quantities(async_db_session, project.id)
        resp = await client.post(
            f"/api/floors/{floor.id}/members", cookies=auth_cookies,
            json={"type": "COL", "name": "C999", "width": 0.9, "height": 3.5,
                  "depth": 1.0, "pos_x": 20.0, "pos_y": 20.0, "pos_z": 1.75},
        )
        assert resp.status_code == 409, resp.text
        # 拒否の理由が人に届くこと（「追加に失敗しました」だけでは直しようがない）。
        # 応答形式は src/core/error_handlers.http_exception_handler の統一フォーマット
        assert "承認" in resp.json()["error"]["message"]

        after = await _quantities(async_db_session, project.id)
        assert set(after) == set(before), "承認済み案件に部材が増えた"

    async def test_bulk_create_and_bulk_update_are_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """一括追加・一括更新も同じ依存で止まる（個別ルートだけ塞いでも意味がない）"""
        project, floor, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        await client.post(f"/api/projects/{project.id}/approve",
                          cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.0))

        bulk_add = await client.post(
            f"/api/floors/{floor.id}/members/bulk", cookies=auth_cookies,
            json=[{"type": "COL", "name": "C998", "width": 0.9, "height": 3.5,
                   "depth": 1.0, "pos_x": 30.0, "pos_y": 30.0, "pos_z": 1.75}],
        )
        assert bulk_add.status_code == 409, bulk_add.text

        bulk_upd = await client.patch(
            f"/api/floors/{floor.id}/members/bulk-update", cookies=auth_cookies,
            json={"member_ids": [str(members[0].id)], "updates": {"is_confirmed": True}},
        )
        assert bulk_upd.status_code == 409, bulk_upd.text

    async def test_delete_member_of_approved_project_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """承認済みで部材削除 → 409（総数量が減らない）"""
        project, _, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        await client.post(f"/api/projects/{project.id}/approve",
                          cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.0))

        resp = await client.delete(f"/api/members/{members[0].id}", cookies=auth_cookies)
        assert resp.status_code == 409, resp.text
        after = await _quantities(async_db_session, project.id)
        assert len(after) == 3, "承認済み案件の部材が消えた"

    async def test_add_opening_to_locked_member_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """ロック済み部材への開口追加 → 409

        着手時の実測では **追加だけロック検査が無かった**（更新・削除にはあった）。
        開口は面積を控除する側なので、確定値の部材に開口を1つ足すだけで
        「動かないはずの数量」が減る。
        """
        _, _, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        wall = members[1]
        wall.is_locked = True
        await async_db_session.commit()

        resp = await client.post(
            f"/api/members/{wall.id}/openings", cookies=auth_cookies,
            json={"type": "WINDOW", "width": 1.6, "height": 1.2},
        )
        assert resp.status_code == 409, resp.text

        count = (await async_db_session.execute(
            text("SELECT count(*) FROM openings WHERE member_id = :m"),
            {"m": str(wall.id)})).scalar_one()
        assert count == 0, "ロック済み部材に開口が保存された"

    async def test_add_opening_in_approved_project_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """承認済み案件では（人手ロックが無くても）開口追加が止まる"""
        project, _, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        await client.post(f"/api/projects/{project.id}/approve",
                          cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.0))

        resp = await client.post(
            f"/api/members/{members[1].id}/openings", cookies=auth_cookies,
            json={"type": "WINDOW", "width": 1.6, "height": 1.2},
        )
        assert resp.status_code == 409, resp.text

    async def test_drawing_import_into_approved_project_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """承認済みで図面取込 → 409（取込は部材を作り直す＝数量が総入れ替えになる）"""
        project, floor, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        await client.post(f"/api/projects/{project.id}/approve",
                          cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.0))

        dxf = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/dxf",
            cookies=auth_cookies, files={"file": ("t.dxf", b"0\nEOF\n", "application/dxf")},
        )
        assert dxf.status_code == 409, dxf.text

        ai = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai?use_mock=true",
            cookies=auth_cookies,
        )
        assert ai.status_code == 409, ai.text

    async def test_recalculation_of_approved_project_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """承認済みで再計算 → 409

        データ層のロックガードだけだと再計算は「成功したが何も書かない」で返る。
        それは新しい沈黙（人は再計算されたと思う）なので、入口で止めて理由を返す。
        """
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        await client.post(f"/api/projects/{project.id}/approve",
                          cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.0))

        resp = await client.post(f"/api/projects/{project.id}/estimation/calculate",
                                 cookies=auth_cookies)
        assert resp.status_code == 409, resp.text

    async def test_project_settings_update_cannot_bypass_approval(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """PUT /projects/{id} で status を draft に戻す抜け道を塞ぐ

        settings をそのまま受け付ける更新ルートが空いていると、
        承認取消（管理者権限＋元値の復元）を通らずに確定を解除できてしまう。
        """
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        await client.post(f"/api/projects/{project.id}/approve",
                          cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.1))

        resp = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {"status": "draft"}})
        assert resp.status_code == 409, resp.text

        await async_db_session.refresh(project)
        assert project.settings["status"] == "approved"


class TestWriteRouteGuardCoverage:
    """4-1: 全書き込みルートが編集可否ガードを持つことを走査で機械確認する

    個別テストは「新しく足したルート」を必ず書き漏らす。
    このテストはルート表を歩くので、新規ルートが増えた瞬間に落ちる。
    """

    # プロジェクトのデータを書き換えないルート（承認済みでも動いてよい／動くべき）。
    # **理由を必ず書く**。理由の書けない除外はガードの付け忘れであって除外ではない。
    EXEMPT: dict[str, str] = {
        "POST /api/auth/login": "認証。プロジェクトデータではない",
        "POST /api/auth/logout": "認証。プロジェクトデータではない",
        "POST /api/auth/refresh": "認証。プロジェクトデータではない",
        "POST /api/auth/password/change": "本人のパスワードの変更。利用者の行だけを書き、プロジェクトデータではない",
        "POST /api/auth/password-reset/issue": "管理者が再設定の印を発行する。印と利用者の行だけで、プロジェクトデータではない",
        "POST /api/auth/password/reset": "印を使ったパスワードの再設定。利用者の行だけで、プロジェクトデータではない",
        "POST /api/invitations":"組織の招待。プロジェクトデータではない",
        "DELETE /api/invitations/{invitation_id}": "組織の招待。プロジェクトデータではない",
        "POST /api/invitations/accept": "組織の招待。プロジェクトデータではない",
        "POST /api/invitations/accept-transfer":
            "利用者の所属替え。書くのは users.organization_id / role だけで、"
            "元の組織の案件・部材・数量は1件も動かさない（承認済みでも移動は成立してよい）",
        "PUT /api/organizations/current": "組織設定。プロジェクトデータではない",
        "DELETE /api/organizations/current/users/{user_id}": "組織の利用者。プロジェクトデータではない",
        "PUT /api/admin/settings": "テナント横断の管理設定。特定プロジェクトに紐づかない",
        "POST /api/admin/master-data": "部材マスタ。特定プロジェクトに紐づかない",
        "PUT /api/admin/ai-prompt": "AIプロンプト。特定プロジェクトに紐づかない",
        "PUT /api/admin/ai-config": "AI設定。特定プロジェクトに紐づかない",
        "PUT /api/admin/ai-config/models": "AIモデル設定。特定プロジェクトに紐づかない",
        "DELETE /api/admin/ai-config": "AI設定。特定プロジェクトに紐づかない",
        "PUT /api/admin/ai-cost/limits": "会社の AI の費用の上限。特定プロジェクトに紐づかない",
        "POST /api/admin/ai-cost/extend-today": "会社の今日の AI の費用の上限。特定プロジェクトに紐づかない",
        "POST /api/admin/ai-config/test": "疎通確認のみ。DBのプロジェクトデータを書かない",
        "PUT /api/admin/unit-prices": "単価マスタ。特定プロジェクトに紐づかない",
        "POST /api/projects": "新規作成。承認対象がまだ存在しない",
        "POST /api/projects/{project_id}/approve": "承認そのもの。二重承認は 400 で別途拒否",
        "POST /api/projects/{project_id}/revoke-approval": "承認取消。ここを止めると確定を解除できなくなる",
        "POST /api/projects/{project_id}/snapshots": "証跡の作成。確定後こそ残したい操作で、既存データを書き換えない",
        "POST /api/spatial-calc/tasks/{task_id}/cancel": "実行中タスクの中止。プロジェクトIDを取らない",
        "POST /api/ai-agent/preview": "解析結果の下見のみ。実行しない（execute 側で止める）",
        "POST /api/projects/{project_id}/drawings/jww-preview":
            "JWWの範囲の下見専用。test_jww_selection で承認後の保管図・手元図の両方について"
            "SELECTのみ、原本不変、実取込の拒否、処理依頼なしを検査する",
        "POST /api/projects/{project_id}/dimension-oracle/check":
            "寸法照合のみ。DBにもディスクにも一切書かないステートレス読み取りで、"
            "承認済み案件でも検算できるべき（テストで書き込みゼロを実測済み）",
        "POST /api/floors/{floor_id}/local-trial-preview":
            "手指定範囲と原図の版の読取検査のみ。数量・承認・予算を変更せず、"
            "外部送信しない（test_local_trial_preview でDB書込みゼロと原本不変を検査）",
        "POST /api/floors/{floor_id}/local-trial-preparations/{trial_id}/revoke":
            "自分の局所試験を取り消すだけ。案件確定後も外部送信を止めるため取消可能にする",
        "POST /api/support/chat":
            "案内のチャット（製品の使い方を答える）。案件のデータを読まず、DBに1行も書かない"
            "（tests/test_support_chat.py は DB なしで流れる）",
    }

    def _write_routes(self) -> dict[str, APIRoute]:
        out = {}
        for route in app.routes:
            if not isinstance(route, APIRoute):
                continue
            for method in sorted(route.methods - {"GET", "HEAD", "OPTIONS"}):
                out[f"{method} {route.path}"] = route
        return out

    def _has_guard(self, route: APIRoute) -> bool:
        """依存グラフを再帰的に辿り、編集可否ガードが居るかを見る

        関数名の文字列一致ではなく `__project_editable_guard__` 属性で判定する
        （名前を変えた瞬間に網が黙って外れるのを防ぐ）。
        """
        seen, stack = set(), list(route.dependant.dependencies)
        while stack:
            dep = stack.pop()
            call = getattr(dep, "call", None)
            if call is not None:
                if getattr(call, "__project_editable_guard__", False):
                    return True
                if id(call) in seen:
                    continue
                seen.add(id(call))
            stack.extend(getattr(dep, "dependencies", []))
        return False

    def test_every_write_route_is_classified(self):
        """未分類の書き込みルートが1本も無い（新規ルートはここで必ず捕まる）"""
        unclassified = [
            key for key, route in self._write_routes().items()
            if not self._has_guard(route) and key not in self.EXEMPT
        ]
        assert not unclassified, (
            "承認済みプロジェクトへの書き込みを止める依存が付いていません。\n"
            "  対象ルート: " + ", ".join(sorted(unclassified)) + "\n"
            "  対処: src/api/deps.py の require_*_editable を Depends で足すか、\n"
            "  プロジェクトデータを書かないルートなら EXEMPT に**理由付きで**登録する"
        )

    def test_exempt_list_has_no_stale_entries(self):
        """除外リストに実在しないルートが残っていない（腐った除外は網の穴になる）"""
        known = set(self._write_routes())
        stale = sorted(set(self.EXEMPT) - known)
        assert not stale, f"EXEMPT に実在しないルートが残っています: {stale}"

    def test_quantity_critical_routes_are_guarded(self):
        """数量に直結する代表ルートは必ずガード側に居る（EXEMPT へ逃がされていない）

        このテストが無いと、上の分類テストは「EXEMPT に足す」だけで緑にできてしまう。
        """
        must_guard = [
            "POST /api/floors/{floor_id}/members",
            "POST /api/floors/{floor_id}/members/bulk",
            "PUT /api/members/{member_id}",
            "DELETE /api/members/{member_id}",
            "PATCH /api/floors/{floor_id}/members/bulk-update",
            "POST /api/members/{member_id}/openings",
            "PUT /api/openings/{opening_id}",
            "DELETE /api/openings/{opening_id}",
            "POST /api/projects/{project_id}/floors/{floor_id}/import/dxf",
            "POST /api/projects/{project_id}/floors/{floor_id}/import/ai",
            "POST /api/projects/{project_id}/floors/{floor_id}/import/ai/batch",
            "POST /api/projects/{project_id}/imports/{task_id}/continue",
            "POST /api/projects/{project_id}/estimation/calculate",
            "POST /api/snapshots/{snapshot_id}/restore",
            "POST /api/operation-logs/undo",
            # 2026-08-03 段階4 是正で EXEMPT から移した2本。
            #   execute … 承認済み案件の部材寸法を書き換えられた（実測・critical）
            #   validate … 「読み取りのみ」は誤りで members を UPDATE し、しかも
            #               project_id 条件が無く他プロジェクトまで書き換えていた
            "POST /api/ai-agent/execute",
            "POST /api/spatial-calc/validate",
        ]
        routes = self._write_routes()
        missing = [k for k in must_guard if k not in routes or not self._has_guard(routes[k])]
        assert not missing, f"数量に直結するルートがガードされていません: {missing}"

    def test_guards_are_registered_in_canonical_tuple(self):
        """ガード関数の正典タプルと属性の印が一致している"""
        for guard in PROJECT_EDITABLE_GUARDS:
            assert getattr(guard, "__project_editable_guard__", False), guard.__name__


class TestSafetyFactorIsAppliedExactlyOnce:
    """4-3: 安全率が元値を壊さず、二重適用も起きない"""

    async def test_approve_revoke_roundtrip_restores_exact_values(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """承認（安全率1.1）→ 取消 で全部材が承認前と**完全一致**（差分0件）

        旧実装は取消を「一律除算」で行っていた。float の往復は元値に戻る保証が無く、
        提出済みの数量が知らぬ間にずれる。代入で書き戻す設計に変えた回帰網。
        """
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        before = await _quantities(async_db_session, project.id)

        approve = await client.post(f"/api/projects/{project.id}/approve",
                                    cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.1))
        assert approve.status_code == 200, approve.text

        during = await _quantities(async_db_session, project.id)
        assert during["C1"].formwork_area_sfcgal == pytest.approx(12.34 * 1.1)
        assert during["ST1"].formwork_area == pytest.approx(7.77 * 1.1)

        revoke = await client.post(f"/api/projects/{project.id}/revoke-approval",
                                   cookies=auth_cookies)
        assert revoke.status_code == 200, revoke.text

        after = await _quantities(async_db_session, project.id)
        diffs = [
            name for name in before
            if (after[name].formwork_area != before[name].formwork_area
                or after[name].formwork_area_sfcgal != before[name].formwork_area_sfcgal)
        ]
        assert not diffs, f"承認→取消で値が戻らなかった部材: {diffs}"

    async def test_reapprove_after_revoke_is_not_compounded(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """承認 → 取消 → 再承認 で係数が複利にならない（×1.21 にしない）"""
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        for _ in range(2):
            assert (await client.post(f"/api/projects/{project.id}/approve",
                                      cookies=auth_cookies,
                                      json=await _approval_payload(client, project.id, auth_cookies, 1.1))).status_code == 200
            during = await _quantities(async_db_session, project.id)
            assert during["ST1"].formwork_area == pytest.approx(7.77 * 1.1)
            assert (await client.post(f"/api/projects/{project.id}/revoke-approval",
                                      cookies=auth_cookies)).status_code == 200

    async def test_second_approve_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """承認済みへの再承認は 400（係数を二度掛けさせない）"""
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        first = await client.post(f"/api/projects/{project.id}/approve",
                                  cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.1))
        assert first.status_code == 200
        second = await client.post(f"/api/projects/{project.id}/approve",
                                   cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.1))
        assert second.status_code == 400

    async def test_concurrent_approval_applies_factor_only_once(
        self, async_db_session: AsyncSession, async_session_factory,
        test_organization: Organization, test_user: User,
    ):
        """安全率の適用を**同時に2本**走らせても係数は1回しか乗らない

        HTTP 経由ではテスト用クライアントが単一セッションを共有するため
        本物の同時実行にならない。冪等トークン（is_locked_by_approval）と
        行ロックが効いているかは、独立した2セッションから直接叩いて確かめる。
        """
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        pid = project.id

        async def approve_once():
            async with async_session_factory() as session:
                await SpatialCalculationServiceV2.apply_approval_lock(session, pid, 1.1)
                await session.commit()

        await asyncio.gather(approve_once(), approve_once())

        after = await _quantities(async_db_session, pid)
        assert after["ST1"].formwork_area == pytest.approx(7.77 * 1.1), (
            "係数が2回掛かった（×1.21）か、1回も掛からなかった"
        )
        assert after["C1"].formwork_area_sfcgal == pytest.approx(12.34 * 1.1)

    async def test_failure_midway_leaves_no_partial_quantity_change(
        self, async_db_session: AsyncSession, async_session_factory,
        test_organization: Organization, test_user: User,
    ):
        """承認の途中で例外が起きても数量が中途半端に増えない

        旧実装は安全率適用の中で独自に commit していたため、後続（settings 更新・
        ロック）が失敗すると「数量だけ1.1倍で未承認」がDBに残った。
        """
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        pid = project.id
        before = await _quantities(async_db_session, pid)

        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

        class _Boom(RuntimeError):
            pass

        with pytest.raises(_Boom):
            async with async_session_factory() as session:
                await SpatialCalculationServiceV2.apply_approval_lock(session, pid, 1.1)
                raise _Boom("settings 更新の直前で落ちた想定")

        after = await _quantities(async_db_session, pid)
        for name in before:
            assert after[name].formwork_area == before[name].formwork_area, name
            assert after[name].formwork_area_sfcgal == before[name].formwork_area_sfcgal, name
            assert after[name].is_locked_by_approval is False, name

    async def test_out_of_range_safety_factor_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """安全率 0 や負値は 422（数量が消える・符号が反転するのを入口で止める）"""
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        resp = await client.post(f"/api/projects/{project.id}/approve",
                                 cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 0.0))
        assert resp.status_code == 422, resp.text


class TestApprovalLockDoesNotEatHumanLock:
    """4-4: 承認由来のロックと人手ロックを混ぜない"""

    async def test_human_lock_survives_revoke(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """人が個別にロックした部材は承認取消後も**ロックされたまま**

        旧実装は取消で全部材の is_locked を条件なしに false にしていた。
        その結果、人が図面と突き合わせて確定させた値が次の再計算で黙って消えた。
        """
        project, _, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        wall = members[1]
        wall.is_locked = True
        wall.formwork_area = 42.0   # 人が図面から読み取って直した確定値
        await async_db_session.commit()

        assert (await client.post(f"/api/projects/{project.id}/approve",
                                  cookies=auth_cookies,
                                  json=await _approval_payload(client, project.id, auth_cookies, 1.1))).status_code == 200
        assert (await client.post(f"/api/projects/{project.id}/revoke-approval",
                                  cookies=auth_cookies)).status_code == 200

        after = await _quantities(async_db_session, project.id)
        assert after["W1"].is_locked is True, "人手ロックが承認取消で外れた"
        assert after["W1"].formwork_area == pytest.approx(42.0), "人が直した値が戻らない"
        assert after["C1"].is_locked is False, "承認が人手ロックを立ててしまった"

    async def test_only_approval_locks_are_released(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """承認由来のロックだけが解除される（2つのフラグが独立している）"""
        project, _, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        members[1].is_locked = True
        await async_db_session.commit()

        await client.post(f"/api/projects/{project.id}/approve",
                          cookies=auth_cookies, json=await _approval_payload(client, project.id, auth_cookies, 1.0))
        during = await _quantities(async_db_session, project.id)
        assert all(r.is_locked_by_approval for r in during.values()), "承認ロックが全部材に立たない"
        assert during["C1"].is_locked is False

        await client.post(f"/api/projects/{project.id}/revoke-approval", cookies=auth_cookies)
        after = await _quantities(async_db_session, project.id)
        assert not any(r.is_locked_by_approval for r in after.values()), "承認ロックが残った"
        assert after["W1"].is_locked is True
        assert after["C1"].is_locked is False

    async def test_recalculation_does_not_touch_approval_locked_members(
        self, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
    ):
        """承認ロック中の部材は積算の書込ガードでも守られる（入口を通らない経路の防波堤）

        入口（API）を塞いでも、Celery の在庫タスクなど別経路から積算が走り得る。
        書込ガードが is_locked だけを見ていると、承認ロックしか無い部材は
        素通しで上書きされる。
        """
        from src.services.estimation_service import EstimationService
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        await SpatialCalculationServiceV2.apply_approval_lock(
            async_db_session, project.id, 1.1)
        await async_db_session.commit()
        frozen = await _quantities(async_db_session, project.id)

        await EstimationService.calculate_project(async_db_session, project.id)

        after = await _quantities(async_db_session, project.id)
        for name in frozen:
            assert after[name].formwork_area == frozen[name].formwork_area, (
                f"{name}: 承認ロック中に積算が保存値を上書きした")


class TestConcurrentUpdateIsNotAnOpaque500:
    """同時更新でDBが弾いたとき、利用者に 500 ではなく理由を返す

    既定の接続は REPEATABLE READ（src/db/session.py）。承認 API を同時に2本叩くと
    先着が commit した時点で後発の `SELECT ... FOR UPDATE` が SQLSTATE 40001 で落ちる。
    数量は巻き戻っていて無事なのに 500 だけが返ると、
    「数量が壊れたのか分からない」状態を作る＝この製品が最も避けたい報告になる。

    ⚠ テスト用エンジン（conftest）は READ COMMITTED なので、この経路は
    pytest では再現しない。ここでは翻訳ロジック単体を固定し、
    実DB（REPEATABLE READ）での挙動は開発DBでの実測で確認している。
    """

    def test_serialization_failure_is_translated_to_409(self):
        from fastapi import HTTPException
        from sqlalchemy.exc import DBAPIError

        from src.api.projects import _translate_concurrent_update

        class _Orig(Exception):
            sqlstate = "40001"

        @_translate_concurrent_update
        async def boom():
            raise DBAPIError("stmt", {}, _Orig())

        with pytest.raises(HTTPException) as ei:
            asyncio.get_event_loop().run_until_complete(boom())
        assert ei.value.status_code == 409
        assert "数量は変更していません" in ei.value.detail

    def test_unrelated_db_error_is_not_swallowed(self):
        """関係ない DB エラーまで 409 にすり替えない（本当の障害を隠さない）"""
        from sqlalchemy.exc import DBAPIError

        from src.api.projects import _translate_concurrent_update

        class _Orig(Exception):
            sqlstate = "23505"  # unique_violation

        @_translate_concurrent_update
        async def boom():
            raise DBAPIError("stmt", {}, _Orig())

        with pytest.raises(DBAPIError):
            asyncio.get_event_loop().run_until_complete(boom())


# =============================================================================
# 要再計算の検知 — 2026-08-03 段階4-6
# =============================================================================
#
# 何を固定する仕様か:
#     「入力を変えたのに再計算していない」を DB の事実として持ち、画面と
#     積算準備チェックに出す。着手時の実測では is_dirty という列が存在せず
#     （参照は projects.py の getattr 1箇所＝常に False）、どれだけ入力を
#     変えても一覧は「✓ 計算済み」と表示し続けていた。
#     段階4-2 で帳票が出力時に再計算しなくなったため、この沈黙は
#     そのまま「古い数量を元請へ出す」になる。


async def _stale(db: AsyncSession, project_id) -> tuple:
    """(stale_at, stale_reason) を DB から直に読む（ORM のキャッシュを経由しない）"""
    row = (await db.execute(text("""
        SELECT calculation_stale_at, calculation_stale_reason
        FROM projects WHERE id = :pid
    """), {"pid": str(project_id)})).first()
    return (row[0], row[1])


class TestCalculationStalenessIsDetected:
    """4-6: 数量の入力が変わったら「要再計算」が立つ"""

    async def test_member_delete_marks_stale(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """部材を削除したら立つ（合計が減っているのに保存値は減っていない）"""
        project, _, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        assert (await _stale(async_db_session, project.id))[0] is None

        resp = await client.delete(f"/api/members/{members[0].id}", cookies=auth_cookies)
        assert resp.status_code == 200, resp.text

        at, reason = await _stale(async_db_session, project.id)
        assert at is not None, "部材を削除しても要再計算が立たない"
        assert "部材" in reason and "削除" in reason, reason

    async def test_member_update_marks_stale(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """部材の寸法を変えたら立つ（面積の元になる値が動いている）"""
        project, _, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        col = members[0]

        resp = await client.put(
            f"/api/members/{col.id}", cookies=auth_cookies,
            json={"type": "COL", "name": "C1", "width": 1.2, "height": 3.5,
                  "depth": 1.0, "pos_x": 0.0, "pos_y": 0.0, "pos_z": 1.75},
        )
        assert resp.status_code == 200, resp.text
        at, reason = await _stale(async_db_session, project.id)
        assert at is not None, "部材の寸法を変えても要再計算が立たない"
        assert "部材" in reason, reason

    async def test_opening_create_marks_stale(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """開口を足したら立つ（控除が増える＝保存値は多いままになる）"""
        project, _, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        resp = await client.post(
            f"/api/members/{members[1].id}/openings", cookies=auth_cookies,
            json={"type": "WINDOW", "width": 1.6, "height": 1.2},
        )
        assert resp.status_code in (200, 201), resp.text

        at, reason = await _stale(async_db_session, project.id)
        assert at is not None, "開口を足しても要再計算が立たない"
        assert "開口" in reason, reason

    async def test_quantity_setting_change_marks_stale(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """小開口の控除下限を変えたら立つ

        ここが最も危ない経路。この設定は B系統の面集計を直接変えるのに
        **部材は1つも変わらない**ため、幾何ハッシュのキャッシュ判定では
        「変更なし」に見える。印が立たなければ画面は「計算済み」のままで、
        設定を変えた本人も気づけない。
        """
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        resp = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {"edge_face_policy": "exclude"}})
        assert resp.status_code == 200, resp.text
        assert resp.json()["calculation_stale_at"] is None, "読まなくなった小口の設定で要再計算が立った"

        resp = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {"small_opening_threshold_m2": 0.3}})
        assert resp.status_code == 200, resp.text
        assert resp.json()["calculation_stale_at"] is not None, "応答が古い状態を返していない"

        at, reason = await _stale(async_db_session, project.id)
        assert at is not None, "数量の設定を変えても要再計算が立たない"
        assert "小開口" in reason, reason

    async def test_safety_factor_change_marks_stale(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """安全率を変えたら立つ"""
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        resp = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {"safety_factor": 1.1}})
        assert resp.status_code == 200, resp.text

        at, reason = await _stale(async_db_session, project.id)
        assert at is not None, "安全率を変えても要再計算が立たない"
        assert "安全率" in reason, reason

    async def test_small_opening_threshold_change_marks_stale(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """小開口控除の下限を変えたら立つ（2026-08-10 是正の回帰）

        S9（2026-08-07）で閾値の器を作った際、QUANTITY_SETTING_KEYS への登録が
        漏れていた。このキーは小開口の加算戻しとスラブ開口控除の両方に効く
        数量入力なのに、変更しても要再計算バッジが立たず監査ログにも残らない＝
        「部材は1つも変わらないのに数量が変わる」最も
        気づきにくい経路が無防備だった。
        """
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        resp = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {"small_opening_threshold_m2": 0.3}})
        assert resp.status_code == 200, resp.text
        assert resp.json()["calculation_stale_at"] is not None, "応答が古い状態を返していない"

        at, reason = await _stale(async_db_session, project.id)
        assert at is not None, "小開口控除の下限を変えても要再計算が立たない"
        assert "小開口" in reason, reason

    async def test_renaming_project_does_not_mark_stale(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """名称変更や同じ値での保存し直しでは立てない

        意味の無い警告を出すと、本物の警告まで読み飛ばされる。
        「立つ」だけを試験すると、常に立てる実装でも緑になってしまう。
        """
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        assert (await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                 json={"name": "名前だけ変更"})).status_code == 200
        assert (await _stale(async_db_session, project.id))[0] is None, "名称変更で立った"

        await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                         json={"settings": {"small_opening_threshold_m2": 0.3}})
        first_at, _ = await _stale(async_db_session, project.id)
        assert first_at is not None

        # 同じ値で保存し直し → 立て直さない（理由も時刻も変えない）
        await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                         json={"settings": {"small_opening_threshold_m2": 0.3}})
        again_at, _ = await _stale(async_db_session, project.id)
        assert again_at == first_at, "同じ値の保存で印を立て直した"

    async def test_project_list_reports_outdated(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """一覧の計算状況が 'outdated' になる（旧実装は常に 'calculated'）"""
        project, _, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        listed = (await client.get("/api/projects", cookies=auth_cookies)).json()
        row = next(p for p in listed["projects"] if p["id"] == str(project.id))
        assert row["calculation_status"] == "calculated"

        await client.delete(f"/api/members/{members[0].id}", cookies=auth_cookies)

        listed = (await client.get("/api/projects", cookies=auth_cookies)).json()
        row = next(p for p in listed["projects"] if p["id"] == str(project.id))
        assert row["calculation_status"] == "outdated", "一覧が古さを報告しない"
        assert row["calculation_stale_reason"], "理由の無い警告は読み飛ばされる"


class TestCalculationStalenessIsCleared:
    """4-6: 再計算で下りる／ただし計算中の変更は消さない"""

    async def test_recalculation_clears_the_flag(
        self, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
    ):
        """再計算の完了で印が下りる

        HTTP の /calculation/recalc は Celery へ投げるだけで、pytest 環境に
        ワーカーが居ない。下ろす規則そのもの（calculation_staleness.clear_stale）を
        固定する。Celery タスク側の呼び出しは
        tasks/calculation_tasks.calculate_project_geometries に1箇所。
        """
        from datetime import datetime, timedelta

        from src.services.calculation_staleness import clear_stale, mark_stale

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        await mark_stale(async_db_session, project.id, "部材の削除")
        await async_db_session.commit()
        assert (await _stale(async_db_session, project.id))[0] is not None

        # 印より後に始まった計算が完了した
        cleared = await clear_stale(
            async_db_session, project.id, datetime.utcnow() + timedelta(seconds=1))
        await async_db_session.commit()
        assert cleared is True
        at, reason = await _stale(async_db_session, project.id)
        assert at is None and reason is None, "再計算しても印が下りない"

    async def test_change_during_calculation_is_not_cleared(
        self, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
    ):
        """計算中に入力が変わったら、その印は残す

        無条件に NULL へ戻すと「計算が読んだ後に部材を1本消した」が消え、
        古い数量が『計算済み』の顔で提出される。ここが最も危ない沈黙。
        """
        from datetime import datetime, timedelta

        from src.services.calculation_staleness import clear_stale, mark_stale

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        calculation_started_at = datetime.utcnow() - timedelta(seconds=10)
        await mark_stale(async_db_session, project.id, "部材の削除")  # 計算開始より後
        await async_db_session.commit()

        cleared = await clear_stale(async_db_session, project.id, calculation_started_at)
        await async_db_session.commit()
        assert cleared is False
        assert (await _stale(async_db_session, project.id))[0] is not None, (
            "計算中に入った変更の印まで消した")

    async def test_is_stale_reports_the_mark(
        self, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
    ):
        """印の読み出し（is_stale）そのものの契約"""
        from src.services.calculation_staleness import is_stale, mark_stale

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        assert await is_stale(async_db_session, project.id) is False
        await mark_stale(async_db_session, project.id, "安全率の変更")
        await async_db_session.commit()
        assert await is_stale(async_db_session, project.id) is True

    async def test_stale_project_skips_the_geometry_cache(
        self, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
    ):
        """古い案件の再計算はキャッシュで素通りさせない（実際にパイプラインを回す）

        キャッシュ判定の材料は部材の幾何ハッシュだけ。案件設定を変えても
        部材は変わらないので全件キャッシュヒットし、旧実装は
        「計算完了」と返しながら数量を1 m² も動かさなかった。

        ## 2026-08-03 段階4 是正: 名前だけのテストだった
        旧版はこの名前で `is_stale()` が True を返すことしか見ておらず、
        `run_optimized_pipeline` を一度も呼んでいなかった。実測で、素通りを
        止めている本体（spatial_calculation_service_v2 の
        `if not force_recalc and await is_stale(...)`）を
        `if False and ...` に変異させても12件すべて緑のまま生存した。
        ＝この3行を誰かが消しても、テストは何も言わなかった。
        ここではパイプラインを実際に3回回し、
          1回目 … 計算する（ハッシュが入る）
          2回目 … 全件キャッシュヒットで skip（cache_hit）
          3回目 … 印を立てた後。**キャッシュを使わない**
        を観測する。3行を消せば3回目が cache_hit になり、このテストが落ちる。
        """
        from src.services.calculation_staleness import mark_stale
        from src.services.spatial_calculation_service_v2 import (
            SpatialCalculationServiceV2,
        )

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        first = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id)
        assert first.get("status") != "cache_hit", first

        cached = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id)
        assert cached.get("status") == "cache_hit", (
            "前提が崩れている: 変更が無ければキャッシュヒットするはず", cached)
        assert cached.get("skipped") is True

        await mark_stale(async_db_session, project.id, "安全率の変更")
        await async_db_session.commit()

        after_mark = await SpatialCalculationServiceV2.run_optimized_pipeline(
            async_db_session, project.id)
        assert after_mark.get("status") != "cache_hit", (
            "要再計算の印が立っているのにキャッシュで素通りした"
            "（『計算完了』と返しながら数量が1 m² も動かない）", after_mark)
        assert not after_mark.get("skipped"), after_mark


class TestStaleProjectWarnsBeforeExport:
    """4-6: 古いまま帳票を出そうとしたら警告する"""

    async def test_readiness_reports_stale_before_export(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """出力・積算の前に見る積算準備チェックに「要再計算」が出る

        画面は出力前・積算前にこの一覧を確認する（ReadinessChips /
        confirmReadinessGate）。ここに出ないと、古い数量がそのまま提出される。
        """
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        before = (await client.get(
            f"/api/projects/{project.id}/readiness", cookies=auth_cookies)).json()
        assert not [i for i in before["items"] if i["key"] == "calculation_stale"]

        await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                         json={"settings": {"small_opening_threshold_m2": 0.3}})

        after = (await client.get(
            f"/api/projects/{project.id}/readiness", cookies=auth_cookies)).json()
        item = next((i for i in after["items"] if i["key"] == "calculation_stale"), None)
        assert item is not None, "古いまま出力しようとしても警告が出ない"
        assert item["level"] == "warning"
        assert "小開口" in (item["hint_ja"] or ""), item
        # 積算の実行自体は止めない（止めると古い状態から抜け出せなくなる）
        assert after["summary"]["can_calculate"] is True

    async def test_export_warning_contract_function(
        self, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
    ):
        """帳票側が呼ぶ判定関数の契約を固定する

        api/export.py は段階4-2（帳票の読み取り専用化）担当のファイルなので
        本担当は触らない。代わりに **DB を読み書きしない純関数** を提供し、
        出力経路はこれを呼んで警告を載せる:
            warning = stale_export_warning(project)
        """
        from src.services.calculation_staleness import mark_stale, stale_export_warning

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        assert stale_export_warning(project) is None

        await mark_stale(async_db_session, project.id, "部材の削除")
        await async_db_session.commit()
        await async_db_session.refresh(project)

        warning = stale_export_warning(project)
        assert warning is not None, "古い案件を出力しても警告が返らない"
        assert warning["stale"] is True
        assert warning["reason_ja"] == "部材の削除"
        assert "再計算" in warning["message_ja"]

    async def test_export_endpoints_actually_carry_the_warning(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """帳票出力そのものが警告を運ぶ（判定関数の契約だけで終わらせない）

        ## 2026-08-03 段階4 是正
        旧版のこのクラス（TestStaleProjectWarnsBeforeExport）は export
        エンドポイントを1本も呼んでおらず、中身は readiness の item 1件と
        純関数 `stale_export_warning` の契約だけだった。実測で
        export.py / audit_report_service.py / internal_breakdown_export_service.py に
        stale の参照は 0 件＝**古い案件でも PDF・Excel・CSV は無警告で出せた**。
        クラス名だけが「出力前に警告する」と読めて、実態が伴っていなかった。
        ここでは実際に出力エンドポイントを叩き、警告が付いてくることを見る。
        """
        from src.services.audit_report_service import AuditReportService
        from src.services.calculation_staleness import mark_stale

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        clean = await client.get(
            f"/api/projects/{project.id}/export/audit-report", cookies=auth_cookies)
        assert clean.status_code == 200, clean.text
        assert "X-Calculation-Stale" not in clean.headers, (
            "古くない案件にまで警告を付けている（本物の警告が読み飛ばされる）")

        await mark_stale(async_db_session, project.id, "部材の削除")
        await async_db_session.commit()
        # mark_stale は生 SQL の UPDATE。セッションは expire_on_commit=False なので
        # 同一インスタンスを返す API 側の読み出しを実DBへ揃える（テスト固有の事情）
        await async_db_session.refresh(project)

        pdf = await client.get(
            f"/api/projects/{project.id}/export/audit-report", cookies=auth_cookies)
        assert pdf.status_code == 200, pdf.text
        assert pdf.headers.get("X-Calculation-Stale") == "true", (
            "古い案件の計算根拠PDFが無警告で出た")

        excel = await client.get(
            f"/api/projects/{project.id}/export/internal-breakdown",
            cookies=auth_cookies)
        assert excel.status_code == 200, excel.text
        assert excel.headers.get("X-Calculation-Stale") == "true", (
            "古い案件の内訳書Excelが無警告で出た")

        csv = await client.get(
            f"/api/projects/{project.id}/export/csv", cookies=auth_cookies)
        assert csv.status_code == 200, csv.text
        assert csv.headers.get("X-Calculation-Stale") == "true", (
            "古い案件のCSVが無警告で出た")

        rows = await client.get(
            f"/api/projects/{project.id}/export/internal-breakdown/rows",
            cookies=auth_cookies)
        assert rows.status_code == 200, rows.text
        assert (rows.json().get("stale_warning") or {}).get("stale") is True, (
            "内訳書プレビュー（人が見る唯一の画面）に警告が載っていない")

        # 人の目に入る経路: 計算根拠PDFの表紙に刷る
        data = await AuditReportService.build_report_data(
            async_db_session, project.id, project.name)
        assert (data.get("stale_warning") or {}).get("stale") is True, (
            "提出物そのもの（PDF）に警告が入っていない")


class TestApprovalHoleFixes:
    """2026-08-03 段階4 の検証で見つかった穴の回帰網（critical 1 / major 4）"""

    async def test_ai_agent_cannot_edit_approved_project(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """critical: AIエージェント経由で承認済み案件の部材が書き換えられた

        実測: POST /api/ai-agent/preview で確認トークンを取り
        POST /api/ai-agent/execute を叩くと 200 が返り、承認（確定）済み案件の
        部材の高さが 3.0 → 2.5 に実際に書き換わった。人手ロック（is_locked=true）も
        同様に無視された。解析は LLM ではなく正規表現なので AI 設定が無くても通る。
        走査テストは EXEMPT 登録で緑のままだった＝**画面から到達できる経路で
        「確定したものが黙って動かない」が破れていた**。
        """
        project, floor, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        col = next(m for m in members if m.name == "C1")

        preview = await client.post(
            "/api/ai-agent/preview", params={"project_id": str(project.id)},
            cookies=auth_cookies, json={"instruction": "C1の高さを2.5mに変更して"})
        assert preview.status_code == 200, preview.text
        token = preview.json().get("confirmation_token")
        assert token, preview.json()

        assert (await client.post(f"/api/projects/{project.id}/approve",
                                  cookies=auth_cookies,
                                  json=await _approval_payload(client, project.id, auth_cookies, 1.0))).status_code == 200

        execute = await client.post("/api/ai-agent/execute", cookies=auth_cookies,
                                    json={"confirmation_token": token})
        assert execute.status_code == 409, execute.text
        assert "承認" in execute.json()["error"]["message"]

        height = (await async_db_session.execute(
            text("SELECT height FROM members WHERE id = :id"),
            {"id": str(col.id)})).scalar_one()
        assert height == 3.5, "承認済み案件の部材が AI エージェント経由で書き換わった"

    async def test_ai_agent_cannot_edit_manually_locked_member(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """critical(同): 人手ロック（is_locked）も AI 経由で無視されていた

        API 側のガード（承認済み）とは別の層。承認していない案件でも、
        人が確定させた部材は機械が黙って書き換えない。
        """
        project, floor, members = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        col_id = str(next(m for m in members if m.name == "C1").id)
        await async_db_session.execute(
            text("UPDATE members SET is_locked = true WHERE id = :id"), {"id": col_id})
        await async_db_session.commit()

        preview = await client.post(
            "/api/ai-agent/preview", params={"project_id": str(project.id)},
            cookies=auth_cookies, json={"instruction": "C1の高さを1.5mに変更して"})
        assert preview.status_code == 200, preview.text
        token = preview.json().get("confirmation_token")
        assert token, preview.json()

        execute = await client.post("/api/ai-agent/execute", cookies=auth_cookies,
                                    json={"confirmation_token": token})
        assert execute.status_code == 200, execute.text
        body = execute.json()
        assert body["success"] is False, ("ロック済み部材を書き換えて成功と返した", body)
        assert "ロック" in body["message"], body

        height = (await async_db_session.execute(
            text("SELECT height FROM members WHERE id = :id"), {"id": col_id}
        )).scalar_one()
        assert height == 3.5, "人手ロック済みの部材が AI エージェント経由で書き換わった"

    async def test_empty_project_approval_can_be_revoked(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """major: 部材0件の案件を安全率≠1.0 で承認すると永久ロックになった

        frozen_count（is_locked_by_approval の数）は部材が無ければ必ず 0 なので、
        旧判定はこれを「不変性対応より前の承認」と誤認し、事実と違う理由で 409 を
        返していた。承認済みのため PUT も DELETE もスナップショット復元も 409 で、
        API から draft に戻す経路が1本も無くなる（DB 直叩き以外に復旧手段が無い）。
        """
        project = Project(id=uuid4(), name="部材0件の案件",
                          organization_id=test_organization.id,
                          created_by=test_user.id)
        async_db_session.add(project)
        await async_db_session.commit()

        approve = await client.post(f"/api/projects/{project.id}/approve",
                                    cookies=auth_cookies, json={"safety_factor": 1.1})
        # 新規の空案件は数量確定の対象外。過去に承認された空案件の解除出口は保つ。
        assert approve.status_code == 422, approve.text
        project.settings = {"status": "approved", "safety_factor": 1.1}
        await async_db_session.commit()

        revoke = await client.post(f"/api/projects/{project.id}/revoke-approval",
                                   cookies=auth_cookies)
        assert revoke.status_code == 200, revoke.text
        assert revoke.json()["status"] == "draft"

        # 解除後は普通に編集・削除できる（袋小路になっていない）
        assert (await client.delete(f"/api/projects/{project.id}",
                                    cookies=auth_cookies)).status_code == 200

    async def test_legacy_approval_has_a_reachable_exit(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """major: 旧承認の復旧手順が実際には実行できなかった

        旧 409 は「提出版スナップショットから復元してください」と案内していたが、
        その復元（POST /api/snapshots/{id}/restore）は承認済みを 409 で弾くため
        実行できない。＝案内された手順が構造的に不可能で、
        『拒否したのに出口が伝わらない』という新しい沈黙になっていた。
        """
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        # 旧承認の再現: settings だけ approved / is_locked_by_approval は立てない
        await async_db_session.execute(text("""
            UPDATE projects SET settings = CAST(:s AS jsonb) WHERE id = :p
        """), {"s": '{"status":"approved","safety_factor":1.1}', "p": str(project.id)})
        await async_db_session.commit()

        blocked = await client.post(f"/api/projects/{project.id}/revoke-approval",
                                    cookies=auth_cookies)
        assert blocked.status_code == 409, blocked.text
        message = blocked.json()["error"]["message"]
        assert "keep_quantities_as_is" in message, (
            "実行できる出口が本文に書かれていない", message)

        before = await _quantities(async_db_session, project.id)
        forced = await client.post(f"/api/projects/{project.id}/revoke-approval",
                                   cookies=auth_cookies,
                                   json={"keep_quantities_as_is": True})
        assert forced.status_code == 200, forced.text
        assert forced.json()["quantities_left_as_is"] is True

        # 推測で割り戻していない（数量は1つも動いていない）
        after = await _quantities(async_db_session, project.id)
        assert all(after[n].formwork_area == before[n].formwork_area
                   and after[n].formwork_area_sfcgal == before[n].formwork_area_sfcgal
                   for n in before), "旧承認の解除で数量を推測で動かした"

        # 解除後は編集できる（袋小路から抜けられている）
        assert (await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                 json={"name": "解除後に改名"})).status_code == 200

    async def test_validate_does_not_touch_other_projects(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """major: /api/spatial-calc/validate が全プロジェクト横断で members を書いた

        EXEMPT の『整合性の検査のみ（読み取り）』は事実と違い、1文目は
            UPDATE members SET integrity_status='VALID' WHERE type IN ('GIR','BEM')
        で project_id も organization_id も条件に無かった。
        """
        target, floor_a, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        other, floor_b, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        bystander = Member(id=uuid4(), floor_id=floor_b.id, type="GIR", name="G-other",
                           width=0.4, height=0.8, depth=6.0,
                           pos_x=0.0, pos_y=0.0, pos_z=0.4)
        async_db_session.add(bystander)
        await async_db_session.commit()
        await async_db_session.execute(
            text("UPDATE members SET integrity_status = 'INVALID' WHERE id = :id"),
            {"id": str(bystander.id)})
        await async_db_session.commit()

        resp = await client.post("/api/spatial-calc/validate",
                                 params={"project_id": str(target.id)},
                                 cookies=auth_cookies)
        assert resp.status_code == 200, resp.text

        status_after = (await async_db_session.execute(
            text("SELECT integrity_status FROM members WHERE id = :id"),
            {"id": str(bystander.id)})).scalar_one()
        assert status_after == "INVALID", (
            "別プロジェクトの部材が validate で書き換わった")

    async def test_validate_is_rejected_on_approved_project(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """major(同): 承認済み案件でも validate が members を書き換えていた"""
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        assert (await client.post(f"/api/projects/{project.id}/approve",
                                  cookies=auth_cookies,
                                  json=await _approval_payload(client, project.id, auth_cookies, 1.0))).status_code == 200

        resp = await client.post("/api/spatial-calc/validate",
                                 params={"project_id": str(project.id)},
                                 cookies=auth_cookies)
        assert resp.status_code == 409, resp.text

    async def test_import_pipeline_aborts_if_approved_mid_run(
        self, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
    ):
        """major: 取込の実行中に承認されると承認済み案件へ部材を INSERT していた

        require_project_editable はリクエスト受付時にしか効かず、
        ImportPipelineService は書込直前に承認状態を見ていなかった。
        既存部材の UPDATE は書込ガードで守られるが、**新規 INSERT は対象外**。
        """
        from src.core.exceptions import ConflictError
        from src.services.import_pipeline_service import ImportPipelineService

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        await async_db_session.execute(text("""
            UPDATE projects SET settings = CAST(:s AS jsonb) WHERE id = :p
        """), {"s": '{"status":"approved"}', "p": str(project.id)})
        await async_db_session.commit()

        with pytest.raises(ConflictError):
            await ImportPipelineService._assert_not_approved(
                async_db_session, project.id)


class TestScreenAndReportAgreeAfterApproval:
    """major: 承認済み案件で「画面の数量」と「提出帳票の数量」が食い違った

    実測: 承認（安全率1.1）後、EstimationService.calculate_project の
    total_formwork=16.99 に対し QuantityReadService.read_project_quantities は 17.37。
    estimation_a 系統だけ **その場で計算し直した係数適用前の値**を採っていたため。
    """

    async def test_totals_match_after_approval_with_safety_factor(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        from src.services.estimation_service import EstimationService
        from src.services.quantity_read_service import QuantityReadService

        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        # 保存値を作る（未計算だと読み取り側が 409 になる）
        await EstimationService.calculate_project(async_db_session, project.id)

        assert (await client.post(f"/api/projects/{project.id}/approve",
                                  cookies=auth_cookies,
                                  json=await _approval_payload(client, project.id, auth_cookies, 1.1))).status_code == 200

        screen = await EstimationService.calculate_project(async_db_session, project.id)
        report = await QuantityReadService.read_project_quantities(
            async_db_session, project.id)

        s_total = screen["summary"]["total_formwork"]
        r_total = report["summary"]["total_formwork"]
        assert s_total == pytest.approx(r_total), (
            "承認済み案件で画面と提出帳票の合計が食い違う", s_total, r_total)

        s_by = {r["member_id"]: r["adopted_area"] for r in screen["results"]}
        r_by = {r["member_id"]: r["adopted_area"] for r in report["results"]}
        diffs = {k: (s_by[k], r_by[k]) for k in s_by
                 if s_by[k] != pytest.approx(r_by[k])}
        assert not diffs, f"部材別の採用値が画面と帳票で違う: {diffs}"


class TestUncalculatedLockedMemberErrorNamesTheFix:
    """major: 帳票が永久 409 になり、本文の指示に従っても直らなかった

    ロック部材は書込ガードで守られるため、積算を何回実行しても数量が入らない。
    それなのに 409 は「積算を実行してから出力してください」と案内していた
    ＝実行不可能な手順の案内（出口の無い袋小路）。
    """

    async def test_locked_uncalculated_member_tells_you_to_unlock(
        self, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
    ):
        from src.services.quantity_read_service import (
            ProjectNotCalculatedError,
            QuantityReadService,
        )

        project, floor, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        stuck = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C_LOCKED",
                       width=0.5, height=3.0, depth=0.5,
                       pos_x=30.0, pos_y=0.0, pos_z=1.5,
                       formwork_area=None, formwork_area_sfcgal=None, is_locked=True)
        async_db_session.add(stuck)
        await async_db_session.commit()

        with pytest.raises(ProjectNotCalculatedError) as exc:
            await QuantityReadService.read_project_quantities(
                async_db_session, project.id)

        message = str(exc.value.message)
        assert "ロックを解除" in message, ("直し方が本文に無い", message)
        assert exc.value.details["locked_count"] == 1
        assert "C_LOCKED" in exc.value.details["locked_members"]

    async def test_approval_frozen_member_tells_you_to_revoke(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        from src.services.quantity_read_service import (
            ProjectNotCalculatedError,
            QuantityReadService,
        )

        project, floor, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)
        stuck = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C_FROZEN",
                       width=0.5, height=3.0, depth=0.5,
                       pos_x=31.0, pos_y=0.0, pos_z=1.5,
                       formwork_area=None, formwork_area_sfcgal=None)
        async_db_session.add(stuck)
        await async_db_session.commit()

        assert (await client.post(f"/api/projects/{project.id}/approve",
                                  cookies=auth_cookies,
                                  json={"safety_factor": 1.0})).status_code == 422
        # 新規の未計算確定は拒否するが、既存の不完全な凍結に対する案内は保持する。
        project.settings = {"status": "approved", "safety_factor": 1.0}
        stuck.is_locked_by_approval = True
        await async_db_session.commit()

        with pytest.raises(ProjectNotCalculatedError) as exc:
            await QuantityReadService.read_project_quantities(
                async_db_session, project.id)

        message = str(exc.value.message)
        assert "承認を取り消し" in message, ("直し方が本文に無い", message)
        assert exc.value.details["approval_frozen_count"] == 1


class TestApprovalLifecycleIsAudited:
    """major: 提出する数字を最も大きく動かす操作が監査ログに残らなかった

    承認・承認取消・案件設定（安全率／打込み金物）の変更は
    operation_logs へ1行も入っていなかった。settings は JSON の上書きなので、
    承認→取消→再承認を繰り返すと過去の承認者・時刻がどこにも残らない。
    """

    async def test_approve_and_revoke_leave_records(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        assert (await client.post(f"/api/projects/{project.id}/approve",
                                  cookies=auth_cookies,
                                  json=await _approval_payload(client, project.id, auth_cookies, 1.1, comment='最終確認'))).status_code == 200
        assert (await client.post(f"/api/projects/{project.id}/revoke-approval",
                                  cookies=auth_cookies)).status_code == 200

        rows = (await async_db_session.execute(text("""
            SELECT action_type, old_value, new_value, user_id
            FROM operation_logs WHERE project_id = :p ORDER BY seq
        """), {"p": str(project.id)})).fetchall()
        kinds = [r.action_type for r in rows]
        assert "APPROVE" in kinds, ("承認が監査ログに残っていない", kinds)
        assert "REVOKE_APPROVAL" in kinds, ("承認取消が監査ログに残っていない", kinds)

        approve_row = next(r for r in rows if r.action_type == "APPROVE")
        assert approve_row.new_value["safety_factor"] == 1.1
        assert str(approve_row.user_id) == str(test_user.id), "誰が承認したかが残らない"

    async def test_quantity_setting_change_is_recorded(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """小開口の控除下限（数量計算の入力）の変更が「いくつから・いくつへ」で残る"""
        project, _, _ = await _seed_approvable_project(
            async_db_session, test_organization, test_user)

        assert (await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                 json={"settings": {"small_opening_threshold_m2": 0.3}}
                                 )).status_code == 200

        rows = (await async_db_session.execute(text("""
            SELECT action_type, old_value, new_value FROM operation_logs
            WHERE project_id = :p ORDER BY seq
        """), {"p": str(project.id)})).fetchall()
        row = next((r for r in rows if r.action_type == "SETTINGS_UPDATE"), None)
        assert row is not None, ("案件設定の変更が監査ログに残っていない", rows)
        assert row.new_value["small_opening_threshold_m2"] == 0.3

        # 名前だけの変更では記録しない（意味の無い記録で履歴を埋めない）
        before = len(rows)
        assert (await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                 json={"name": "改名しただけ"})).status_code == 200
        after = (await async_db_session.execute(text(
            "SELECT count(*) FROM operation_logs WHERE project_id = :p"),
            {"p": str(project.id)})).scalar_one()
        assert after == before
