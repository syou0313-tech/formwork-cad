"""確定の後の書込の守り（2026-11-15・反省の台帳 21・完成の条件 4「失わない」）。

本物の get_db は要求の終わりで確定せずに閉じるので、確定（db.commit()・確定する部品）の後に書いて確定しない変更は消える
（2026-11-14 の答えの API: 操作の記録 log_operations が確定した後に要再計算の印を立て、印が消えていた）。

backend/src/api の関数を構文木で洗い出し（tests/commit_order_scan.py）、
- 決まり 1: 確定の後の書込に、その後の確定が無い関数は 0。
- 決まり 2: 書く入口（PUT・POST・PATCH・DELETE）は、自分で確定するか、確定する部品を呼ぶ。
- 許しの一覧 RELIES_ON: 自分では db.commit() を呼ばず、確定する部品に頼る関数。理由と頼る部品を書く。今の洗い出しと
  一覧が食い違えば落ちる（足す時は理由を書いて足す）。
- 頼る部品 COMMITTING_PARTS は、それぞれ「確定する事」の試験を持つ（別の取引で読み直して、呼ぶ側の変更ごと残る）。
直す前の答えの API（4201810 の watch.py）を当てると、決まり 1 で落ちる（試験 test_the_rule_catches_the_old_answer_order）。
"""
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select, text

from src.db.models import Drawing, MemberSchedule, OperationLog, Project
from tests.commit_order_scan import scan, writes_after_commit, writing_entries_without_commit, callee_commits

API = Path(__file__).resolve().parents[1] / "src" / "api"

# 確定する部品（呼べば、呼ぶ側の変更ごと確定する）→ 何か。各部品に test_part_commits__<名前> がある事を下で確かめる
COMMITTING_PARTS = {
    "log_operations": "操作の記録を追記し、呼ぶ側の変更ごと commit する（operation_log_service）",
    "log_org_event": "組織の記録を追記し、呼ぶ側の変更ごと commit する（operation_log_service）",
    "delete_record_and_files": "図面の行を消して commit し、失敗なら原本を戻す（DrawingService）",
    "save_extracted": "断面リストの行を保存して commit する（MemberScheduleService）",
    "execute_action": "AI 窓口の操作を行い、成功なら commit・失敗なら rollback（AIAgentService）",
    "_set_password": "新しいパスワードを置き、その人の更新用の通行証を消し、呼ぶ側の変更ごと commit する（auth_passwords）",
}

_LOG = "操作の記録（log_operations）が、部材・設定の変更と記録を同じ取引で確定する"
# 許しの一覧: 関数 → (頼る部品, 理由)
RELIES_ON = {
    "ai_agent_api:execute_action": ("execute_action", "入力の印の取り消し（flush）と操作を、AI 窓口の操作の確定で一緒に残す"),
    "drawings:delete_drawing": ("delete_record_and_files", "照合の印の取り消しを、図面の行の削除と同じ取引で確定する"),
    "face_classes:put_face_classes": ("log_operations", _LOG),
    "floors:delete_floor": ("log_operations", _LOG),
    "grids:bulk_create_grids": ("log_operations", _LOG),
    "grids:create_grid": ("log_operations", _LOG),
    "grids:delete_grid": ("log_operations", _LOG),
    "grids:update_grid": ("log_operations", _LOG),
    "member_schedules:apply_selected_schedule": ("log_operations", _LOG + "。断面の反映と要再計算の印を残す"),
    "members:bulk_create_members": ("log_operations", _LOG),
    "members:bulk_update_members": ("log_operations", _LOG),
    "members:create_member": ("log_operations", _LOG),
    "members:update_member": ("log_operations", _LOG),
    "openings:bulk_create_openings": ("log_operations", _LOG),
    "openings:create_opening": ("log_operations", _LOG),
    "openings:delete_opening": ("log_operations", _LOG),
    "openings:update_opening": ("log_operations", _LOG),
    "projects:approve_project": ("log_operations", _LOG),
    "projects:confirm_drawing_coverage": ("log_operations", _LOG),
    "projects:delete_project": ("log_org_event", "案件の削除と組織の記録を同じ取引で確定する（記録に失敗したら削除も戻る）"),
    "projects:revoke_approval": ("log_operations", _LOG),
    "reading_review:dismiss_label": ("log_operations", _LOG),
    "reading_review:restore_label": ("log_operations", _LOG),
    "wall_answers:put_wall_answers": ("log_operations", _LOG + "。要再計算の印は記録より前に立てる"),
    "watch:put_watch_answers": ("log_operations", _LOG + "。要再計算の印は記録より前に立てる（9fb4039）"),
}


def _reports():
    return scan(API, set(COMMITTING_PARTS))


def test_no_write_after_the_last_commit_in_the_api():
    assert writes_after_commit(_reports()) == {}


def test_writing_entries_commit_themselves_or_call_a_committing_part():
    assert writing_entries_without_commit(_reports()) == {}


def test_reliance_on_committing_parts_is_listed_with_a_reason():
    """自分では確定せず、確定する部品に頼る関数の一覧が、許しの一覧と同じ（足す時は理由を書いて足す）"""
    found = {key: parts for key, parts in callee_commits(_reports(), set(COMMITTING_PARTS)).items()}
    assert {key: {part} for key, (part, _reason) in RELIES_ON.items()} == found
    assert all(reason.strip() for _part, reason in RELIES_ON.values())


def test_every_committing_part_has_a_commit_test():
    missing = [name for name in COMMITTING_PARTS if f"test_part_commits__{name}" not in globals()]
    assert missing == []


def test_the_rule_catches_the_old_answer_order(tmp_path):
    """直す前の答えの API（4201810）の形: 記録（確定）の後に要再計算の印を立て、その後に確定が無い → 決まり 1 で見つかる"""
    (tmp_path / "watch.py").write_text('''
from fastapi import APIRouter
router = APIRouter()

@router.put("/projects/{project_id}/watch/answers")
async def put_watch_answers(project_id, db):
    project.settings = {"watch_answers": {}}
    await db.flush()
    await log_operations(db, [])
    project.calculation_stale_at = await mark_stale(db, project_id, "最下階の柱の答え")
    return {}
''')
    found = writes_after_commit(scan(tmp_path, set(COMMITTING_PARTS)))
    assert list(found) == ["watch:put_watch_answers"]
    assert {event.what for event in found["watch:put_watch_answers"]} == {"mark_stale", "project.calculation_stale_at="}


# ---------------------------------------------------------------------------------------------
# 頼る部品が確定する事（呼ぶ側の変更を、別の取引で読み直して確かめる）
# ---------------------------------------------------------------------------------------------
async def _project(db, organization, user, name):
    project = Project(id=uuid4(), name=name, organization_id=organization.id, created_by=user.id)
    db.add(project)
    await db.commit()
    return project


async def test_part_commits__log_operations(async_db_session, read_back, test_organization, test_user):
    from src.services.operation_log_service import build_entry, log_operations

    db = async_db_session
    project = await _project(db, test_organization, test_user, "記録の前")
    project.name = "記録の後"
    await db.flush()
    await log_operations(db, [build_entry(user_id=test_user.id, project_id=project.id, action_type="SETTINGS_UPDATE",
                                          target_table="projects", target_id=project.id, target_name=project.name)])
    async with read_back() as other:
        assert (await other.get(Project, project.id)).name == "記録の後"
        assert (await other.execute(select(OperationLog).where(OperationLog.project_id == project.id))).scalars().all()


async def test_part_commits__log_org_event(async_db_session, read_back, test_organization, test_user):
    from src.services.operation_log_service import log_org_event

    db = async_db_session
    project = await _project(db, test_organization, test_user, "組織の記録の前")
    project.name = "組織の記録の後"
    await db.flush()
    await log_org_event(db, organization_id=test_organization.id, user_id=test_user.id, action_type="PROJECT_DELETE",
                        project_id=project.id, project_name=project.name, detail={"note": "試験"})
    async with read_back() as other:
        assert (await other.get(Project, project.id)).name == "組織の記録の後"
        count = (await other.execute(text("SELECT count(*) FROM org_audit_logs WHERE organization_id = :o"),
                                     {"o": test_organization.id})).scalar_one()
        assert count == 1


async def test_part_commits__delete_record_and_files(async_db_session, read_back, test_organization, test_user, tmp_path):
    from src.services.drawing_service import DrawingService

    db = async_db_session
    project = await _project(db, test_organization, test_user, "図面の削除")
    original = tmp_path / "plan.pdf"
    original.write_bytes(b"%PDF-1.4 test")
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="plan.pdf", mime="application/pdf", size_bytes=13,
                      page_count=1, path=str(original), content_sha256="abc")
    db.add(drawing)
    await db.commit()
    project.settings = {"drawing_coverage_review": {"checked": False}}
    await db.flush()
    await DrawingService.delete_record_and_files(db, drawing)
    async with read_back() as other:
        assert await other.get(Drawing, drawing.id) is None
        assert (await other.get(Project, project.id)).settings == {"drawing_coverage_review": {"checked": False}}
    assert not original.exists()


async def test_part_commits__save_extracted(async_db_session, read_back, test_organization, test_user):
    from src.services.member_schedule_service import MemberScheduleService

    db = async_db_session
    project = await _project(db, test_organization, test_user, "断面リスト")
    await MemberScheduleService.save_extracted(db, project.id, [
        {"symbol": "G1", "member_type": "GIR", "width_mm": 400, "depth_mm": 700, "confidence": 0.9}], source_page=1)
    async with read_back() as other:
        rows = (await other.execute(select(MemberSchedule).where(MemberSchedule.project_id == project.id))).scalars().all()
        assert [row.symbol for row in rows] == ["G1"]


async def test_part_commits__execute_action(async_db_session, read_back, test_organization, test_user):
    from src.db.models import Floor, Member
    from src.services.ai_agent import ActionPlan, ActionType, AIAgentService

    db = async_db_session
    project = await _project(db, test_organization, test_user, "AI 窓口")
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    await db.commit()
    member = Member(id=uuid4(), floor_id=floor.id, name="C1", type="COL", width=0.6, depth=0.6, height=3.0,
                    pos_x=0.0, pos_y=0.0, pos_z=1.5)
    db.add(member)
    await db.commit()
    plan = ActionPlan(action_type=ActionType.UPDATE, target_table="members", target_id=member.id, target_name="C1",
                      field="width", old_value="0.6", new_value="0.7", description="幅を変える", sql_preview=None)
    result = await AIAgentService.execute_action(db, test_user.id, project.id, plan)
    assert result["success"], result
    async with read_back() as other:
        assert (await other.get(Member, member.id)).width == 0.7


async def test_part_commits___set_password(async_db_session, read_back, test_organization, test_user):
    """呼ぶ側が立てた再設定の印の used_at も、パスワードの変更・通行証の失効と同じ取引で残る"""
    from datetime import datetime, timedelta

    from fastapi import Response

    from src.api.auth_passwords import _set_password
    from src.core.security import verify_password
    from src.db.models import PasswordResetToken, User

    db = async_db_session
    version = test_user.token_version or 0
    now = datetime.utcnow()
    record = PasswordResetToken(
        id=uuid4(), organization_id=test_organization.id, user_id=test_user.id, issued_by=test_user.id,
        token_hash="0" * 64, token_version=version, expires_at=now + timedelta(minutes=30), created_at=now)
    db.add(record)
    await db.commit()
    record.used_at = now
    await _set_password(db, test_user, "New-Password-2026", Response())
    async with read_back() as other:
        assert (await other.get(PasswordResetToken, record.id)).used_at is not None
        user = await other.get(User, test_user.id)
        assert verify_password("New-Password-2026", user.hashed_password)
