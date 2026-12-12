"""「次の一手」の導出（U1・操作簡素化プラン・2026-08-10）の回帰テスト

固定する仕様:
- 優先順は利用者の仕事の順: 図面を保管 → 符号表を読む（断面リストの頁がある時だけ）→ 伏図を取り込む →
  積算を実行 → 警告を確認 → 出力できます
- 2026-11-24: 断面リストの頁が無い案件で「断面リストを読み取る」を出さない（基礎伏図 1 枚の案件が進めなかった）。
  頁の判定だけ済んだ図面は「読み取りを始める」で続きから再開できる
- 判定の材料は readiness の items だけ（derive_next_action は純関数・物差しを2本にしない）
- API 応答に next_action が必ず1つ入る
"""
from datetime import datetime, timedelta
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import select, text

from src.api.readiness import derive_next_action
from src.core.error_codes import user_message
from src.db.models import (
    BackgroundTask, Drawing, Floor, Member, MemberSchedule, Organization, Project, TaskStatus, User,
)
from src.services.import_start import failure_reason
from src.tasks.task_recovery import INTERRUPTED_MESSAGE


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

    def test_members_that_cannot_be_calculated_are_fixed_instead_of_calculating_again(self):
        """積算し終えても寸法が決まらず数量に入らない部材 → もう一度積算させず、直す所（読取確認）へ"""
        stale = _item("calculation_stale", "warning", "古い", uncalculated={"count": 7, "names": ["F1", "FG1"]})
        action = derive_next_action([_item("drawing_stored", "ok"), _item("schedule", "ok"), _item("members", "ok"), stale])
        assert (action["key"], action["target"], action["count"]) == ("fix_members", "review", 7)
        assert "F1・FG1など" in action["hint_ja"] and "7件" in action["label_ja"]

    def test_members_left_out_of_the_total_come_before_warnings(self):
        """積算が済んでいても小計に入っていない部材があれば、警告より先に読取確認へ"""
        outside = _item("not_in_total", "warning", "確かめると入ります", to_fix=1, target="member", floor_id="f", member_id="m")
        items = [_item("drawing_stored", "ok"), _item("schedule", "warning", schedule_pages=0), _item("members", "ok"), outside]
        action = derive_next_action(items)
        assert (action["key"], action["target"], action["count"]) == ("fix_members", "member", 1)
        assert (action["floor_id"], action["member_id"]) == ("f", "m")
        items.insert(0, _item("calculation_stale", "warning", "古い"))
        assert derive_next_action(items)["key"] == "run_calculation"

    def test_members_to_compare_come_before_calculation(self):
        """読取確認で直す部材が残っている間は、積算しても入らない → 積算より先に読取確認へ（2026-11-24 W1-e）"""
        outside = _item("not_in_total", "warning", "確かめると入ります", to_fix=3, target="review", blocks_floor=True,
                        floor_id="f", member_id="m")
        items = [_item("drawing_stored", "ok"), _item("schedule", "ok"), _item("members", "ok"),
                 _item("calculation_stale", "warning", "古い"), outside]
        action = derive_next_action(items)
        assert (action["key"], action["target"], action["count"], action["floor_id"]) == ("fix_members", "review", 3, "f")
        # 寸法の無い部材だけなら、ほかの部材は入るので積算へ
        outside["blocks_floor"] = False
        assert derive_next_action(items)["key"] == "run_calculation"
        # 直す部材が無く、積算のやり直しだけが残る
        outside.update(to_fix=0, target="calculate", floor_id=None, member_id=None)
        assert derive_next_action(items)["key"] == "run_calculation"
        assert derive_next_action(items[:3] + [outside])["key"] == "run_calculation"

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


class TestImportFailure:
    """部材が入らないまま前の読み取りが失敗した案件は、理由を次の一手に付ける（2026-11-24 W1-c）"""

    def test_reason_is_on_the_next_action_only_without_members(self):
        failed = {"reason_ja": "AIの利用上限に達しました。", "at": None}
        stored = _item("drawing_stored", "ok", pending_import=PENDING, last_failure=failed)
        schedule = _item("schedule", "warning", schedule_pages=0)
        assert derive_next_action([stored, schedule, _item("members", "error")])["failed_ja"] == failed["reason_ja"]
        other = _item("drawing_stored", "ok", pending_import=None, last_failure=failed)
        assert derive_next_action([other, schedule, _item("members", "error")])["failed_ja"] == failed["reason_ja"]
        assert "failed_ja" not in derive_next_action([stored, schedule, _item("members", "ok")])

    def test_reason_text(self):
        page = lambda code, message: {"status": "failed", "pages": [
            {"page": 1, "role": "SCHEDULE", "status": "failed", "errors": [{"code": "E_AI_PARSE", "message": "表"}]},
            {"page": 2, "role": "FLOOR_PLAN", "status": "failed", "errors": [{"code": code, "message": message}]},
            {"page": 3, "role": "FLOOR_PLAN", "status": "success", "errors": [{"code": "E_X", "message": "済んだ頁"}]}]}
        assert failure_reason(page("E_AI_RATE_LIMIT", "混み合っています")) == "混み合っています"
        # 内部の例外の文（英語・経路など）は見せない
        for code in ("E_INTERNAL", None):
            assert failure_reason(page(code, "KeyError: 'x'")) == user_message("E_INTERNAL")
        assert failure_reason({"status": "cancelled", "message": "x"}) == "読み取りを中止しました"
        # 処理担当が止まって中断した取込: 先に失敗した頁の理由より、中断と「途中まで保存されているかもしれない」を出す
        assert failure_reason({**page("E_AI_RATE_LIMIT", "混み合っています"), "status": "interrupted",
                               "error_code": "E_TASK_INTERRUPTED", "message": "処理が中断しました"}) == "処理が中断しました"
        # 単頁の取込: 埋める値の要るコードは、組み立て済みの文を使う
        assert failure_reason({"error_code": "E_TASK_DISPATCH", "message": "エラー: 時間を置いて再実行してください"}) == "時間を置いて再実行してください"
        assert failure_reason({"status": "rejected", "error_code": "E_X", "message": "取り込みを中止しました: 伏図ではありません",
                               "errors": [{"code": "E_X", "message": "AI判定: COVER"}]}) == "AI判定: COVER"
        assert failure_reason({"error_code": "E_INTERNAL", "message": "エラー: KeyError"}) == user_message("E_INTERNAL")
        for broken in (None, {}, [], {"pages": [None, {"errors": ["x"]}]}):
            assert failure_reason(broken) == user_message("E_INTERNAL")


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


class TestUncalculatedInApi:
    async def test_calculate_then_fix_then_calculate(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """寸法の無い部材: 1 回目は積算 → 積算の後は直す → 直した（印が新しい）後はまた積算"""
        project = Project(id=uuid4(), name="直す", organization_id=test_organization.id, created_by=test_user.id,
                          calculation_stale_at=datetime.utcnow() - timedelta(minutes=5), calculation_stale_reason="取込")
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        drawing = Drawing(id=uuid4(), project_id=project.id, filename="基礎伏図.pdf", mime="application/pdf",
                          size_bytes=10, page_count=1, path="none")
        member = lambda name, height: Member(id=uuid4(), floor_id=floor.id, type="FND", name=name, width=1.5, depth=1.5,
                                             height=height, pos_x=0.0, pos_y=0.0, pos_z=0.0)
        async_db_session.add_all([project, floor])
        await async_db_session.flush()
        async_db_session.add_all([drawing, member("F1", None), member("F2", None)])
        await async_db_session.commit()

        async def action():
            response = await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)
            return response.json()["next_action"]

        assert (await action())["key"] == "run_calculation"      # まだ積算していない
        task = BackgroundTask(id=uuid4(), organization_id=test_organization.id, status=TaskStatus.COMPLETED,
                              name=f"Calculate Quantities for Project {project.id}",
                              result={"status": "success", "stale_cleared": False, "cache_ineligible_count": 0})
        async_db_session.add(task)
        await async_db_session.commit()
        assert (await action())["key"] == "run_calculation"      # 決まらない形は無いと言っている
        task.result = {"status": "warning", "stale_cleared": False, "cache_ineligible_count": 2}
        await async_db_session.commit()
        found = await action()
        assert (found["key"], found["count"]) == ("fix_members", 2)
        assert "F1・F2などは" in found["hint_ja"]
        assert found["floor_id"] == str(floor.id)
        project.calculation_stale_at = datetime.utcnow() + timedelta(minutes=1)   # 部材を直した（積算の途中を含む）
        await async_db_session.commit()
        assert (await action())["key"] == "run_calculation"
        project.calculation_stale_reason = "強制再計算の開始"                      # 積算が始まる時に自分で立てた印
        await async_db_session.commit()
        assert (await action())["key"] == "fix_members"
        # 積算式・壁の答え・底盤の既定の失敗は、積算のやり直し
        for broken in ({"estimation_a": {"error": "x"}}, {"wall_answers": {"status": "error"}},
                       {"base_slab_defaults": {"status": "error"}}):
            task.result = {"cache_ineligible_count": 2, **broken}
            await async_db_session.commit()
            assert (await action())["key"] == "run_calculation", broken
        task.result = {"cache_ineligible_count": 2}
        task.status = TaskStatus.FAILED                           # 落ちた積算は「し終えた」ではない
        project.calculation_stale_at = datetime.utcnow() - timedelta(minutes=5)
        await async_db_session.commit()
        assert (await action())["key"] == "run_calculation"


class TestNotInTotalInApi:
    async def test_floor_is_provisional_until_the_member_is_confirmed(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """図面との対応が未解決の部材が 1 つあると、その階の部材は仮の数量で小計に入る（確かめ待ち・確定ではない。
        2026-11-29 板 T-X0 の (2)。前は小計に入らなかった）。別の階は普通に入る（集計の件数と同じ）"""
        project = Project(id=uuid4(), name="小計", organization_id=test_organization.id, created_by=test_user.id)
        floors = [Floor(id=uuid4(), project_id=project.id, name=name, elevation=z) for name, z in (("1F", 0.0), ("2F", 4.0))]
        async_db_session.add_all([project, *floors])
        await async_db_session.flush()
        size = dict(type="FND", width=1.5, depth=1.5, height=0.6, pos_x=0.0, pos_y=0.0, formwork_area=3.6, concrete_volume=1.35)
        evidence = {"input_evidence": {"version": 1, "unresolved_fields": ["relative_x"]}}
        async_db_session.add_all([
            Member(id=uuid4(), floor_id=floors[0].id, name="F1", ai_extracted=evidence, needs_review=True, **size),
            Member(id=uuid4(), floor_id=floors[0].id, name="F2", **size),
            Member(id=uuid4(), floor_id=floors[1].id, name="F3", **size)])
        await async_db_session.commit()
        data = (await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)).json()
        item = next(i for i in data["items"] if i["key"] == "not_in_total")
        assert (item["count"], item["to_fix"]) == (2, 1)
        assert item["label_ja"] == "仮の数量で小計に入れた部材 2 件（確かめ待ち）"
        assert "F1など、1 件" in item["hint_ja"] and "仮の数量が確かめた数量になります" in item["hint_ja"]
        assert item["floor_id"] == str(floors[0].id)
        summary = (await client.get(f"/api/projects/{project.id}/calculation", cookies=auth_cookies)).json()
        assert summary["completion"]["excluded_count"] == 0
        assert summary["completion"]["provisional_count"] == item["count"] == 2
        assert summary["completion"]["status"] == "partial"
        assert summary["total_formwork_area"] == 10.8
        # 計算の失敗・数量の無い部材も、集計と同じ件数で数える（プロパティ欄で直す）
        async_db_session.add(Member(id=uuid4(), floor_id=floors[1].id, name="S9", **{**size, "concrete_volume": None}))
        locked = Member(id=uuid4(), floor_id=floors[1].id, name="F8", is_locked=True, **{**size, "height": None})
        async_db_session.add(locked)
        await async_db_session.commit()
        data = (await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)).json()
        item = next(i for i in data["items"] if i["key"] == "not_in_total")
        summary = (await client.get(f"/api/projects/{project.id}/calculation", cookies=auth_cookies)).json()
        assert item["count"] == summary["completion"]["excluded_count"] == 2
        assert summary["completion"]["provisional_count"] == 2
        assert item["label_ja"] == "数量に入っていない部材 2 件・仮の数量で小計に入れた部材 2 件"
        assert item["to_fix"] == 3
        assert "プロパティ欄" in item["hint_ja"]

    async def test_just_imported_members_go_to_the_reading_review_before_calculation(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """取り込んだ直後（計算前・寸法の無い部材と図面との対応が未解決の部材）は、読取確認で直す。計算していないだけの
        部材は直す部材に数えず、その部材だけなら積算へ送る（2026-11-24 W1-e）"""
        project = Project(id=uuid4(), name="取込の直後", organization_id=test_organization.id, created_by=test_user.id,
                          calculation_stale_at=datetime.utcnow(), calculation_stale_reason="図面の取込")
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add_all([project, floor])
        await async_db_session.flush()
        size = dict(type="FND", width=1.5, depth=1.5, height=0.6, pos_x=0.0, pos_y=0.0)
        reading = {"input_evidence": {"version": 1, "unresolved_fields": ["relative_x"]}}
        fresh = Member(id=uuid4(), floor_id=floor.id, name="F1", **size)
        short = Member(id=uuid4(), floor_id=floor.id, name="F2", ai_extracted=reading, needs_review=True, **{**size, "height": 0.0})
        unsure = Member(id=uuid4(), floor_id=floor.id, name="F3", ai_extracted=reading, needs_review=True, concrete_volume=1.35, **size)
        async_db_session.add(Drawing(id=uuid4(), project_id=project.id, filename="基礎伏図.pdf", mime="application/pdf",
                                     size_bytes=10, page_count=1, path="none"))
        async_db_session.add_all([fresh, short, unsure])
        await async_db_session.commit()
        data = (await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)).json()
        item = next(i for i in data["items"] if i["key"] == "not_in_total")
        assert (item["count"], item["to_fix"], item["target"]) == (3, 2, "review")
        assert "プロパティ欄" not in item["hint_ja"]                # 計算前の部材を「読取確認では直せない」に数えない
        assert (data["next_action"]["key"], data["next_action"]["target"]) == ("fix_members", "review")
        unsure.is_deleted, short.ai_extracted = True, None
        await async_db_session.commit()
        data = (await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)).json()
        assert data["next_action"]["key"] == "run_calculation"

    def test_where_a_member_is_fixed(self):
        """直す所の判定（レビューの指摘・2026-11-25）。読取確認の画面で片付けられない部材を、読取確認へ送らない"""
        from src.services.calculation_scope_review import _not_in_total
        from src.services.quantity_validation import FLOOR_EVIDENCE_PENDING

        def target(*, stale=False, issues=(("typed_input", "depth", False),), **patch):
            row = {"id": "m", "name": "F1", "type": "FND", "floor_id": "f", "floor_name": "1F", "elevation": 0.0,
                   "is_locked": False, "is_locked_by_approval": False, "a_reason_type": None, "a_reason": None,
                   "b_error_reason": None, "formwork_area": 3.6, "concrete_volume": 1.0, "source_drawing_id": "d",
                   "source_page": 1, **patch}
            pending = any(not done for _, _, done in issues)
            found = _not_in_total([row], {"m": {"quantity_blocking": pending, "evidence_review": {"issues": [
                {"resolution_kind": kind, "code": code, "resolved": done, "message": code} for kind, code, done in issues]}}},
                set(), stale=stale)
            return found and found["target"]

        assert target() == "review"
        # 前の積算が見送った理由は、直した後（要再計算）は今の失敗ではない。計算の失敗は、要再計算でもプロパティ欄
        skipped = dict(a_reason_type="error", formwork_area=None, concrete_volume=None)
        assert target(stale=True, a_reason="計算スキップ: 高さが未入力です", **skipped) == "review"
        assert target(a_reason="計算スキップ: 高さが未入力です", **skipped) == "member"
        assert target(stale=True, a_reason="計算エラー", **skipped) == "member"
        # ほかの記録の問題は、登録済みでも読取確認の確認では通らない
        assert target(issues=(("drawing_evidence", "tile.width", True), ("typed_input", "depth", False))) == "member"
        assert target(issues=(("drawing_evidence", "dimensions.same_basis_conflict", False),)) == "review"
        assert target(issues=(("drawing_evidence", "dimensions.same_basis_conflict", False),), source_page=None) == "member"
        # 符号の無い部材（読取確認に符号の欄は無い）
        unnamed = (("typed_input", "name", False),)
        assert target(issues=unnamed, name="符号未入力") == "member"
        assert target(issues=unnamed, name="F1") == "review"
        # 凍結した部材は積算し直しても入らない（「積算を実行する」を繰り返させない）
        assert target(issues=(), a_reason=f"計算スキップ: {FLOOR_EVIDENCE_PENDING}", **skipped) == "calculate"
        assert target(issues=(), a_reason=f"計算スキップ: {FLOOR_EVIDENCE_PENDING}", **{**skipped, "is_locked": True}) == "member"

    async def test_members_skipped_with_the_floor_are_not_members_to_fix(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """積算した後も、直す部材は図面との対応が未解決の部材だけ。同じ階の巻き添え（計算スキップ）を直す部材に数えない。
        寸法の候補の食い違いは読取確認へ送る（原図の頁がある時）。片付けたら「積算を実行する」（2026-11-24 W1-e）"""
        from src.db.models import CalculationReason
        from src.services.quantity_validation import FLOOR_EVIDENCE_PENDING

        project = Project(id=uuid4(), name="巻き添え", organization_id=test_organization.id, created_by=test_user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        async_db_session.add_all([project, floor])
        await async_db_session.flush()
        drawing = Drawing(id=uuid4(), project_id=project.id, filename="基礎伏図.pdf", mime="application/pdf", size_bytes=10,
                          page_count=1, path="none", content_sha256="a" * 64)
        async_db_session.add(drawing)
        await async_db_session.flush()
        size = dict(type="FND", width=1.5, depth=1.5, height=0.6, pos_x=0.0, pos_y=0.0)
        evidence = {"input_evidence": {"version": 1, "dimension_candidates": [
            {"basis": "design", "width": 1.5, "depth": 1.5, "height": 0.6}, {"basis": "design", "width": 1.5, "depth": 1.5, "height": 0.8}]}}
        members = [Member(id=uuid4(), floor_id=floor.id, name="F1", ai_extracted=evidence, needs_review=True,
                          source_drawing_id=drawing.id, source_page=1, **size),
                   *(Member(id=uuid4(), floor_id=floor.id, name=f"F{n}", **size) for n in (2, 3))]
        async_db_session.add_all(members)
        await async_db_session.flush()
        async_db_session.add_all([CalculationReason(
            id=uuid4(), project_id=project.id, member_id=m.id, calculation_type="error", rule_applied="skip",
            reasoning=f"計算スキップ: {FLOOR_EVIDENCE_PENDING if m.name != 'F1' else '原図との対応根拠が未解決です: x'}",
            input_values={}, output_value=0.0) for m in members])
        await async_db_session.commit()

        async def item():
            data = (await client.get(f"/api/projects/{project.id}/readiness", cookies=auth_cookies)).json()
            return next(i for i in data["items"] if i["key"] == "not_in_total"), data["next_action"]

        row, action = await item()
        assert (row["count"], row["to_fix"], row["target"], row["member_id"]) == (3, 1, "review", str(members[0].id))
        assert row["hint_ja"].startswith("F1など、1 件")
        assert action["key"] == "fix_members"
        # 原図の頁が無ければ、読取確認では片付けられない
        members[0].source_drawing_id = None
        await async_db_session.commit()
        row, _ = await item()
        assert (row["to_fix"], row["target"]) == (1, "member")
        # 食い違いが無くなれば、残るのは積算のやり直しだけ
        members[0].ai_extracted, members[0].is_confirmed, members[0].needs_review = None, True, False
        await async_db_session.commit()
        row, action = await item()
        assert (row["count"], row["to_fix"], row["target"]) == (3, 0, "calculate")
        assert action["key"] == "run_calculation"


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

    async def test_failure_reason_and_page_counts_are_returned(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """失敗の理由は、最後に終わった取込が失敗の時だけ。後から済んだ取込があれば出さない"""
        roles = [{"page": 1, "role": "FLOOR_PLAN", "ok": True}, {"page": 2, "role": "COLUMN_KEY", "ok": True},
                 {"page": 3, "role": "OTHER", "ok": True}]
        project, _ = await self._project(async_db_session, test_organization, test_user, roles=roles,
                                         task=TaskStatus.FAILED)
        data = await self._readiness(client, auth_cookies, project)
        stored = next(i for i in data["items"] if i["key"] == "drawing_stored")
        assert stored["page_counts"] == {
            "plan_pages": 1, "schedule_pages": 0, "column_key_pages": 1, "unclassified_drawings": 0}
        assert data["next_action"]["failed_ja"] == user_message("E_INTERNAL") == stored["last_failure"]["reason_ja"]
        done = BackgroundTask(id=uuid4(), organization_id=test_organization.id, status=TaskStatus.COMPLETED,
                              name=f"ai-import-{project.id}", result={})
        async_db_session.add(done)
        await async_db_session.flush()
        await async_db_session.execute(text(
            "UPDATE background_tasks SET created_at = now() + interval '1 second' WHERE id = :i"), {"i": str(done.id)})
        await async_db_session.commit()
        data = await self._readiness(client, auth_cookies, project)
        assert next(i for i in data["items"] if i["key"] == "drawing_stored")["last_failure"] is None
        assert "failed_ja" not in data["next_action"]

    async def test_interrupted_import_is_told_in_both_places(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """処理担当が止まって中断した取込（tasks/task_recovery）→ 次の一手にも、直近の取込の項目にも理由が出る"""
        project, _ = await self._project(async_db_session, test_organization, test_user, task=TaskStatus.FAILED,
                                         roles=[{"page": 1, "role": "FLOOR_PLAN", "ok": True}])
        task = (await async_db_session.execute(select(BackgroundTask).where(
            BackgroundTask.name == f"ai-import-batch-{project.id}"))).scalar_one()
        task.result = {"status": "interrupted", "error_code": "E_TASK_INTERRUPTED", "message": INTERRUPTED_MESSAGE,
                       "retryable": True, "data_may_be_partial": True}
        await async_db_session.commit()
        data = await self._readiness(client, auth_cookies, project)
        assert (data["next_action"]["key"], data["next_action"]["failed_ja"]) == ("resume_import", INTERRUPTED_MESSAGE)
        item = next(i for i in data["items"] if i["key"] == "last_import")
        assert item["hint_ja"] == INTERRUPTED_MESSAGE

    async def test_schedule_read_but_every_plan_failed(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """断面リストだけ読めて伏図が全部失敗（記録は完了・部材 0）→ 理由を付けて、伏図の続きから"""
        project, drawing = await self._project(
            async_db_session, test_organization, test_user, task=TaskStatus.COMPLETED,
            roles=[{"page": 1, "role": "SCHEDULE", "ok": True}, {"page": 2, "role": "FLOOR_PLAN", "ok": True}])
        async_db_session.add(MemberSchedule(id=uuid4(), project_id=project.id, symbol="C1", member_type="COL"))
        task = (await async_db_session.execute(select(BackgroundTask).where(
            BackgroundTask.name == f"ai-import-batch-{project.id}"))).scalar_one()
        task.result = {"status": "warning", "members_created": 0, "pages": [
            {"page": 1, "role": "SCHEDULE", "status": "success", "errors": []},
            {"page": 2, "role": "FLOOR_PLAN", "status": "failed", "errors": [{"code": "E_AI_RATE_LIMIT", "message": "混み合っています"}]}]}
        await async_db_session.commit()
        action = (await self._readiness(client, auth_cookies, project))["next_action"]
        assert (action["key"], action["drawing_id"], action["failed_ja"]) == ("resume_import", str(drawing.id), "混み合っています")

    async def test_plan_read_but_the_schedule_failed(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """伏図は読めて断面リストが失敗 → 断面リストの案内に理由を付ける。伏図だけの失敗の理由は部材がある案件に出さない"""
        project, _ = await self._project(
            async_db_session, test_organization, test_user, task=TaskStatus.COMPLETED, member=True,
            roles=[{"page": 1, "role": "SCHEDULE", "ok": True}, {"page": 2, "role": "FLOOR_PLAN", "ok": True}])
        task = (await async_db_session.execute(select(BackgroundTask).where(
            BackgroundTask.name == f"ai-import-batch-{project.id}"))).scalar_one()
        failed = lambda role: {"members_created": 1, "pages": [
            {"page": 1, "role": role, "status": "failed", "errors": [{"code": "E_AI_RATE_LIMIT", "message": "混み合っています"}]}]}
        task.result = failed("SCHEDULE")
        await async_db_session.commit()
        action = (await self._readiness(client, auth_cookies, project))["next_action"]
        assert (action["key"], action["failed_ja"]) == ("read_schedule", "混み合っています")
        task.result = failed("FLOOR_PLAN")
        await async_db_session.commit()
        assert "failed_ja" not in (await self._readiness(client, auth_cookies, project))["next_action"]

    async def test_schedule_already_read_goes_to_the_plan(
            self, client: AsyncClient, auth_cookies: dict, async_db_session,
            test_organization: Organization, test_user: User):
        """断面リストを読み終えた案件（部材 0）は、伏図の読み取りへ"""
        project, _ = await self._project(
            async_db_session, test_organization, test_user,
            roles=[{"page": 1, "role": "SCHEDULE", "ok": True}, {"page": 2, "role": "FLOOR_PLAN", "ok": True}])
        async_db_session.add(MemberSchedule(id=uuid4(), project_id=project.id, symbol="C1", member_type="COL"))
        await async_db_session.commit()
        assert (await self._readiness(client, auth_cookies, project))["next_action"]["key"] == "resume_import"
