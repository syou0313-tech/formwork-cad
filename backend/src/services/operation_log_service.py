"""操作ログ（監査ログ）記録サービス

「誰が・いつ・何を・いくつからいくつへ直したか」を operation_logs へ **追記**する。
ゼネコンへ出す数字を扱う製品なので、人が数量に触った事実が残らない経路を作らない。

## 追記専用（append-only）
- このモジュールは INSERT しか出さない。UPDATE / DELETE を書かない
- 取り消し（undo）も元の行を消さず、取り消しを1件追記して表す
  （履歴を消す取り消しは監査にならない）
- テーブル定義の正典は alembic `20260803_operation_logs` と `db/models.OperationLog`。
  旧実装はここで `CREATE TABLE IF NOT EXISTS` を毎回投げていたが、
  「書き込みが起きるまでテーブルが存在しない」＝制約も索引も無い表が黙って生える
  状態だったので削除した（2026-08-03 段階4-5）

## 記録に失敗したら、変更ごと巻き戻す
log_operations() が commit を担う。呼び出し側は
「値の書き換え → flush → log_operations()」の順に並べることで、
**変更と記録が同じトランザクション**で確定する。
記録に失敗した場合はロールバックして 500 を返す（記録の無い変更を DB に残さない）。
"""
import logging
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.error_handlers import is_concurrent_db_error
from src.services.calculation_staleness import mark_stale_for_log_entries

logger = logging.getLogger(__name__)

# old_value / new_value は JSONB。型を明示しないと asyncpg に dict がそのまま渡り
#   asyncpg.exceptions.DataError: 'dict' object has no attribute 'encode'
# で **記録そのものが失敗する**（2026-08-03 実測。text() は列の型を知らないため、
# SQLAlchemy が dict → JSON 文字列へ変換する経路が働いていなかった）。
# 変更前後の値を渡す呼び出しはこれに当たって監査ログを1件も残せていなかった。
_INSERT_SQL = text("""
    INSERT INTO operation_logs
    (user_id, project_id, action_type, target_table, target_id,
     target_name, old_value, new_value, ai_instruction, undone_log_id)
    VALUES
    (:user_id, :project_id, :action_type, :target_table, :target_id,
     :target_name, :old_value, :new_value, :ai_instruction, :undone_log_id)
""").bindparams(
    bindparam("old_value", type_=JSONB),
    bindparam("new_value", type_=JSONB),
)

_AUDIT_WRITE_FAILED = (
    "変更を記録できなかったため保存を取り消しました。時間をおいて再実行してください"
)


def build_entry(
    *,
    user_id: UUID | None,
    project_id: UUID,
    action_type: str,
    target_table: str,
    target_id: UUID | None,
    target_name: str | None = None,
    old_value: dict | None = None,
    new_value: dict | None = None,
    ai_instruction: str | None = None,
    undone_log_id: UUID | None = None,
) -> dict:
    """1件ぶんの記録を組み立てる（列の取りこぼしを1箇所で防ぐ）"""
    return {
        "user_id": user_id,
        "project_id": project_id,
        "action_type": action_type,
        "target_table": target_table,
        "target_id": target_id,
        "target_name": target_name,
        "old_value": old_value,
        "new_value": new_value,
        "ai_instruction": ai_instruction,
        "undone_log_id": undone_log_id,
    }


async def log_operations(db: AsyncSession, entries: list[dict]) -> None:
    """複数件をまとめて追記し、呼び出し側の変更ごと commit する

    一括更新は N 件ぶんの記録が要る。1件ずつ commit すると
    「途中まで記録されて途中で落ちる」状態が作れてしまうので、
    N 件の追記と元の変更を1トランザクションで確定させる。

    entries が空でも commit する（呼び出し側の変更を確定させるため）。

    ## 「要再計算」の印もここで立てる（2026-08-03 段階4-6）
    記録の入口に相乗りすることで、ルートごとに書いて回らなくても
    「入力が変わったのに再計算していない」を大半の経路で取りこぼさない。
    印を立てる UPDATE も同じトランザクションなので、
    そのルートに関しては「部材は消えたのに印は立っていない」が起きない。
    どのテーブルを数量の入力とみなすかは calculation_staleness.QUANTITY_INPUT_TABLES。

    ## ⚠ ここは choke point ではない（2026-08-03 段階4 是正）
    旧版のこの docstring には「数量に触る API は全て…に揃っている＝
    **記録されない数量変更は存在しない**」と書かれていたが、**これは偽だった**。
    実測（PROBE_C）で階の削除は operation_logs 0 件、スナップショット復元と
    AI 取込の置き換えも記録なしだった。誤った不変条件をコメントで固定するのは、
    無いより有害（新しい書込ルートを足す人が「ここを通せば載る」と誤解する）。

    現在は上記3経路にも log_operations を通したが、**構造的な保証ではない**。
    ORM の cascade・生 SQL の DELETE・celery タスク内の直接書込は
    この関数を通らずに数量を変えられる。新しい書込ルートを足すときは、
    この関数を呼ぶ責任が呼び出し側にある。
    機械確認は tests/test_operation_log.py の走査テスト（数量に効く代表ルートが
    記録を残すこと）で行う。ここを「全部通る」と書き直さないこと。
    """
    try:
        if entries:
            # executemany（1文 + パラメータ配列）。JSONB のバインド型は _INSERT_SQL で指定済み。
            # 下線で始まる項目は、書いた側が要再計算の判定へ渡す印（FACE_CLASS_ONLY_KEY）。表には書かない
            await db.execute(_INSERT_SQL, [
                {key: value for key, value in entry.items() if not key.startswith("_")} for entry in entries])
            await mark_stale_for_log_entries(db, entries)
        await db.commit()
    except HTTPException:
        raise
    except Exception as exc:
        await db.rollback()
        # 別の操作との競合は監査の失敗ではない。そのまま上へ出して 409 にする
        if is_concurrent_db_error(exc):
            raise
        logger.exception("監査ログを記録できなかったため変更を取り消しました (%d 件)",
                         len(entries))
        raise HTTPException(status_code=500, detail=_AUDIT_WRITE_FAILED)


# 組織スコープの監査証跡（org_audit_logs・2026-08-06 S6）。
# operation_logs と違い projects へ FK を張らない＝案件削除（CASCADE）後も残る。
# detail の JSONB バインド型指定は _INSERT_SQL と同じ理由（asyncpg に dict が
# そのまま渡ると記録そのものが失敗する）
_ORG_INSERT_SQL = text("""
    INSERT INTO org_audit_logs
    (organization_id, user_id, action_type, project_id, project_name, detail)
    VALUES
    (:organization_id, :user_id, :action_type, :project_id, :project_name, :detail)
""").bindparams(
    bindparam("detail", type_=JSONB),
)

# 案件削除の記録種別。閲覧側（api/audit.py）と INSERT 側で同じ文字列を使う
ACTION_PROJECT_DELETE = "PROJECT_DELETE"


async def log_org_event(
    db: AsyncSession,
    *,
    organization_id: UUID,
    user_id: UUID | None,
    action_type: str,
    project_id: UUID | None = None,
    project_name: str | None = None,
    detail: dict | None = None,
) -> None:
    """組織スコープの監査イベントを追記し、呼び出し側の変更ごと commit する

    契約は log_operations と同じ:
    呼び出し側は「変更（例: 案件の削除）→ flush → log_org_event()」の順に並べ、
    **変更と記録を同じトランザクション**で確定させる。
    記録に失敗した場合はロールバックして 500 を返す
    （記録の無い削除を DB に残さない＝挿入失敗なら削除も取り消される）。
    """
    try:
        await db.execute(_ORG_INSERT_SQL, {
            "organization_id": organization_id,
            "user_id": user_id,
            "action_type": action_type,
            "project_id": project_id,
            "project_name": project_name,
            "detail": detail,
        })
        await db.commit()
    except HTTPException:
        raise
    except Exception:
        await db.rollback()
        logger.exception("組織監査ログを記録できなかったため変更を取り消しました (%s)",
                         action_type)
        raise HTTPException(status_code=500, detail=_AUDIT_WRITE_FAILED)


async def log_operation(
    db: AsyncSession,
    user_id: UUID,
    project_id: UUID,
    action_type: str,
    target_table: str,
    target_id: UUID,
    target_name: str = None,
    old_value: dict = None,
    new_value: dict = None,
    ai_instruction: str = None,
    undone_log_id: UUID = None,
):
    """操作を1件ログに記録する（既存呼び出しと同じ入口）"""
    await log_operations(db, [build_entry(
        user_id=user_id,
        project_id=project_id,
        action_type=action_type,
        target_table=target_table,
        target_id=target_id,
        target_name=target_name,
        old_value=old_value,
        new_value=new_value,
        ai_instruction=ai_instruction,
        undone_log_id=undone_log_id,
    )])


# ============================================================
# 変更前後の値をそろえて取るためのスナップショット
# ============================================================

# 部材のうち **数量・金額に効く列**。ここに無い列を記録しても監査の役に立たないし、
# 逆にここが欠けると「面積が変わったのに前後の値が分からない」記録になる。
# undo（api/operation_log.py）が書き戻せる列はこの部分集合。
MEMBER_AUDIT_FIELDS = (
    "name", "type", "width", "depth", "height",
    "pos_x", "pos_y", "pos_z",
    "formwork_type", "location_type",
    "is_confirmed", "is_locked", "is_deleted", "needs_review", "review_reason",
    "properties",
    "source_drawing_id", "source_page", "source_bbox",
    "grid_id_x", "grid_id_y", "offset_x", "offset_y", "offset_z",
    # 底面型枠の扱い（S3・耐圧盤/土間で人が選ぶ・2026-08-11 追加）。
    # 数量に直接効く（A式 _calc_slab は底面を 0 にし、B式は is_excluded_bottom で
    # 集計から外す）のに監査対象から漏れており、変更が記録されないだけでなく
    # undo が「元に戻しました」と言いながらこの列を戻していなかった
    "bottom_face_policy",
    # 面ごとの型枠の区分（2026-11-11）。面積は変えないが、内訳のどの行へ入るか＝金額に効く
    "side_class", "bottom_class",
)

OPENING_AUDIT_FIELDS = ("name", "type", "width", "height", "offset_x", "offset_z",
                        "shape", "diameter", "area")

GRID_AUDIT_FIELDS = ("axis_type", "label", "coordinate")


def plain_value(value):
    """JSONB に入れられる素の値へ落とす（Enum・UUID・数値・dict）"""
    if value is None or isinstance(value, (bool, int, float, str, dict, list)):
        return value
    if hasattr(value, "value"):  # Enum
        return value.value
    return str(value)


def _snapshot(obj, fields: tuple[str, ...]) -> dict:
    return {f: plain_value(getattr(obj, f, None)) for f in fields}


def member_snapshot(member, fields: tuple[str, ...] = MEMBER_AUDIT_FIELDS) -> dict:
    """部材の監査対象列を辞書にする（変更前・変更後で同じ関数を使う）"""
    return _snapshot(member, fields)


def opening_snapshot(opening) -> dict:
    return _snapshot(opening, OPENING_AUDIT_FIELDS)


def grid_snapshot(grid) -> dict:
    return _snapshot(grid, GRID_AUDIT_FIELDS)
