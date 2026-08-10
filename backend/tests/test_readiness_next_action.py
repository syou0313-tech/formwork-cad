"""「次の一手」の導出（U1・操作簡素化プラン・2026-08-10）の回帰テスト

固定する仕様:
- 優先順は利用者の仕事の順: 図面を保管 → 符号表を読む → 伏図を取り込む →
  積算を実行 → 警告を確認 → 出力できます
- 判定の材料は readiness の items だけ（derive_next_action は純関数・物差しを2本にしない）
- API 応答に next_action が必ず1つ入る
"""
from uuid import uuid4

from httpx import AsyncClient

from src.api.readiness import derive_next_action
from src.db.models import Floor, Member, Organization, Project, User


def _item(key: str, level: str, hint: str | None = None) -> dict:
    return {"key": key, "level": level, "label_ja": key, "count": None,
            "hint_ja": hint}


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
        """図面はあるが符号表0 → 伏図より先に「断面リストを読み取る」
        （2段階読み取りの正順を導線でも守る）"""
        items = [_item("drawing_stored", "ok"),
                 _item("schedule", "warning"),
                 _item("members", "error")]
        assert derive_next_action(items)["key"] == "read_schedule"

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
