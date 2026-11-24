"""「次の一手」の導出（U1・操作簡素化プラン・2026-08-10）の回帰テスト

固定する仕様:
- 優先順は利用者の仕事の順: 図面を保管 → 符号表を読む（断面リストの頁がある時だけ）→ 伏図を取り込む →
  積算を実行 → 警告を確認 → 出力できます
- 2026-11-24: 断面リストの頁が無い案件で「断面リストを読み取る」を出さない（基礎伏図 1 枚の案件が進めなかった）。
  頁の判定だけ済んだ図面は「読み取りを始める」で続きから再開できる
- 判定の材料は readiness の items だけ（derive_next_action は純関数・物差しを2本にしない）
- API 応答に next_action が必ず1つ入る
"""
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import text

from src.api.readiness import derive_next_action
from src.db.models import BackgroundTask, Drawing, Floor, Member, Organization, Project, TaskStatus, User


def _item(key: str, level: str, hint: str | None = None, **extra) -> dict:
    return {"key": key, "level": level, "label_ja": key, "count": None,
            "hint_ja": hint, **extra}


PENDING = {"drawing_id": "d-1", "filename": "基礎伏図.pdf", "plan_pages": 1, "schedule_pages": 0, "column_key_pages": 0}


class TestDeriveNextAction:
    """純関数の6状態マトリクス"""

    def test_no_drawing_comes_first(self):
        """図面が無ければ、部材0（error）よりも先に「図面を保管」を出す
        （仕事の順: 素人は error の赤より先に、最初の一歩を知りたい）"""
        items = [_item("drawing_stored", "warning"),
                 _item("schedule", "warning"),
                 _item("members", "error")]
        assert derive_next_action(items)["key"] == "store_drawing"
        assert derive_next_action(items)["target"] == "import_wizard"

    def test_schedule_before_plan(self):
        """断面リストの頁がある図面で符号表0 → 伏図より先に「断面リストを読み取る」
        （2段階読み取りの正順を導線でも守る）"""
        items = [_item("drawing_stored", "ok"),
                 _item("schedule", "warning", schedule_pages=1),
                 _item("members", "error")]
        assert derive_next_action(items)["key"] == "read_schedule"

    def test_schedule_before_plan_keeps_the_place_to_resume(self):
        """断面リストの頁がある図面の頁の判定だけ済んだ時も、その図面の続きから開ける"""
        items = [_item("drawing_stored", "ok", pending_import={**PENDING, "schedule_pages": 1}),
                 _item("schedule", "warning", schedule_pages=1),
                 _item("members", "error")]
        action = derive_next_action(items)
        assert action["key"] == "read_schedule"
        assert action["drawing_id"] == "d-1"

    def test_no_schedule_page_goes_to_plan(self):
        """断面リストの頁が無い（まだ判定していない図面も含む）・部材0 → 「伏図を取り込む」
        （基礎伏図 1 枚の案件に、無い図面を読めと案内しない）"""
        for extra in ({"schedule_pages": 0}, {}):
            items = [_item("drawing_stored", "ok"),
                     _item("schedule", "warning", **extra),
                     _item("members", "error")]
            action = derive_next_action(items)
            assert action["key"] == "import_plan"
            assert action["target"] == "import_wizard"
            assert "断面リスト" not in action["label_ja"]

    def test_no_schedule_page_with_members_does_not_stop_at_schedule(self):
        """断面リストの頁が無い案件は、取り込んだ後も積算・警告の確認へ進める"""
        base = [_item("drawing_stored", "ok"), _item("schedule", "warning", schedule_pages=0),
                _item("members", "ok")]
        assert derive_next_action(base + [_item("calculation_stale", "warning", "古い")])["key"] == "run_calculation"
        assert derive_next_action(base)["key"] == "check_warnings"

    def test_resume_after_page_classification(self):
        """頁の判定だけ済んで取り込んでいない図面 → その図面の続きから「読み取りを始める」"""
        items = [_item("drawing_stored", "ok", pending_import=PENDING),
                 _item("schedule", "warning", schedule_pages=0),
                 _item("members", "error")]
        action = derive_next_action(items)
        assert action["key"] == "resume_import"
        assert action["target"] == "import_wizard"
        assert action["drawing_id"] == "d-1"
        assert "読み取り" in action["label_ja"] and "基礎伏図.pdf" in action["hint_ja"]

    def test_resume_without_readable_pages_asks_for_page_roles(self):
        """伏図と判定できた頁が無い（判定できなかった）図面は「判定は済み」と言わず、頁の種類を選ぶ所へ"""
        items = [_item("drawing_stored", "ok", pending_import={**PENDING, "plan_pages": 0}),
                 _item("schedule", "warning", schedule_pages=0), _item("members", "error")]
        action = derive_next_action(items)
        assert action["key"] == "resume_import" and action["drawing_id"] == "d-1"
        assert "済み" not in action["label_ja"] and "頁の種類" in action["hint_ja"]

    def test_resume_is_not_the_next_action_once_members_exist(self):
        """部材がある案件では、別の図面の途中の目印が積算を押しのけない"""
        items = [_item("drawing_stored", "ok", pending_import=PENDING),
                 _item("schedule", "warning", schedule_pages=0), _item("members", "ok"),
                 _item("calculation_stale", "warning", "古い")]
        assert derive_next_action(items)["key"] == "run_calculation"

    def test_running_import_is_shown_instead_of_another_start(self):
        """読み取りが動いている間（部材0）は、もう一度取り込ませない"""
        items = [_item("drawing_stored", "ok", pending_import=None, import_running=True),
                 _item("schedule", "warning", schedule_pages=1),
                 _item("members", "error")]
        action = derive_next_action(items)
        assert action["key"] == "import_running"
        assert action["target"] == "wait"

    def test_import_plan_when_no_members(self):
        """図面・符号表は揃って部材0 → 「伏図を取り込む」"""
        items = [_item("drawing_stored", "ok"),
                 _item("schedule", "ok"),
                 _item("members", "error")]
        assert derive_next_action(items)["key"] == "import_plan"

    def test_stale_prompts_calculation(self):
        """入力が変わって未再計算 → 「積算を実行する」。理由文を引き継ぐ"""
        items = [_item("drawing_stored", "ok"),
                 _item("schedule", "ok"),
                 _item("members", "ok"),
                 _item("calculation_stale", "warning", "部材の削除の後、まだ再計算していません")]
        action = derive_next_action(items)
        assert action["key"] == "run_calculation"
        assert action["target"] == "calculate"
        assert "再計算していません" in action["hint_ja"]

    def test_other_warnings_prompt_check(self):
        """積算は最新だが警告あり → 「警告を確認する（N件）」"""
        items = [_item("drawing_stored", "ok"),
                 _item("schedule", "ok"),
                 _item("members", "ok"),
                 _item("columns", "warning"),
                 _item("openings_missing", "warning")]
        action = derive_next_action(items)
        assert action["key"] == "check_warnings"
        assert action["count"] == 2
        assert "2件" in action["label_ja"]

    def test_all_ok_means_ready(self):
        """全部そろっている → 「準備完了：内訳書を出力できます」"""
        items = [_item("drawing_stored", "ok"),
                 _item("schedule", "ok"),
                 _item("members", "ok")]
        action = derive_next_action(items)
        assert action["key"] == "ready"
        assert action["target"] == "export"


class TestNextActionInApi:
    async def test_api_returns_next_action(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session, test_organization: Organization, test_user: User):
        """API 応答に next_action が入り、空案件では「図面を保管」になる"""
        project = Project(id=uuid4(), name="次の一手テスト",
                          organization_id=test_organization.id,
                          created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add_all([project, floor])
        await async_db_session.commit()

        resp = await client.get(f"/api/projects/{project.id}/readiness",
                                cookies=auth_cookies)
        assert resp.status_code == 200, resp.text
        action = resp.json().get("next_action")
        assert action is not None, "next_action が応答に無い"
        # 空案件: 図面なし・符号表なし・部材0 → 仕事の順の先頭は図面の保管
        assert action["key"] == "store_drawing"
        assert action["label_ja"] == "図面を保管する"

    async def test_api_next_action_with_members(
            self, client: AsyncClient, auth_cookies: dict,
            async_db_session, test_organization: Organization, test_user: User):
        """部材が入った案件では図面・符号表の警告が先に立つ（実データで優先順を確認）"""
        project = Project(id=uuid4(), name="次の一手テスト2",
                          organization_id=test_organization.id,
                          created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        member = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                        width=0.8, height=3.0, depth=0.8,
                        pos_x=0.0, pos_y=0.0, pos_z=1.5, formwork_area=9.6)
        async_db_session.add_all([project, floor, member])
        await async_db_session.commit()

        resp = await client.get(f"/api/projects/{project.id}/readiness",
                                cookies=auth_cookies)
        action = resp.json()["next_action"]
        # 図面未保管が仕事の順の先頭
        assert action["key"] == "store_drawing"


class TestImportStartInApi:
    """図面の判定・取込の記録から、続きから再開する図面を決める（2026-11-24）"""

    async def _project(self, db, organization, user, *, roles, member=False, task=None):
        project = Project(id=uuid4(), name="取込の途中", organization_id=organization.id, created_by=user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        db.add_all([project, floor])
        await db.flush()
        drawing = Drawing(id=uuid4(), project_id=project.id, filename="基礎伏図.pdf", mime="application/pdf",
                          size_bytes=10, page_count=1, path="none", page_roles=roles)
        db.add(drawing)
        await db.flush()
        if member:
            db.add(Member(id=uuid4(), floor_id=floor.id, type="FND", name="F1", width=1.0, height=0.5, depth=1.0,
                          pos_x=0.0, pos_y=0.0, pos_z=0.0, source_drawing_id=drawing.id))
        if task is not None:
            db.add(BackgroundTask(id=uuid4(), organization_id=organization.id, status=task,
                                  name=f"ai-import-batch-{project.id}", result={"progress": 1}))
        await db.commit()
        return project, drawing

    async def _readiness(self, client, cookies, project):
        resp = await client.get(f"/api/projects/{project.id}/readiness", cookies=cookies)
        assert resp.status_code == 200, resp.text
        return resp.json()

    async def test_foundation_plan_only_resumes_from_classification(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        project, drawing = await self._project(
            async_db_session, test_organization, test_user,
            roles=[{"page": 1, "role": "FLOOR_PLAN", "title": "基礎伏図", "ok": True}])
        data = await self._readiness(client, auth_cookies, project)
        assert data["next_action"]["key"] == "resume_import"
        assert data["next_action"]["drawing_id"] == str(drawing.id)
        schedule = next(i for i in data["items"] if i["key"] == "schedule")
        # 警告の件数は変えない（「あれば先に」の案内に下げるのは言葉と次の一手だけ）
        assert schedule["level"] == "warning" and schedule["schedule_pages"] == 0
        assert "無ければ" in schedule["hint_ja"]

    async def test_not_classified_yet_goes_to_import_plan(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        project, _ = await self._project(async_db_session, test_organization, test_user, roles=None)
        assert (await self._readiness(client, auth_cookies, project))["next_action"]["key"] == "import_plan"

    async def test_schedule_page_keeps_read_schedule(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        project, drawing = await self._project(
            async_db_session, test_organization, test_user,
            roles=[{"page": 1, "role": "SCHEDULE", "ok": True}, {"page": 2, "role": "FLOOR_PLAN", "ok": True}])
        action = (await self._readiness(client, auth_cookies, project))["next_action"]
        assert action["key"] == "read_schedule"
        assert action["drawing_id"] == str(drawing.id)

    async def test_running_and_failed_and_completed_imports(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        roles = [{"page": 1, "role": "FLOOR_PLAN", "ok": True}]
        expected = {TaskStatus.RUNNING: "import_running", TaskStatus.PENDING: "import_running",
                    # 失敗した取込は「取り込んだ」ではない（続きから始められる）
                    TaskStatus.FAILED: "resume_import",
                    # 済んだ取込の後は、判定だけの途中の図面とは言わない
                    TaskStatus.COMPLETED: "import_plan"}
        for status, key in expected.items():
            project, _ = await self._project(async_db_session, test_organization, test_user, roles=roles, task=status)
            assert (await self._readiness(client, auth_cookies, project))["next_action"]["key"] == key, status

    async def test_running_task_without_news_does_not_trap(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """処理担当が落ちて動いたままの記録が残っても、15 分で「読み取っています」をやめる"""
        project, _ = await self._project(async_db_session, test_organization, test_user,
                                         roles=[{"page": 1, "role": "FLOOR_PLAN", "ok": True}],
                                         task=TaskStatus.RUNNING)
        await async_db_session.execute(text(
            "UPDATE background_tasks SET updated_at = now() - interval '16 minutes' WHERE name = :n"),
            {"n": f"ai-import-batch-{project.id}"})
        await async_db_session.commit()
        assert (await self._readiness(client, auth_cookies, project))["next_action"]["key"] == "resume_import"

    async def test_imported_drawing_is_not_pending(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        project, _ = await self._project(
            async_db_session, test_organization, test_user, member=True,
            roles=[{"page": 1, "role": "FLOOR_PLAN", "ok": True}])
        data = await self._readiness(client, auth_cookies, project)
        stored = next(i for i in data["items"] if i["key"] == "drawing_stored")
        assert stored["pending_import"] is None
        assert data["next_action"]["key"] not in ("resume_import", "read_schedule")

    async def test_drawing_list_returns_page_roles(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """画面が AI を使わずに続きから開けるよう、判定の結果を図面の一覧で返す"""
        roles = [{"page": 1, "role": "FLOOR_PLAN", "title": "基礎伏図", "ok": True}]
        project, _ = await self._project(async_db_session, test_organization, test_user, roles=roles)
        resp = await client.get(f"/api/projects/{project.id}/drawings", cookies=auth_cookies)
        assert resp.json()["drawings"][0]["page_roles"] == roles
