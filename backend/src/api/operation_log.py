"""操作ログ API（監査ログの閲覧と取り消し）

## 取り消しは履歴を消さない（2026-08-03 段階4-5）
旧実装は undo が成功すると **元の操作ログ行を DELETE** していた。
記録を消す取り消しは監査にならない（誰が何を戻したかが残らないどころか、
元の変更があった事実まで消える）。いまは元の行をそのまま残し、
取り消し自体を1件追記する（`action_type='UNDO'` + `undone_log_id` に対象を指す）。

そのため「直前の操作」は
  - 機械が入れた行（UNDO・自動追随 AUTO_ADJUST）ではない
  - まだ取り消されていない（自分を指す UNDO 行が無い）
最新の1件を選ぶ。連続 undo は引き続き効く。
戻し方が未実装の操作（削除・通り芯・補助項目）は候補から外さず
「戻せない」と明示して止める。飛ばして1つ前を戻すと、人が意図していない数量が黙って戻る。

operation_logs は追記専用。このファイルに DELETE / UPDATE 文を書かない
（機械確認: tests/test_operation_log.py::TestAppendOnly）。
"""
import logging
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import or_, select, text
from sqlalchemy import update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    require_member_role,
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.db.models import Member, Project, User
from src.db.queries.spatial_queries import MEMBER_WRITABLE_PREDICATE_M
from src.services.calculation_staleness import FACE_CLASS_FIELDS, FACE_CLASS_ONLY_KEY
from src.services.member_evidence_review import invalidate_source_input
from src.services.operation_log_service import (
    MEMBER_AUDIT_FIELDS,
    OPENING_AUDIT_FIELDS,
    build_entry,
    log_operations,
)

router = APIRouter()
logger = logging.getLogger(__name__)

ACTION_UNDO = "UNDO"
# 人の寸法変更に追随した自動調整（api/members.py が記録する）。
# 人の操作ではないので取り消しの対象にしない
ACTION_AUTO_ADJUST = "AUTO_ADJUST"

# undo が部材へ書き戻せる列。監査対象列（MEMBER_AUDIT_FIELDS）のうち、
# 幾何と整合が取れる寸法・位置・区分だけに限る。
# ここに無い列しか含まない古いログは「戻せない」と明示して返す
# （何も起きていないのに「元に戻しました」と言わない）
#
# 2026-08-03 段階4 是正: is_deleted を必ず含める。
#   旧実装はこの集合に is_deleted が無く、しかも下の内包表記が
#   `old[k] is not None` で **NULL の旧値を捨てていた**。その結果、
#   一括更新で is_deleted=true にした（＝その部材が数量から外れる）あとに undo すると
#   name だけが書き戻り rowcount>=1 になるので success=True『変更を元に戻しました』
#   を返しながら、is_deleted は true のまま＝数量は戻っていなかった（実測 PROBE_A）。
#   階段の properties も同じ理由で戻らなかった（旧値 NULL・実測 PROBE_B）。
#   2026-08-11 追加: bottom_face_policy（耐圧盤・土間の底面型枠の扱い）。
#   人が部材ごとに選ぶ入力で、A式/B式の両方が読む＝数量に直接効く。
#   監査対象に入れた以上、undo でも戻せなければ「元に戻しました」が再び嘘になる。
#   NULL（自動）へ戻すのも正当な旧値なので NOT NULL 集合には入れない
_UNDO_MEMBER_FIELDS = tuple(
    f for f in MEMBER_AUDIT_FIELDS
    if f in {"name", "width", "depth", "height", "pos_x", "pos_y", "pos_z",
             "formwork_type", "location_type", "is_confirmed", "needs_review",
             "review_reason", "properties", "is_deleted", "bottom_face_policy",
             # 面ごとの型枠の区分（2026-11-11）。NULL（指定なし）へ戻すのも正当な旧値
             "side_class", "bottom_class"}
)

# NOT NULL 列（src/db/models.Member）。記録された旧値が NULL の場合、
# ここへ NULL を書くと IntegrityError で落ちる。落とすのではなく
# 「その列は戻せない」と明示して止める（推測で既定値を入れない）。
_UNDO_MEMBER_NOT_NULL = frozenset({"name", "pos_x", "pos_y", "pos_z"})

# 戻し方が定義されていない監査対象列。**変更されていたら undo を通さない**。
#   type       … 部材種別。戻すと採用系統（A式/幾何B）ごと変わり数量が跳ねる
#   is_locked  … ロックの掛け外し。書込ガード自身が対象行を弾くので書き戻せない。
#                ロックボタンで人が明示的に外す操作であって Ctrl+Z の対象ではない
_UNDO_MEMBER_UNSUPPORTED_LABELS = {
    "type": "部材種別",
    "is_locked": "ロック状態",
}

# 開口も同じ考え方。列名は生SQLの SET 句に埋めるので、
# 必ずこの定数（＝記録側と同じ集合）から作った名前だけを使う
_UNDO_OPENING_FIELDS = tuple(
    f for f in OPENING_AUDIT_FIELDS
    if f in {"name", "type", "width", "height", "offset_x", "offset_z"}
)

# NOT NULL 列（src/db/models.Opening）。name だけ nullable
_UNDO_OPENING_NOT_NULL = frozenset({"type", "width", "height", "offset_x", "offset_z"})


def _changed_fields(old: dict, new: dict | None) -> set[str]:
    """記録から「実際に変わった列」を取り出す

    old_value / new_value はどちらも監査対象列の全体スナップショットなので、
    差分を取らないと「戻せない列が変わっていたのか」を判定できない。
    new_value が無い古い記録は、old にある列すべてが変わり得たものとして扱う
    （分からない側に倒して「戻した」と言わない）。
    """
    if not isinstance(new, dict):
        return set(old)
    return {k for k in old if k not in new or old[k] != new[k]}


def _unrestorable_reason(old: dict, new: dict | None, allowed: tuple[str, ...],
                         not_null: frozenset[str],
                         labels: dict[str, str]) -> str | None:
    """書き戻せない変更が含まれていれば、その理由の日本語を返す（無ければ None）

    「書き戻せた列が1つでもあれば成功」にすると、数量に効く列が戻っていないのに
    『変更を元に戻しました』と表示され、しかも監査ログに『戻した』形の UNDO 行が
    追記される＝**記録が事実と食い違う**。監査ログとして最悪の壊れ方なので、
    1列でも戻せないならこの操作そのものを断る。
    """
    changed = _changed_fields(old, new)
    blocked = sorted(changed - set(allowed))
    if blocked:
        names = "、".join(labels.get(f, f) for f in blocked)
        return f"この操作は元に戻せません（{names} の変更は取り消しに対応していません）"
    missing_not_null = sorted(f for f in changed & not_null if old.get(f) is None)
    if missing_not_null:
        names = "、".join(missing_not_null)
        return (f"この操作は元に戻せません"
                f"（{names} の変更前の値が記録に残っていません）")
    return None


async def verify_project_access(
    db: AsyncSession,
    project_id: UUID,
    org_id: UUID
) -> Project:
    """プロジェクトへのアクセス権限を検証 (IDOR対策)

    他組織のプロジェクトIDでも 404 を返す。「権限がない」(403) だと
    プロジェクトの存在自体が漏れるため、既存API（export/readiness/members）と
    同じく存在しないものとして扱う。
    """
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    return project


class OperationLog(BaseModel):
    """操作ログ"""
    id: str
    action_type: str  # UPDATE, INSERT, DELETE
    target_table: str  # members, openings
    target_id: str
    target_name: Optional[str] = None
    old_value: Optional[dict] = None
    new_value: Optional[dict] = None
    ai_instruction: Optional[str] = None
    user_email: str
    created_at: datetime


class UndoResult(BaseModel):
    """Undo結果"""
    success: bool
    message: str
    restored_value: Optional[dict] = None


@router.get("/operation-logs", response_model=list[OperationLog])
async def get_operation_logs(
    project_id: UUID,
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """操作履歴を取得

    テーブルは alembic（20260803_operation_logs）で作られる正式なもの。
    旧実装にあった「テーブルが無ければ空リスト」の握りつぶしは外した
    （履歴が無いのか、テーブルが無いのかが画面から区別できない＝新しい沈黙になる）。

    並び順は seq の降順。created_at の既定 now() は**トランザクション開始時刻**なので、
    一括更新のように1トランザクションで N 行入る操作では時刻が同値になり、
    時刻順だと画面の並びが実行順と食い違う。
    """
    await verify_project_access(db, project_id, org_id)

    # 利用者が削除されても履歴は残す（user_id は ON DELETE SET NULL）。
    # 内部結合のままだと、その履歴が一覧から黙って消える
    sql = text("""
        SELECT
            ol.id,
            ol.action_type,
            ol.target_table,
            ol.target_id,
            ol.target_name,
            ol.old_value,
            ol.new_value,
            ol.ai_instruction,
            COALESCE(u.email, '(削除された利用者)') as user_email,
            ol.created_at
        FROM operation_logs ol
        LEFT JOIN users u ON ol.user_id = u.id
        WHERE ol.project_id = :project_id
        ORDER BY ol.seq DESC
        LIMIT :limit
    """)

    result = await db.execute(sql, {"project_id": project_id, "limit": limit})
    rows = result.fetchall()

    return [
        OperationLog(
            id=str(row.id),
            action_type=row.action_type,
            target_table=row.target_table,
            target_id=str(row.target_id),
            target_name=row.target_name,
            old_value=row.old_value,
            new_value=row.new_value,
            ai_instruction=row.ai_instruction,
            user_email=row.user_email,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post("/operation-logs/undo", response_model=UndoResult)
async def undo_last_operation(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
    # 作業系ルートの役割チェック（2026-08-11）。閲覧専用ユーザーが
    # 取込・積算・undo・座標補正・タスク中止を実行できる状態だった
    _role=Depends(require_member_role)
):
    """直前の操作を元に戻す（履歴は消さず、取り消しを1件追記する）"""
    # 他組織のプロジェクトを起点にした部材書き換えを遮断する（DB更新の前に検証する）
    await verify_project_access(db, project_id, org_id)

    # 「人が行った操作」のうち、まだ取り消されていない最新の1件。
    #
    # 取り消しで元の行を消さなくなったので、対象の絞り込みをここで明示する
    # （消して辻褄を合わせない）。除くのは機械が入れた行だけ:
    #   - UNDO        … 取り消しの取り消しは別の話（二重取り消しも防ぐ）
    #   - AUTO_ADJUST … 人の寸法変更に追随した自動調整。人の操作1回につき必ず付いてくるので、
    #                   候補に入れると寸法を1回直すたびに Ctrl+Z が「戻せません」で詰まる
    # 人が行った操作で戻し方が未実装のもの（通り芯・補助項目・削除）は候補に残し、
    # 「これは戻せない」と明示して止める。飛ばして1つ前を戻すと、
    # 人が意図していない数量が黙って戻る（それが一番危ない）
    #
    # 順序は seq（挿入順）で決める＝created_at は now()＝
    # トランザクション開始時刻なので、一括更新では同値になり順序が定まらない
    sql = text("""
        SELECT id, action_type, target_table, target_id, target_name,
               old_value, new_value
        FROM operation_logs ol
        WHERE ol.project_id = :project_id
          AND ol.action_type NOT IN (:undo, :auto)
          AND NOT EXISTS (
              SELECT 1 FROM operation_logs u WHERE u.undone_log_id = ol.id
          )
        ORDER BY ol.seq DESC
        LIMIT 1
    """)
    result = await db.execute(sql, {"project_id": project_id,
                                    "undo": ACTION_UNDO, "auto": ACTION_AUTO_ADJUST})
    row = result.fetchone()

    if not row:
        return UndoResult(success=False, message="元に戻す操作がありません")

    async def _append_undo_log(old_value: dict | None, new_value: dict | None,
                               face_class_only: bool = False) -> None:
        """取り消しを1件追記する（元の行は残したまま）"""
        await log_operations(db, [{**build_entry(
            user_id=current_user.id,
            project_id=project_id,
            action_type=ACTION_UNDO,
            target_table=row.target_table,
            target_id=row.target_id,
            target_name=row.target_name,
            old_value=old_value,
            new_value=new_value,
            undone_log_id=row.id,
        ), FACE_CLASS_ONLY_KEY: face_class_only}])

    try:
        if row.action_type == "UPDATE" and row.old_value:
            old = row.old_value
            class_only_undo = False
            if row.target_table == "members":
                # 「戻せない変更が混ざっていないか」を先に見る。
                # 戻せる列だけ書き戻して success=True にすると、数量に効く列
                # （is_deleted・properties 等）が戻っていないのに『元に戻しました』と
                # 表示され、監査ログにも『戻した』行が残る（2026-08-03 実測の欠陥）
                blocked = _unrestorable_reason(
                    old, row.new_value, _UNDO_MEMBER_FIELDS,
                    _UNDO_MEMBER_NOT_NULL, _UNDO_MEMBER_UNSUPPORTED_LABELS)
                if blocked:
                    return UndoResult(success=False, message=blocked)

                # NULL の旧値も書き戻す（`is not None` で捨てると
                # 「変更前は未設定だった」が復元されない）
                restore = {k: old[k] for k in _UNDO_MEMBER_FIELDS if k in old}
                if not restore:
                    return UndoResult(
                        success=False,
                        message="この操作は元に戻せません（戻せる項目が記録にありません）")

                # Undo restores input values, never a historical drawing attestation.
                current = (await db.execute(select(Member).where(Member.id == row.target_id)
                           .execution_options(populate_existing=True))).scalar_one_or_none()
                # 今の値と比べて、戻ることで変わるのが面ごとの型枠の区分だけか（要確認の印と理由の文は、
                # 保存のたびに書き直される付随の項目）。区分は面積を変えないので、区分だけを戻す時は
                # 入力の確認を外さず、要再計算の印も付けない（区分を付けた時と同じ扱い。2026-11-11 レビュー）
                if current is not None:
                    def same(key, value):
                        now = getattr(current, key, None)
                        now = getattr(now, "value", now)
                        if key == "properties":
                            # 人が保存した印（human_modified）は保存のたびに付く。数量の入力ではない
                            strip = lambda raw: {k: v for k, v in (raw or {}).items() if k != "human_modified"}
                            return strip(now) == strip(value)
                        return now == value

                    differing = {key for key, value in restore.items() if not same(key, value)}
                    class_only_undo = (bool(differing & FACE_CLASS_FIELDS)
                                       and differing <= FACE_CLASS_FIELDS | {"needs_review", "review_reason"})
                if current is not None and not class_only_undo:
                    restored_context = {"ai_extracted": current.ai_extracted,
                                        "source_drawing_id": current.source_drawing_id,
                                        "properties": current.properties, **restore}
                    if invalidate_source_input(restored_context):
                        restore["properties"] = restored_context["properties"]
                        restore["is_confirmed"] = False

                # ロック中・承認済みの部材へは書き戻さない
                # （書込ガードは常に「人手ロック OR 承認ロック」の OR・段階4-4 の契約）。
                # ORM の update を使うのは型枠区分が enum 列のため（文字列を安全に渡せる）
                updated = await db.execute(
                    sa_update(Member)
                    .where(
                        Member.id == row.target_id,
                        or_(Member.is_locked.is_(False), Member.is_locked.is_(None)),
                        or_(Member.is_locked_by_approval.is_(False),
                            Member.is_locked_by_approval.is_(None)),
                    )
                    .values(**restore)
                    .execution_options(synchronize_session=False)
                )
            elif row.target_table == "openings":
                # 部材と同じ規約（戻せない変更が混ざっていたら断る・NULL も戻す）。
                # 開口の name/type/width/height/offset は全て監査対象＝戻せる列なので
                # blocked は通常 None だが、記録側に列が増えた時にここが先に落ちる
                blocked = _unrestorable_reason(
                    old, row.new_value, _UNDO_OPENING_FIELDS,
                    _UNDO_OPENING_NOT_NULL, {})
                if blocked:
                    return UndoResult(success=False, message=blocked)

                restore = {k: old[k] for k in _UNDO_OPENING_FIELDS if k in old}
                if not restore:
                    return UndoResult(
                        success=False,
                        message="この操作は元に戻せません（戻せる項目が記録にありません）")

                # 開口の属する部材がロック中なら戻さない（開口は面積を控除する側なので、
                # 戻すと確定済みの数量が動く）
                assignments = ", ".join(f"{k} = :{k}" for k in restore)
                updated = await db.execute(text(f"""
                    UPDATE openings o SET {assignments}
                    FROM members m
                    WHERE o.id = :id AND o.member_id = m.id
                      AND {MEMBER_WRITABLE_PREDICATE_M}
                """), {"id": row.target_id, **restore})
            else:
                return UndoResult(
                    success=False,
                    message=f"{row.target_table} の変更の取り消しは未実装です")

            if not updated.rowcount:
                await db.rollback()
                return UndoResult(
                    success=False,
                    message="この部材はロック（または承認）されているため戻せません")

            await _append_undo_log(old_value=row.new_value, new_value=restore,
                                   face_class_only=class_only_undo)
            return UndoResult(success=True, message="変更を元に戻しました",
                              restored_value=restore)

        elif row.action_type == "INSERT":
            # 挿入を元に戻す（削除）。ロック中の部材・ロック中の部材に属する開口は消さない
            if row.target_table == "members":
                delete_sql = text(f"""
                    DELETE FROM members m
                    WHERE m.id = :id AND {MEMBER_WRITABLE_PREDICATE_M}
                """)
            elif row.target_table == "openings":
                delete_sql = text(f"""
                    DELETE FROM openings o
                    USING members m
                    WHERE o.id = :id AND o.member_id = m.id
                      AND {MEMBER_WRITABLE_PREDICATE_M}
                """)
            else:
                # 監査ログには他テーブル（通り芯・補助項目）の追加も入る。
                # 消し方が定義されていないものを消さない
                return UndoResult(
                    success=False,
                    message=f"{row.target_table} の追加の取り消しは未実装です")

            deleted = await db.execute(delete_sql, {"id": row.target_id})
            if not deleted.rowcount:
                await db.rollback()
                return UndoResult(
                    success=False,
                    message="対象が見つからないか、ロックされているため取り消せません")

            await _append_undo_log(old_value=row.new_value, new_value=None)
            return UndoResult(success=True, message="追加を取り消しました")

        elif row.action_type == "DELETE" and row.old_value:
            # 削除の取り消し（復元）は未実装。
            # 「復元したつもりで別IDの部材が生える」方が数量として危ないので、
            # できないことは「できない」と言う
            return UndoResult(success=False, message="削除の取り消しは未実装です")

        return UndoResult(success=False, message="この操作は元に戻せません")

    except HTTPException:
        raise
    except Exception:
        await db.rollback()
        logger.exception("操作の取り消しに失敗: project_id=%s", project_id)
        return UndoResult(
            success=False,
            message="取り消しを完了できませんでした。時間をおいて再実行し、解決しない場合は管理者に連絡してください。",
        )


from src.services.operation_log_service import log_operation  # noqa: F401
