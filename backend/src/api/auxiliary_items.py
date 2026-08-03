"""補助項目の上書き API（2026-08-03 段階3-3）

補助項目（運搬費・躯体補修費・打継目地棒・誘発目地棒・止水板）の数量は
コア型枠面積・壁延長からの自動算出で、係数は暫定 1.0
（auxiliary_items_service の冒頭に「暫定で1.0（後で調整）」と明記されている）。
打継目地棒と誘発目地棒はどちらも壁の水平延長そのままで、実データでも同値になる。
そして **これを人が直す手段が存在しなかった**（上書きAPI 0 件）。
＝間違っていると分かっていても直せない数量が、そのまま金額になっていた。

正しい係数は檀社長へのヒアリング待ち。値を推測で決めることはしないが、
「人が直せる」構造だけは先に作る（自動値は既定であって固定ではない）。

## 契約
    GET    /api/projects/{project_id}/auxiliary-items
        自動算出値・上書き値・実効値を1件ずつ返す
    PUT    /api/projects/{project_id}/auxiliary-items/{item_name}
        上書きを登録（**理由必須**）。数量は内訳書・Excel の両方に即反映される
    DELETE /api/projects/{project_id}/auxiliary-items/{item_name}
        上書きを解除して自動算出値へ戻す

上書き・解除はどちらも operation_logs（監査ログ）に前後の値を残す。
金額を動かす操作が記録に残らない状態を作らない。
"""
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import (
    get_current_org_id,
    get_current_user,
    get_db,
    require_project_editable,
)
from src.core.permissions import Role, has_permission
from src.db.models import Project, User
from src.services.auxiliary_items_service import (
    AUXILIARY_ITEM_NAMES,
    AuxiliaryItemsService,
)
from src.services.quantity_read_service import QuantityReadService
from src.services.operation_log_service import log_operation

logger = logging.getLogger(__name__)

router = APIRouter()

# 監査ログの action_type（operation_logs.action_type）。
# 既存の UPDATE/INSERT/DELETE と混ざらないよう補助項目専用の値にする
ACTION_OVERRIDE = "AUX_OVERRIDE"
ACTION_CLEAR = "AUX_OVERRIDE_CLEAR"
TARGET_TABLE = "auxiliary_item_overrides"


class OverrideBody(BaseModel):
    """上書きの入力。理由は必須（空文字も不可）"""
    quantity: float = Field(description="上書きする数量（実効値になる）")
    reason: str = Field(min_length=1,
                        description="なぜこの数量にしたか。監査ログと内訳書の根拠欄に残る")


async def _verify_project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    """他組織のプロジェクトIDは 404（存在自体を漏らさない・既存APIと同じ扱い）"""
    project = (await db.execute(
        select(Project).where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )).scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


def _require_write(current_user: User) -> None:
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="補助項目を上書きする権限がありません")


@router.get("/projects/{project_id}/auxiliary-items")
async def list_auxiliary_items(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """補助項目の一覧（自動算出値・上書き値・実効値）

    実効値は内訳書・Excel に出るものと同一。別集計を作らず
    保存値読み取り（QuantityReadService）の結果をそのまま返す
    （ここで組み直すと画面・Excel・この API の3者が食い違う）。

    ## 閲覧で DB を書き換えない（2026-08-03 段階4 是正）
    旧実装は GET のまま `EstimationService.calculate_project` を呼んでいた。
    あの関数は calculation_reasons の A系統を DELETE → 再INSERT して commit するため、
    **承認（提出）済みの案件でもこの画面を開いただけで根拠書PDFが刷る根拠レコードが
    別物に入れ替わっていた**（実測: 前後で件数は 6→6 だが id 集合が完全に別物）。
    数量列は書込ガードで守られていたが、証跡の同一性は守られていなかった。
    帳票と同じ読み取り専用経路へ差し替える（DELETE も UPDATE も commit もしない）。

    未計算の案件は 409（PROJECT_NOT_CALCULATED）。「出力ついでに計算する」をやめた
    帳票側と同じ規約で、画面にも「いつ確定した数量か分からない値」を出さない。
    """
    await _verify_project(db, project_id, org_id)
    calc = await QuantityReadService.read_project_quantities(db, project_id)
    items = (calc.get("summary", {}) or {}).get("auxiliary_items", []) or []
    return {"items": items, "editable_names": list(AUXILIARY_ITEM_NAMES)}


@router.put("/projects/{project_id}/auxiliary-items/{item_name}")
async def set_auxiliary_override(
    project_id: UUID,
    item_name: str,
    body: OverrideBody,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """補助項目の数量を人が上書きする（理由必須）

    自動算出値は消さずに残る（内訳書の根拠欄に「自動算出は N」として併記される）。
    再計算しても上書きは消えない（上書きは別テーブルに持つ）。
    """
    _require_write(current_user)
    await _verify_project(db, project_id, org_id)

    try:
        changed = await AuxiliaryItemsService.set_override(
            db=db, project_id=project_id, item_name=item_name,
            quantity=body.quantity, reason=body.reason, user_id=current_user.id,
        )
    except ValueError as e:
        # 検証エラーの文面はそのまま画面に出す（何を直せばよいか分かる日本語）
        raise HTTPException(status_code=400, detail=str(e))

    # 監査ログ（上書き前後の値）。old が None＝初回＝それまで自動算出値だった。
    #
    # ⚠ 上書きと監査ログは **同じトランザクション**で確定させる（2026-08-03 段階3 是正）。
    #   set_override は flush までしかしないので、ここが失敗すれば上書きごと巻き戻る。
    #   分けて commit していた頃は、ログの記録に失敗すると
    #   「記録の無い上書き」だけがDBに残った（金額を動かす操作が記録に残らない）。
    #   commit は log_operation の中で1回だけ行われる。
    try:
        await log_operation(
            db=db, user_id=current_user.id, project_id=project_id,
            action_type=ACTION_OVERRIDE, target_table=TARGET_TABLE,
            target_id=project_id, target_name=item_name,
            old_value=changed["old"], new_value=changed["new"],
        )
    except Exception:
        await db.rollback()
        logger.exception("補助項目の上書きを監査ログに記録できなかったため取り消しました "
                         "(project=%s item=%s)", project_id, item_name)
        raise HTTPException(
            status_code=500,
            detail="上書きを記録できなかったため保存を取り消しました。時間をおいて再実行してください")

    overrides = await AuxiliaryItemsService.get_overrides(db, project_id)
    return {"item_name": item_name, **overrides.get(item_name, {})}


@router.delete("/projects/{project_id}/auxiliary-items/{item_name}")
async def clear_auxiliary_override(
    project_id: UUID,
    item_name: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """上書きを解除して自動算出値へ戻す

    解除は「推測の値へ戻す」のではなく「根拠が明示された自動算出へ戻す」操作なので
    理由は必須にしない。ただし解除前の値は監査ログに残す（消えた事実を残す）。
    """
    _require_write(current_user)
    await _verify_project(db, project_id, org_id)

    try:
        old = await AuxiliaryItemsService.clear_override(db, project_id, item_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if old is None:
        raise HTTPException(status_code=404,
                            detail=f"'{item_name}' に上書きは登録されていません")

    # PUT と同じ理由で同一トランザクション。解除は「消えた事実」を残す操作なので、
    # 記録に失敗したまま削除だけ残る方が上書きより悪い（何があったか誰にも分からない）
    try:
        await log_operation(
            db=db, user_id=current_user.id, project_id=project_id,
            action_type=ACTION_CLEAR, target_table=TARGET_TABLE,
            target_id=project_id, target_name=item_name,
            old_value=old, new_value=None,
        )
    except Exception:
        await db.rollback()
        logger.exception("補助項目の上書き解除を監査ログに記録できなかったため取り消しました "
                         "(project=%s item=%s)", project_id, item_name)
        raise HTTPException(
            status_code=500,
            detail="解除を記録できなかったため取り消しました。時間をおいて再実行してください")
    return {"item_name": item_name, "cleared": True, "old": old}
