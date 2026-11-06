"""人手修正の監査ログ（operation_logs）— 2026-08-03 段階4-5

固定する仕様:
  1. 人が部材の寸法を直したら、変更前後の値・操作者・時刻が1行残る
  2. 一括更新は書き換わった部材の数だけ残る（まとめて1行にしない）
  3. 取り消し（undo）は **元の行を消さず**、取り消し1件を追記する
  4. 他組織の履歴は見えない（404。存在も明かさない）
  5. operation_logs へ DELETE を出す経路がアプリのコード上に存在しない（機械確認）

背景: このテーブルは alembic に存在せず、
`operation_log_service` の `CREATE TABLE IF NOT EXISTS` が
初回書き込み時に作る設計だった。その書き込みがほとんど起きないため
**開発DBにテーブルが無く**、「誰が何を直したか」の記録が製品として存在しなかった。
"""
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.security import create_access_token
from src.db.models import Floor, Grid, Member, Opening, Organization, Project, User

pytestmark = pytest.mark.asyncio


def _cookies_for(user: User) -> dict:
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role,
    )}


async def _make_project(db: AsyncSession, org_id, user_id) -> tuple[Project, Floor]:
    project = Project(id=uuid4(), name="監査ログPJ", description="",
                      organization_id=org_id, created_by=user_id)
    db.add(project)
    await db.commit()
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    await db.commit()
    return project, floor


async def _make_member(db: AsyncSession, floor_id, name="C1", **kwargs) -> Member:
    member = Member(
        id=uuid4(), floor_id=floor_id, name=name, type="COL",
        width=0.6, height=2.85, depth=0.6,
        pos_x=0.0, pos_y=0.0, pos_z=1.425,
        **kwargs,
    )
    db.add(member)
    await db.commit()
    return member


async def _logs(db: AsyncSession, project_id) -> list:
    return (await db.execute(text("""
        SELECT id, seq, user_id, action_type, target_table, target_id, target_name,
               old_value, new_value, undone_log_id, created_at
        FROM operation_logs WHERE project_id = :pid ORDER BY seq
    """), {"pid": str(project_id)})).fetchall()


def _member_payload(member: Member, **overrides) -> dict:
    payload = {
        "type": member.type, "name": member.name,
        "width": member.width, "height": member.height, "depth": member.depth,
        "pos_x": member.pos_x, "pos_y": member.pos_y, "pos_z": member.pos_z,
    }
    payload.update(overrides)
    return payload


@pytest_asyncio.fixture
async def project_floor(async_db_session, test_organization, test_user):
    return await _make_project(async_db_session, test_organization.id, test_user.id)


class TestMemberWriteIsRecorded:
    """部材の書き込みが1件も記録漏れしないこと"""

    async def test_update_records_before_and_after(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        project_floor, test_user: User,
    ):
        """寸法変更で「いくつから・いくつへ・誰が・いつ」が1行残る"""
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id)

        resp = await client.put(
            f"/api/members/{member.id}",
            json=_member_payload(member, width=0.9),
            cookies=auth_cookies,
        )
        assert resp.status_code == 200, resp.text

        rows = await _logs(async_db_session, project.id)
        assert len(rows) == 1, "部材を直したのに監査ログが残っていない"
        row = rows[0]
        assert row.action_type == "UPDATE"
        assert row.target_table == "members"
        assert str(row.target_id) == str(member.id)
        assert row.target_name == "C1"
        assert row.old_value["width"] == 0.6, "変更前の値が残っていない"
        assert row.new_value["width"] == 0.9, "変更後の値が残っていない"
        assert str(row.user_id) == str(test_user.id), "誰が直したかが残っていない"
        assert row.created_at is not None

    async def test_delete_records_removed_values(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """削除は「消えた値」を残す（消えた後は誰も確かめられないため）"""
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id, name="C9")

        resp = await client.delete(f"/api/members/{member.id}", cookies=auth_cookies)
        assert resp.status_code == 200, resp.text

        rows = await _logs(async_db_session, project.id)
        assert len(rows) == 1
        assert rows[0].action_type == "DELETE"
        assert rows[0].target_name == "C9"
        assert rows[0].old_value["height"] == 2.85
        assert rows[0].new_value is None

    async def test_bulk_update_records_one_row_per_member(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """一括更新は書き換わった部材の数だけ残る（まとめて1行にしない）"""
        project, floor = project_floor
        members = [await _make_member(async_db_session, floor.id, name=f"C{i}")
                   for i in range(3)]

        resp = await client.patch(
            f"/api/floors/{floor.id}/members/bulk-update",
            json={"member_ids": [str(m.id) for m in members],
                  "updates": {"formwork_type": "EXPOSED"}},
            cookies=auth_cookies,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["updated_count"] == 3

        rows = await _logs(async_db_session, project.id)
        assert len(rows) == 3, "一括更新の記録が部材ごとに残っていない"
        assert {r.target_name for r in rows} == {"C0", "C1", "C2"}
        for r in rows:
            assert r.old_value["formwork_type"] == "NORMAL"
            assert r.new_value["formwork_type"] == "EXPOSED"

    async def test_bulk_update_does_not_record_skipped_members(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """ロック中で書き換わらなかった部材は記録しない（直していないのに残さない）"""
        project, floor = project_floor
        free = await _make_member(async_db_session, floor.id, name="FREE")
        locked = await _make_member(async_db_session, floor.id, name="LOCKED",
                                    is_locked=True)

        resp = await client.patch(
            f"/api/floors/{floor.id}/members/bulk-update",
            json={"member_ids": [str(free.id), str(locked.id)],
                  "updates": {"formwork_type": "EXPOSED"}},
            cookies=auth_cookies,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["updated_count"] == 1

        rows = await _logs(async_db_session, project.id)
        assert [r.target_name for r in rows] == ["FREE"]

    async def test_create_is_recorded(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """部材の追加も残る（1本増えれば数量が増えるため）"""
        project, floor = project_floor
        resp = await client.post(
            f"/api/floors/{floor.id}/members",
            json={"type": "COL", "name": "C-NEW", "width": 0.5, "height": 3.0,
                  "depth": 0.5, "pos_x": 1.0, "pos_y": 1.0, "pos_z": 1.5},
            cookies=auth_cookies,
        )
        assert resp.status_code == 200, resp.text

        rows = await _logs(async_db_session, project.id)
        assert len(rows) == 1
        assert rows[0].action_type == "INSERT"
        assert rows[0].old_value is None
        assert rows[0].new_value["name"] == "C-NEW"


class TestOpeningAndGridWritesAreRecorded:
    """開口・通り芯も同じ扱い（どちらも数量を動かす）"""

    async def test_opening_create_and_delete_are_recorded(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        project, floor = project_floor
        wall = await _make_member(async_db_session, floor.id, name="W1")
        wall.type = "WAL"
        await async_db_session.commit()

        created = await client.post(
            f"/api/members/{wall.id}/openings",
            json={"type": "WINDOW", "name": "窓1", "width": 1.2, "height": 1.0},
            cookies=auth_cookies,
        )
        assert created.status_code == 200, created.text
        opening_id = created.json()["id"]

        deleted = await client.delete(f"/api/openings/{opening_id}",
                                      cookies=auth_cookies)
        assert deleted.status_code == 200, deleted.text

        rows = await _logs(async_db_session, project.id)
        assert [r.action_type for r in rows] == ["INSERT", "DELETE"]
        assert rows[0].new_value["width"] == 1.2
        assert rows[1].old_value["width"] == 1.2, "消えた開口の寸法が残っていない"

    async def test_grid_update_is_recorded(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """通り芯の座標変更は梁の長さを変える＝必ず記録に残す"""
        project, floor = project_floor
        grid = Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="X1",
                    coordinate=0.0)
        async_db_session.add(grid)
        await async_db_session.commit()

        resp = await client.put(
            f"/api/grids/{grid.id}",
            json={"axis_type": "X", "label": "X1", "coordinate": 3.5},
            cookies=auth_cookies,
        )
        assert resp.status_code == 200, resp.text

        rows = await _logs(async_db_session, project.id)
        assert len(rows) == 1
        assert rows[0].target_table == "grids"
        assert rows[0].old_value["coordinate"] == 0.0
        assert rows[0].new_value["coordinate"] == 3.5


class TestUndoKeepsHistory:
    """取り消しは履歴を消さない（消す取り消しは監査にならない）"""

    async def test_undo_appends_instead_of_deleting(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id)

        put = await client.put(f"/api/members/{member.id}",
                               json=_member_payload(member, width=0.9),
                               cookies=auth_cookies)
        assert put.status_code == 200, put.text
        original = (await _logs(async_db_session, project.id))[0]

        undo = await client.post(f"/api/operation-logs/undo?project_id={project.id}",
                                 cookies=auth_cookies)
        assert undo.status_code == 200, undo.text
        assert undo.json()["success"] is True, undo.text

        rows = await _logs(async_db_session, project.id)
        assert len(rows) == 2, "取り消しで元の行が消えている（履歴を消す取り消しは監査にならない）"
        assert str(rows[0].id) == str(original.id), "元の変更の記録が残っていない"
        assert rows[1].action_type == "UNDO"
        assert str(rows[1].undone_log_id) == str(original.id), \
            "どの操作を取り消したかが残っていない"
        assert rows[1].new_value["width"] == 0.6, "戻した値が残っていない"

        # 実際に値も戻っている
        width = (await async_db_session.execute(
            text("SELECT width FROM members WHERE id = :id"), {"id": str(member.id)}
        )).scalar_one()
        assert width == 0.6

    async def test_undo_failure_does_not_leak_exception_text(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id)
        put = await client.put(f"/api/members/{member.id}",
                               json=_member_payload(member, width=0.9),
                               cookies=auth_cookies)
        assert put.status_code == 200, put.text

        secret = "psycopg secret host=10.0.0.1"
        with patch("src.api.operation_log.log_operations", new=AsyncMock(side_effect=RuntimeError(secret))):
            undo = await client.post(f"/api/operation-logs/undo?project_id={project.id}",
                                     cookies=auth_cookies)
        assert undo.status_code == 200, undo.text
        assert undo.json()["success"] is False
        assert secret not in undo.text
        assert undo.json()["message"].startswith("取り消しを完了できませんでした")

    async def test_same_operation_is_not_undone_twice(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """一度取り消した操作は取り消し対象に戻らない（履歴を残す設計の副作用を潰す）"""
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id)
        await client.put(f"/api/members/{member.id}",
                         json=_member_payload(member, width=0.9),
                         cookies=auth_cookies)

        first = await client.post(f"/api/operation-logs/undo?project_id={project.id}",
                                  cookies=auth_cookies)
        assert first.json()["success"] is True
        second = await client.post(f"/api/operation-logs/undo?project_id={project.id}",
                                   cookies=auth_cookies)
        assert second.json()["success"] is False, "同じ操作を2回取り消せてしまう"
        assert "元に戻す操作がありません" in second.json()["message"]

    async def test_consecutive_undo_walks_back_through_history(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """連続 undo は1つずつ遡る（履歴を消さなくなっても Ctrl+Z が壊れない）"""
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id)

        await client.put(f"/api/members/{member.id}",
                         json=_member_payload(member, width=0.9),
                         cookies=auth_cookies)
        await client.put(f"/api/members/{member.id}",
                         json=_member_payload(member, width=1.2),
                         cookies=auth_cookies)

        first = await client.post(f"/api/operation-logs/undo?project_id={project.id}",
                                  cookies=auth_cookies)
        assert first.json()["success"] is True
        assert first.json()["restored_value"]["width"] == 0.9

        second = await client.post(f"/api/operation-logs/undo?project_id={project.id}",
                                   cookies=auth_cookies)
        assert second.json()["success"] is True, second.text
        assert second.json()["restored_value"]["width"] == 0.6

        rows = await _logs(async_db_session, project.id)
        assert [r.action_type for r in rows] == ["UPDATE", "UPDATE", "UNDO", "UNDO"]

    async def test_auto_adjust_rows_do_not_block_undo(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
        test_user: User,
    ):
        """自動追随（AUTO_ADJUST）の記録があっても Ctrl+Z が詰まらない

        人が寸法を1回直すと、接続する梁の追随が同時に記録される。
        これを取り消し候補に含めると「以後どれだけ押しても戻せません」になる。
        """
        from src.services.operation_log_service import log_operation

        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id)
        await client.put(f"/api/members/{member.id}",
                         json=_member_payload(member, width=0.9),
                         cookies=auth_cookies)
        # 人の操作より後に入る機械の記録
        await log_operation(
            async_db_session, user_id=test_user.id, project_id=project.id,
            action_type="AUTO_ADJUST", target_table="members",
            target_id=member.id, target_name="G1",
            old_value={"width": 1.0}, new_value={"width": 1.1},
        )

        resp = await client.post(f"/api/operation-logs/undo?project_id={project.id}",
                                 cookies=auth_cookies)
        assert resp.json()["success"] is True, resp.text
        assert resp.json()["restored_value"]["width"] == 0.6

    async def test_undo_refuses_locked_member_without_pretending(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """ロック後の取り消しは「戻せない」と言う（黙って何もせず成功と言わない）"""
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id)
        # ルート側の rollback で ORM インスタンスが expire するため、
        # ID は素の値として先に取り出しておく
        member_id, project_id = str(member.id), str(project.id)
        await client.put(f"/api/members/{member_id}",
                         json=_member_payload(member, width=0.9),
                         cookies=auth_cookies)

        await async_db_session.execute(
            text("UPDATE members SET is_locked = true WHERE id = :id"),
            {"id": member_id})
        await async_db_session.commit()

        resp = await client.post(f"/api/operation-logs/undo?project_id={project_id}",
                                 cookies=auth_cookies)
        assert resp.status_code == 200, resp.text
        assert resp.json()["success"] is False
        assert "ロック" in resp.json()["message"]

        width = (await async_db_session.execute(
            text("SELECT width FROM members WHERE id = :id"), {"id": member_id}
        )).scalar_one()
        assert width == 0.9, "ロック中の部材が書き戻されている"


class TestOrgScope:
    """他組織の履歴は見えない（存在も明かさない）"""

    async def test_other_org_history_is_404(
        self, client: AsyncClient, async_db_session, other_user: User,
        other_organization: Organization, test_user: User,
    ):
        project, floor = await _make_project(
            async_db_session, other_organization.id, other_user.id)
        member = await _make_member(async_db_session, floor.id)

        client.cookies.update(_cookies_for(other_user))
        put = await client.put(f"/api/members/{member.id}",
                               json=_member_payload(member, width=0.9))
        assert put.status_code == 200, put.text
        assert len(await _logs(async_db_session, project.id)) == 1

        client.cookies.clear()
        client.cookies.update(_cookies_for(test_user))
        resp = await client.get(f"/api/operation-logs?project_id={project.id}")
        assert resp.status_code == 404, "他組織の操作履歴が見えている"

    async def test_own_history_is_visible_with_user_email(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        project_floor, test_user: User,
    ):
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id)
        await client.put(f"/api/members/{member.id}",
                         json=_member_payload(member, width=0.9),
                         cookies=auth_cookies)

        resp = await client.get(f"/api/operation-logs?project_id={project.id}",
                                cookies=auth_cookies)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body) == 1
        assert body[0]["user_email"] == test_user.email
        assert body[0]["old_value"]["width"] == 0.6


class TestAppendOnly:
    """追記専用であることの機械確認"""

    SRC = Path(__file__).resolve().parents[1] / "src"

    def _python_sources(self):
        return [p for p in self.SRC.rglob("*.py") if "__pycache__" not in str(p)]

    @staticmethod
    def _code_without_docstring(path: Path) -> str:
        """モジュール先頭の説明文を除いた本文（説明文中の禁止語で誤検知しないため）"""
        import ast

        source = path.read_text(encoding="utf-8")
        doc = ast.get_docstring(ast.parse(source))
        return source.replace(doc, "", 1) if doc else source

    def test_no_delete_path_to_operation_logs_in_source(self):
        """operation_logs から行を消すコードがアプリ側に存在しない

        「取り消したら履歴も消す」実装に戻ると、誰が何を戻したかが追えなくなる。
        コメントではなく機械で禁じる（alembic の downgrade は
        テーブルごと落とす別経路なので src/ だけを見る）。
        """
        offenders = []
        for path in self._python_sources():
            lowered = self._code_without_docstring(path).lower()
            for needle in ("delete from operation_logs",
                           "truncate operation_logs",
                           "truncate table operation_logs",
                           "delete(operationlog",
                           "drop table operation_logs"):
                if needle in lowered:
                    offenders.append(f"{path}: {needle}")
        assert not offenders, (
            "operation_logs から記録を消す経路がある（監査ログは追記専用）: "
            + ", ".join(offenders))

    def test_service_does_not_create_the_table_on_the_fly(self):
        """テーブルは alembic が作る。書き込み時の CREATE TABLE を復活させない

        `CREATE TABLE IF NOT EXISTS` 方式は「書き込みが起きるまでテーブルが無い」＝
        制約も索引も無い表が黙って生える状態を生み、実際に開発DBから
        監査ログのテーブルが欠落していた。
        """
        service = self._code_without_docstring(
            self.SRC / "services" / "operation_log_service.py")
        assert "CREATE TABLE" not in service.upper()

    def test_table_is_defined_in_a_migration(self):
        """operation_logs を作る alembic migration が実在する"""
        versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
        hits = [p.name for p in versions.glob("*.py")
                if "operation_logs" in p.read_text(encoding="utf-8")]
        assert hits, "operation_logs を作る migration が無い"


class TestAuditFailureRollsBackTheChange:
    """記録できないなら変更も残さない"""

    async def test_member_update_is_rolled_back_when_the_log_fails(
        self, client: AsyncClient, auth_cookies: dict, async_db_session,
        project_floor, monkeypatch,
    ):
        """監査ログの書き込みが落ちたら寸法変更ごと巻き戻る（記録の無い変更を残さない）

        記録の失敗は模擬ではなく実際に INSERT を失敗させて起こす
        （log_operations を差し替えると、その中のロールバックまで消えてしまい
        「本当に巻き戻るのか」を検証したことにならない）。
        存在しない案件IDを載せて外部キー違反を起こす。
        """
        from src.api import members as members_api
        from src.services.operation_log_service import build_entry as real_build_entry

        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id)
        # ロールバックで ORM インスタンスが expire するため、ID を先に取り出しておく
        member_id, project_id = str(member.id), str(project.id)

        def _bad_entry(**kwargs):
            kwargs["project_id"] = uuid4()  # 存在しない案件＝外部キー違反
            return real_build_entry(**kwargs)

        monkeypatch.setattr(members_api, "build_entry", _bad_entry)

        resp = await client.put(f"/api/members/{member_id}",
                                json=_member_payload(member, width=0.9),
                                cookies=auth_cookies)
        assert resp.status_code == 500, resp.text

        width = (await async_db_session.execute(
            text("SELECT width FROM members WHERE id = :id"), {"id": str(member_id)}
        )).scalar_one()
        assert width == 0.6, "記録が残っていないのに寸法だけ変わっている"
        assert await _logs(async_db_session, project_id) == []


# Opening / Organization は fixture 経由でのみ使うが、型の意図を明示するため import 済み
_ = (Opening, Organization)


# =============================================================================
# 2026-08-03 段階4 是正の回帰網
# =============================================================================


class TestUndoDoesNotLieAboutWhatItRestored:
    """critical: undo が「戻しました」と言いながら戻していない状態を作らない

    実測（PROBE_A / PROBE_B）:
      - 一括更新で is_deleted=true にしたあと undo すると
        success=True・restored_value={'name': 'C-DEL'} が返るのに
        is_deleted は true のまま＝**その部材は数量から外れたまま**だった。
      - 階段の properties={'steps':15} を入れた直後の undo も success=True なのに
        properties は残ったままだった（旧値 NULL が内包表記で捨てられていた）。
    どちらも「戻した」形の UNDO 行が operation_logs に追記されるため、
    **監査記録そのものが事実と食い違う**（監査ログとして最悪の壊れ方）。
    """

    async def test_logical_delete_is_actually_restored(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """is_deleted=true の取り消しで、部材が数量に戻る"""
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id, name="C-DEL")

        resp = await client.patch(
            f"/api/floors/{floor.id}/members/bulk-update", cookies=auth_cookies,
            json={"member_ids": [str(member.id)], "updates": {"is_deleted": True}},
        )
        assert resp.status_code == 200, resp.text
        assert (await async_db_session.execute(
            text("SELECT is_deleted FROM members WHERE id = :id"),
            {"id": str(member.id)})).scalar_one() is True

        undo = await client.post("/api/operation-logs/undo",
                                 params={"project_id": str(project.id)},
                                 cookies=auth_cookies)
        assert undo.status_code == 200, undo.text
        body = undo.json()

        is_deleted = (await async_db_session.execute(
            text("SELECT is_deleted FROM members WHERE id = :id"),
            {"id": str(member.id)})).scalar_one()
        if body["success"]:
            assert is_deleted is False, (
                "『変更を元に戻しました』と言いながら is_deleted が戻っていない"
                "（その部材は数量から外れたまま）", body)
        else:
            # 戻せないなら戻せないと言う。どちらでもよいが、
            # 「成功と言いながら戻っていない」だけは許さない
            assert is_deleted is True

    async def test_null_old_value_is_restored_not_dropped(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """旧値が NULL の列（階段の properties）も戻す

        properties は階段の段数・蹴上＝**数量の入力**。
        「未設定だった」を復元できないと、undo 後も段型枠が計上され続ける。
        """
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id, name="ST-NULL")
        assert (await async_db_session.execute(
            text("SELECT properties FROM members WHERE id = :id"),
            {"id": str(member.id)})).scalar_one() is None

        resp = await client.put(
            f"/api/members/{member.id}", cookies=auth_cookies,
            json={**_member_payload(member), "properties": {"steps": 15}},
        )
        assert resp.status_code == 200, resp.text
        assert (await async_db_session.execute(
            text("SELECT properties FROM members WHERE id = :id"),
            {"id": str(member.id)})).scalar_one() == {"steps": 15, "human_modified": True}

        undo = await client.post("/api/operation-logs/undo",
                                 params={"project_id": str(project.id)},
                                 cookies=auth_cookies)
        assert undo.status_code == 200, undo.text
        body = undo.json()
        props = (await async_db_session.execute(
            text("SELECT properties FROM members WHERE id = :id"),
            {"id": str(member.id)})).scalar_one()
        if body["success"]:
            assert props is None, (
                "『元に戻しました』と言いながら properties が残っている"
                "（階段の段型枠が計上されたまま）", body)
        else:
            assert props == {"steps": 15}

    async def test_lock_toggle_is_refused_with_a_reason(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """ロックの掛け外しは「戻せない」と言って止まる（黙って成功と言わない）"""
        project, floor = project_floor
        member = await _make_member(async_db_session, floor.id, name="C-LOCK", formwork_area=6.84)

        resp = await client.patch(
            f"/api/floors/{floor.id}/members/bulk-update", cookies=auth_cookies,
            json={"member_ids": [str(member.id)], "updates": {"is_locked": True}},
        )
        assert resp.status_code == 200, resp.text

        undo = await client.post("/api/operation-logs/undo",
                                 params={"project_id": str(project.id)},
                                 cookies=auth_cookies)
        assert undo.status_code == 200, undo.text
        body = undo.json()
        assert body["success"] is False, body
        assert "戻せません" in body["message"], body


class TestBulkDeletePathsAreRecorded:
    """major: 部材が消える経路のうち、記録の無いものを無くす

    実測（PROBE_C）: 2階に部材2本を置いて階を削除 → operation_logs 0 件。
    『157本が2本になった、誰がやったか記録が無い』がゼネコン提出前提の積算で
    成立していた。
    """

    async def test_floor_delete_records_every_member(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """階の削除で、消えた部材が1本ずつ記録に残る"""
        project, floor = project_floor
        second = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.0)
        async_db_session.add(second)
        await async_db_session.commit()
        await _make_member(async_db_session, second.id, name="C2-1")
        await _make_member(async_db_session, second.id, name="C2-2")

        resp = await client.delete(f"/api/floors/{second.id}", cookies=auth_cookies)
        assert resp.status_code == 200, resp.text

        rows = await _logs(async_db_session, project.id)
        member_deletes = [r for r in rows
                          if r.target_table == "members" and r.action_type == "DELETE"]
        assert len(member_deletes) == 2, ("階の削除で消えた部材が記録に残っていない", rows)
        assert {r.target_name for r in member_deletes} == {"C2-1", "C2-2"}
        assert all(r.old_value and r.old_value.get("width") is not None
                   for r in member_deletes), "消えた部材の中身が残っていない"
        assert [r for r in rows
                if r.target_table == "floors" and r.action_type == "DELETE"], (
            "階そのものの削除が記録に残っていない")

    async def test_floor_delete_marks_recalculation(
        self, client: AsyncClient, auth_cookies: dict, async_db_session, project_floor,
    ):
        """記録の入口に相乗りしても「要再計算」は立つ（印を落としていない）"""
        project, floor = project_floor
        second = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.0)
        async_db_session.add(second)
        await async_db_session.commit()
        await _make_member(async_db_session, second.id, name="C2-1")

        resp = await client.delete(f"/api/floors/{second.id}", cookies=auth_cookies)
        assert resp.status_code == 200, resp.text

        stale_at = (await async_db_session.execute(
            text("SELECT calculation_stale_at FROM projects WHERE id = :p"),
            {"p": str(project.id)})).scalar_one()
        assert stale_at is not None, "階を削除したのに要再計算の印が立っていない"
