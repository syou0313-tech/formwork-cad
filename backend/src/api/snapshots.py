"""
スナップショット API (認証・IDOR対策済み)
"""
import logging
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_snapshot_project_editable,
)
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Member, Project, Snapshot, User
from src.services.calculation_staleness import mark_stale
from src.services.operation_log_service import build_entry, log_operations

router = APIRouter()
logger = logging.getLogger(__name__)


class SnapshotCreate(BaseModel):
    """スナップショット作成リクエスト

    data を省略（または空 dict）した場合はサーバ側で現在のプロジェクト状態を
    完全シリアライズして保存する（推奨・通り芯/開口/型枠区分を含む完全版）。
    """
    name: str
    description: str | None = None
    data: dict | None = None


class SnapshotResponse(BaseModel):
    """スナップショットレスポンス"""
    id: UUID
    project_id: UUID
    name: str
    description: str | None
    created_at: datetime


async def verify_project_access(
    db: AsyncSession,
    project_id: UUID,
    org_id: UUID
) -> Project:
    """プロジェクトへのアクセス権限を検証 (IDOR対策)"""
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()

    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")

    return project


async def verify_snapshot_access(
    db: AsyncSession,
    snapshot_id: UUID,
    org_id: UUID
) -> Snapshot:
    """スナップショットへのアクセス権限を検証 (IDOR対策)"""
    from sqlalchemy.orm import selectinload

    result = await db.execute(
        select(Snapshot)
        .options(selectinload(Snapshot.project))
        .where(Snapshot.id == snapshot_id)
    )
    snapshot = result.scalar_one_or_none()

    if not snapshot:
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")

    if snapshot.project.organization_id != org_id:
        raise HTTPException(status_code=404, detail="スナップショットが見つかりません")

    return snapshot


@router.get("/projects/{project_id}/snapshots", response_model=list[SnapshotResponse])
async def list_snapshots(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """スナップショット一覧を取得"""
    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    result = await db.execute(
        select(Snapshot)
        .where(Snapshot.project_id == project_id)
        .order_by(Snapshot.created_at.desc())
    )
    snapshots = result.scalars().all()
    return snapshots


@router.post("/projects/{project_id}/snapshots", response_model=SnapshotResponse)
async def create_snapshot(
    project_id: UUID,
    snapshot_in: SnapshotCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """スナップショットを作成"""
    # 権限チェック
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="スナップショットを作成する権限がありません"
        )

    # IDOR対策
    await verify_project_access(db, project_id, org_id)

    # data 未指定ならサーバ側で完全スナップショットを構築する
    data = snapshot_in.data
    if not data:
        from src.services.snapshot_service import SnapshotService
        data = await SnapshotService.build_project_data(db, project_id)

    snapshot = Snapshot(
        project_id=project_id,
        name=snapshot_in.name,
        description=snapshot_in.description,
        data=data
    )

    db.add(snapshot)
    await db.commit()
    await db.refresh(snapshot)

    return snapshot


@router.post("/snapshots/{snapshot_id}/restore")
async def restore_snapshot(
    snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_snapshot_project_editable),
):
    """スナップショットから復元 (現在のデータを上書き)"""
    # 権限チェック
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="スナップショットを復元する権限がありません"
        )

    # IDOR対策
    snapshot = await verify_snapshot_access(db, snapshot_id, org_id)

    project_id = snapshot.project_id
    data = snapshot.data

    from src.services.snapshot_service import SnapshotService

    # 人が個別に確定させた部材（is_locked）がある案件は復元しない（2026-08-03 段階4 是正）。
    # restore_project_data は案件配下の members を**全削除して入れ替える**ので、
    # 人が確定させた値がロックごと消える。ロックは「この値で確定した」という
    # 人の判断で、機械の一括操作が黙って踏み越えてよいものではない。
    # 承認済み案件は入口（require_snapshot_project_editable）で 409 になるが、
    # ロックの意味を1箇所でしか守らない状態を作らない
    # （AI エージェントの部材復元・階の削除と同じ規約）。
    locked_count = (await db.execute(
        select(func.count()).select_from(Member)
        .join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project_id)
        .where((func.coalesce(Member.is_locked, False) == True)  # noqa: E712
               | (func.coalesce(Member.is_locked_by_approval, False) == True))  # noqa: E712
    )).scalar_one()
    if locked_count > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"確定済み（ロック中）の部材が{locked_count}件あります。"
                    f"復元すると部材を丸ごと入れ替えるため、"
                    f"先にロックを解除してください"),
        )

    # 入れ替え前の部材数（監査ログの「いくつから」）
    members_before = (await db.execute(
        select(func.count()).select_from(Member)
        .join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project_id)
    )).scalar_one()

    try:
        # 復元前の現在状態を安全スナップショットとして保存（復元の取り消しを可能にする）
        try:
            current_data = await SnapshotService.build_project_data(db, project_id)
            db.add(Snapshot(
                project_id=project_id,
                name="自動保存 (復元前)",
                description=f"スナップショット「{snapshot.name}」復元前の自動保存",
                data=current_data,
            ))
            await db.commit()
        except Exception as pre_err:
            await db.rollback()
            # 安全スナップショットの失敗は復元を止めない（ログのみ）
            import logging
            logging.getLogger(__name__).warning(f"復元前スナップショット失敗: {pre_err}")

        # 完全復元（通り芯・開口・型枠区分・確信度・needs_review を含む。
        # 旧実装の「Y境界に pos_z を使う軸バグ」も SnapshotService 側で解消済み）
        # restore本体ではcommitせず、stale印・RESTORE監査とlog_operationsの
        # 1回のcommitで確定する。監査失敗時に復元だけ残る状態を作らない。
        stats = await SnapshotService.restore_project_data(
            db, project_id, data, commit=False,
        )

        # 復元は部材集合を丸ごと入れ替える（2026-08-03 段階4-6）。
        # スナップショットは寸法と計算値を対で持つので「一致した組」ではあるが、
        # **その値がどの案件設定（小口の扱い・安全率）の下で出たかは残っていない**。
        # 自動保存の多くは「再計算前」の状態なので、値が1世代古いことも普通にある。
        # 復元したものが現在の入力で出た数字だと断言できない以上、印を立てる。
        await mark_stale(db, project_id, "スナップショットからの復元")

        # 復元も監査対象（2026-08-03 段階4 是正）。
        # 旧実装は部材集合を丸ごと入れ替えながら operation_logs に1行も残さなかった。
        # 『157本が2本になった、誰がやったか記録が無い』が成立していた（実測）。
        # target_table は snapshots にする（members にすると
        # mark_stale_for_log_entries が理由を「部材の復元」で上書きし、
        # 「スナップショットからの復元」という具体的な理由が画面から消える）。
        # 入れ替え前の中身は同じ経路が作る「自動保存 (復元前)」に残る。
        await db.flush()
        await log_operations(db, [build_entry(
            user_id=current_user.id,
            project_id=project_id,
            action_type="RESTORE",
            target_table="snapshots",
            target_id=snapshot.id,
            target_name=snapshot.name,
            old_value={"member_count": members_before},
            # キー名は restore_project_data の戻り値に合わせる（"members" / "floors"）。
            # 旧実装は "members_restored" / "floors_restored" を引いており、
            # 監査ログの新値が常に null＝**何本になったかが記録されていなかった**
            # （2026-08-03 段階5 実測で発見）
            new_value={"member_count": stats.get("members"),
                       "floor_count": stats.get("floors"),
                       "snapshot_id": str(snapshot.id)},
        )])

        # 旧形式（2026-08-11 より前）のスナップショットには、人が選んだ入力
        # （耐圧盤の底面型枠の扱い・階段の詳細）と図面の出所が入っていない。
        # 復元で未設定に戻るため、再計算すると数量が変わり得る。
        # 「戻したのに数字が違う」を黙って起こさないよう、メッセージで先に伝える
        message = "復元しました"
        if stats.get("legacy_missing_columns") and stats.get("legacy_missing_anchors"):
            message = (
                "復元しました（この記録は古い形式のため、耐圧盤の底面型枠の扱い・"
                "階段の詳細・図面の出所・基準寸法線は含まれていません。"
                "基準寸法線は現在値を保持しました。必要なら入力を確認してから積算してください）")
        elif stats.get("legacy_missing_columns"):
            message = (
                "復元しました（この記録は古い形式のため、耐圧盤の底面型枠の扱い・"
                "階段の詳細・図面の出所は含まれていません。必要なら入力し直してから"
                "積算してください）")
        elif stats.get("legacy_missing_anchors"):
            message = (
                "復元しました（この記録には基準寸法線が含まれていないため、"
                "現在の基準寸法線を保持しました。図面と一致するか確認してください）")
        return {
            "message": message,
            "snapshot_id": str(snapshot.id),
            **stats,
        }

    except HTTPException:
        # 中で意図して投げた拒否（409 等）を 500 に化けさせない。
        # rollback はしない（意図した拒否は自分で状態を整えてから投げている）
        raise
    except IntegrityError as e:
        # 一意制約・外部キー違反。多くは data に他組織／他案件の id が
        # 混ざっている場合で、**拒否であって事故ではない**。
        # 500 のまま返すと (a) 「拒否ではなく境界の手前での事故」になり
        # (b) 200/500 の差で任意 UUID が他組織に実在するかを判定できる
        # 存在オラクルになる（2026-08-04 実測: 細工した data の grids に
        # 他組織の通り芯IDを併記すると grids_pkey 違反で 500 になった。
        # データ被害は rollback で防がれていたが、応答が事故を名乗っていた）。
        await db.rollback()
        import logging
        logging.getLogger(__name__).warning(
            "スナップショット復元の整合性違反 snapshot=%s project=%s: %s",
            snapshot_id, project_id, e,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="このスナップショットの内容では復元できません"
                   "（保存されている通り芯・階の識別子が、現在のデータと矛盾しています）。"
                   "データは変更していません。別の世代から復元するか、管理者にご連絡ください。",
        )
    except Exception:
        await db.rollback()
        logger.exception("スナップショットの復元に失敗: snapshot_id=%s", snapshot_id)
        raise HTTPException(status_code=500, detail="復元できませんでした。データは変更していません。")


@router.delete("/snapshots/{snapshot_id}")
async def delete_snapshot(
    snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_snapshot_project_editable),
):
    """スナップショットを削除"""
    # 権限チェック
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="スナップショットを削除する権限がありません"
        )

    # IDOR対策
    snapshot = await verify_snapshot_access(db, snapshot_id, org_id)

    await db.delete(snapshot)
    await db.commit()

    return {"message": "削除しました"}
