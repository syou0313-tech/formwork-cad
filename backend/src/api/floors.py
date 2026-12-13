"""階（Floor）API — 追加・複製・更新・削除

2026-07-28 フェーズ1-1 で新設。従来はプロジェクト作成時の 1F 固定生成のみで
階を増やす手段が存在せず、RC9階の実案件（UACJ）を入力できなかった。
"""
from copy import deepcopy
import logging
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import (
    _reject_if_approved,
    get_current_org_id,
    get_current_user,
    get_db,
    require_floor_editable,
    require_project_editable,
)
from src.core.permissions import Role, has_permission
from src.db.models import Floor, Grid, Member, Opening, Project, User
from src.services.calculation_staleness import mark_stale
from src.services.member_evidence_review import invalidate_source_input
from src.services.operation_log_service import (
    build_entry,
    log_operations,
    member_snapshot,
)

logger = logging.getLogger(__name__)

router = APIRouter()


# 階高（story_height）の受け付け範囲（2026-08-03 段階3-2）。
# 支保工の階高区分に使う値で、人が入れる。**未入力（None）を潰さない**
# ＝入れない自由を残す（推測で埋めると根拠のない区分の単価が当たる）。
# 0 は「階高 0m」として意味を成さないため gt=0 で弾く。上限は超高層1層ぶんを
# 大きく超えない範囲（桁の打ち間違い 30 → 300 を止める）
STORY_HEIGHT_MIN = 0.0
STORY_HEIGHT_MAX = 50.0
_STORY_HEIGHT_DESC = "階高（m）＝支保工が受け持つ高さ。未入力可（内訳書で「階高未設定」と警告）"


class FloorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    elevation: float = Field(ge=-100.0, le=500.0, description="階の基準高さ（m）")
    story_height: float | None = Field(
        default=None, gt=STORY_HEIGHT_MIN, le=STORY_HEIGHT_MAX,
        description=_STORY_HEIGHT_DESC)


class FloorUpdate(BaseModel):
    only_if_story_height_unset: bool = Field(default=False, strict=True, description="未入力の階高だけを設定する")
    name: str | None = Field(default=None, min_length=1, max_length=32)
    elevation: float | None = Field(default=None, ge=-100.0, le=500.0)
    # 明示的に None を送れば「未入力に戻す」。省略（キーごと無し）は「変えない」で、
    # この2つを取り違えると階高を消せなくなる（下の update_floor で
    # model_fields_set を見て区別している）
    story_height: float | None = Field(
        default=None, gt=STORY_HEIGHT_MIN, le=STORY_HEIGHT_MAX,
        description=_STORY_HEIGHT_DESC)


class FloorDuplicate(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    elevation: float = Field(ge=-100.0, le=500.0)
    story_height: float | None = Field(
        default=None, gt=STORY_HEIGHT_MIN, le=STORY_HEIGHT_MAX,
        description=_STORY_HEIGHT_DESC)


async def _verify_project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    """IDOR対策: 自組織のプロジェクトのみ"""
    result = await db.execute(
        select(Project)
        .where(Project.id == project_id)
        .where(Project.organization_id == org_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    return project


async def _verify_floor(db: AsyncSession, floor_id: UUID, org_id: UUID) -> Floor:
    """IDOR対策: 階→プロジェクト→組織の連鎖で自組織のみ"""
    result = await db.execute(
        select(Floor)
        .join(Project, Project.id == Floor.project_id)
        .where(Floor.id == floor_id)
        .where(Project.organization_id == org_id)
    )
    floor = result.scalar_one_or_none()
    if not floor:
        raise HTTPException(status_code=404, detail="階が見つかりません")
    return floor


def _require_member(current_user: User) -> None:
    if not has_permission(current_user.role, Role.MEMBER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="階を編集する権限がありません",
        )


def _floor_response(floor: Floor, member_count: int = 0) -> dict:
    return {
        "id": floor.id,
        "project_id": floor.project_id,
        "name": floor.name,
        "elevation": floor.elevation,
        # 階高（未入力は None のまま返す。0 や既定値へ丸めない）
        "story_height": floor.story_height,
        "member_count": member_count,
    }


@router.post("/projects/{project_id}/floors")
async def create_floor(
    project_id: UUID,
    body: FloorCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_project_editable),
):
    """階を追加する"""
    _require_member(current_user)
    await _verify_project(db, project_id, org_id)

    # 同名階の重複は混乱の元なので拒否（「2F」が2つ等）
    dup = await db.execute(
        select(func.count()).select_from(Floor)
        .where(Floor.project_id == project_id, Floor.name == body.name)
    )
    if dup.scalar_one() > 0:
        raise HTTPException(status_code=400, detail=f"階「{body.name}」は既に存在します")

    floor = Floor(id=uuid4(), project_id=project_id,
                  name=body.name, elevation=body.elevation,
                  story_height=body.story_height)
    db.add(floor)
    # ⚠ ここでは「要再計算」を立てない。**部材が1本も無い空の階**が増えただけで、
    #    保存されている数量は現在の入力と一致したままだから。
    #    意味の無いバッジを出すと、本物の警告まで読み飛ばされるようになる。
    #    この階に部材が入った瞬間（members API）に印は立つ。
    await db.commit()
    return _floor_response(floor)


@router.patch("/floors/{floor_id}")
async def update_floor(
    floor_id: UUID,
    body: FloorUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """階の名称・高さを変更する。

    **pos_z は書き換えない**（2026-08-02 段階2でZ基準を確定）。
    pos_z は「その階の床を0とした階内相対Z」で、世界座標は pos_z + floors.elevation。
    階の高さを変えれば所属部材は自動的に一緒に動くため、pos_z を差分で足す必要はない。
    旧実装は pos_z を絶対Zとみなして差分を足し込んでおり、階内相対で入る取込データと
    食い違って「高さを直すたびに部材が階内でずれる」状態だった。
    規約の正典: backend/src/db/queries/spatial_queries.py 冒頭
    """
    _require_member(current_user)
    # 承認と階更新を案件→階の順に直列化。待機前の ORM キャッシュで未設定と判断しない。
    project = (await db.execute(
        select(Project).where(Project.id == _editable.id, Project.organization_id == org_id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=404, detail="プロジェクトが見つかりません")
    _reject_if_approved(project)
    floor = (await db.execute(
        select(Floor).where(Floor.id == floor_id, Floor.project_id == project.id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if floor is None:
        raise HTTPException(status_code=404, detail="階が見つかりません")
    if body.only_if_story_height_unset:
        if body.story_height is None:
            raise HTTPException(status_code=422, detail="未設定の階高を入力してください")
        if floor.story_height is not None:
            raise HTTPException(status_code=409, detail="階高は設定済みです。最新の値を確認してください。")

    if body.name is not None and body.name != floor.name:
        dup = await db.execute(
            select(func.count()).select_from(Floor)
            .where(Floor.project_id == floor.project_id, Floor.name == body.name,
                   Floor.id != floor_id)
        )
        if dup.scalar_one() > 0:
            raise HTTPException(status_code=400, detail=f"階「{body.name}」は既に存在します")
        floor.name = body.name

    # 数量計算の入力が変わったか（2026-08-03 段階4-6）。
    # 名前の変更では立てない。高さ・階高は次の再計算まで保存値に反映されない:
    #   elevation  … 3Dソリッドの絶対Zが変わる＝上下階との接触・減算が変わる
    #   story_height … 支保工の階高区分（内訳書の単価キー）が変わる
    stale_reason = None

    if body.elevation is not None and body.elevation != floor.elevation:
        # 部材の pos_z は触らない（階内相対のため階ごと動く）。
        # 3D形状（solid_geometry）は次の積算実行で pos_z + 新 elevation から作り直される
        # （geometry_hash の材料に elevation を含めてあるのでキャッシュで素通りしない）
        floor.elevation = body.elevation
        stale_reason = "階の高さの変更"

    # 階高（2026-08-03 段階3-2）。**送られてきた時だけ**触る。
    # None を「変更なし」と扱うと一度入れた階高を消せず、間違った階高のまま
    # 階高区分の単価が当たり続ける（人が直せない値を作らない）
    if "story_height" in body.model_fields_set:
        if body.story_height != floor.story_height:
            stale_reason = "階高の変更" if stale_reason is None else "階の高さ・階高の変更"
        floor.story_height = body.story_height

    if stale_reason:
        await mark_stale(db, floor.project_id, stale_reason)

    await db.commit()
    return _floor_response(floor)


@router.post("/floors/{floor_id}/duplicate")
async def duplicate_floor(
    floor_id: UUID,
    body: FloorDuplicate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """基準階を複製して新しい階を作る（RC造の同一平面階の展開用）。

    - 部材・開口・通り芯を新IDで複製する。**pos_z はそのまま複製する**
      （階内相対Zなので、複製先の階でも床からの高さは同じ。世界座標は
       複製先の floors.elevation を足して決まる・2026-08-02 段階2でZ基準を確定）
    - ロック（人間確定）と確認済みフラグは新しい階では未確定に戻す
      （別の階の物理的実体であり、人間の確定はその階で改めて行うため）
    - 計算値（formwork_area 等）はコピーし、次回積算実行で再計算される
    """
    _require_member(current_user)
    src_floor = await _verify_floor(db, floor_id, org_id)

    dup = await db.execute(
        select(func.count()).select_from(Floor)
        .where(Floor.project_id == src_floor.project_id, Floor.name == body.name)
    )
    if dup.scalar_one() > 0:
        raise HTTPException(status_code=400, detail=f"階「{body.name}」は既に存在します")

    # 階高は **キーを送らなければ複製元を引き継ぎ、送ればその値**（null 含む）。
    # 基準階の展開（同一平面の 3F〜9F）では階高も同じであることが普通で、
    # 引き継がないと複製のたびに「階高未設定」が増えて人が入れ直すことになる。
    # 複製元が未入力なら未入力のまま（推測で埋めない）。
    #
    # ⚠ 判定に model_fields_set を使う（update_floor と同じ作法）。
    #   `body.story_height is not None` で見ていた頃は、人が複製ダイアログの
    #   階高欄を **わざと空にして** 送っても（＝この階の階高はまだ分からない）
    #   複製元の値が黙って入り、その値が支保工の階高区分の単価を選んでいた。
    #   自動値は既定であって固定ではない＝人の明示的な上書きを握り潰さない
    story_height = (body.story_height if "story_height" in body.model_fields_set
                    else src_floor.story_height)
    new_floor = Floor(id=uuid4(), project_id=src_floor.project_id,
                      name=body.name, elevation=body.elevation,
                      story_height=story_height)
    db.add(new_floor)

    # 通り芯の複製
    grids = (await db.execute(
        select(Grid).where(Grid.floor_id == floor_id)
    )).scalars().all()
    for g in grids:
        db.add(Grid(id=uuid4(), floor_id=new_floor.id, axis_type=g.axis_type,
                    label=g.label, coordinate=g.coordinate))

    # 部材の複製（開口含む・親子リンクは複製後に張り直す）
    members = (await db.execute(
        select(Member)
        .options(selectinload(Member.openings))
        .where(Member.floor_id == floor_id,
               func.coalesce(Member.is_deleted, False) == False)  # noqa: E712
    )).scalars().all()

    id_map: dict[UUID, UUID] = {}
    new_members: dict[UUID, Member] = {}
    member_count = 0
    for m in members:
        new_id = uuid4()
        id_map[m.id] = new_id
        # A copied physical member keeps its original observations. Otherwise an
        # unresolved AI member would become an apparently source-free manual row.
        copied_properties = deepcopy(m.properties) if isinstance(m.properties, dict) else {}
        copied_properties.pop("input_confirmation", None)
        # 読み取った原図の証拠はそのまま残し、複製元の伏図の再取込からは切り離す。
        copied_properties["copied_from_floor_id"] = str(floor_id)
        nm = Member(
            id=new_id,
            floor_id=new_floor.id,
            type=m.type, name=m.name,
            width=m.width, height=m.height, depth=m.depth,
            pos_x=m.pos_x, pos_y=m.pos_y,
            # 階内相対Zなのでそのまま複製する（高さ差分は足さない）
            pos_z=m.pos_z,
            offset_x=m.offset_x, offset_y=m.offset_y, offset_z=m.offset_z,
            relative_x=m.relative_x, relative_y=m.relative_y,
            is_anchor=m.is_anchor, pickup_order=m.pickup_order,
            geometry=m.geometry,
            is_locked=False, is_confirmed=False,
            is_deleted=False, is_snapped=m.is_snapped,
            confidence_score=m.confidence_score,
            integrity_status=m.integrity_status,
            integrity_message=m.integrity_message,
            rebar_size=m.rebar_size,
            formwork_type=m.formwork_type, location_type=m.location_type,
            side_class=m.side_class, bottom_class=m.bottom_class,
            formwork_area=m.formwork_area,
            formwork_area_sfcgal=m.formwork_area_sfcgal,
            concrete_volume=m.concrete_volume,
            effective_area=m.effective_area,
            needs_review=m.needs_review, review_reason=m.review_reason,
            review_source=m.review_source,
            properties=copied_properties,
            ai_extracted=deepcopy(m.ai_extracted),
            source_drawing_id=m.source_drawing_id,
            source_page=m.source_page,
            source_bbox=deepcopy(m.source_bbox),
            offset_from_parent_x=m.offset_from_parent_x,
            offset_from_parent_y=m.offset_from_parent_y,
            offset_from_parent_z=m.offset_from_parent_z,
        )
        invalidate_source_input(nm)
        db.add(nm)
        new_members[new_id] = nm
        member_count += 1
        for o in (m.openings or []):
            db.add(Opening(
                id=uuid4(), member_id=new_id,
                type=o.type, name=o.name,
                width=o.width, height=o.height,
                offset_x=o.offset_x, offset_z=o.offset_z,
                area=o.area, shape=o.shape, diameter=o.diameter,
            ))

    # 親子リンクの張り直し（複製セット内のみ・外部参照は安全に切る）
    await db.flush()
    for m in members:
        if m.parent_member_id and m.parent_member_id in id_map:
            new_members[id_map[m.id]].parent_member_id = id_map[m.parent_member_id]

    # 部材が増えた＝保存されている合計は現在の入力より小さい（2026-08-03 段階4-6）。
    # 複製した部材は計算値をコピーして持つので「数字は入っている」が、
    # 上下階の接触・減算は複製先の階でやり直さないと確定しない
    if member_count > 0:
        await mark_stale(db, src_floor.project_id, f"階の複製（部材{member_count}件の追加）")

    await db.commit()
    logger.info(f"階複製: {src_floor.name} → {body.name}（部材{member_count}件）")
    return _floor_response(new_floor, member_count)


@router.delete("/floors/{floor_id}")
async def delete_floor(
    floor_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
    _editable=Depends(require_floor_editable),
):
    """階を削除する（所属部材・通り芯ごと）。最後の1階は削除不可。

    削除順は FK 依存（NO ACTION）に合わせ 親子解除→members→grids→floor
    （snapshot_service.restore_project_data と同じ規約・2026-07-28 実測）
    """
    _require_member(current_user)
    floor = await _verify_floor(db, floor_id, org_id)

    count = await db.execute(
        select(func.count()).select_from(Floor)
        .where(Floor.project_id == floor.project_id)
    )
    if count.scalar_one() <= 1:
        raise HTTPException(status_code=400, detail="最後の階は削除できません")

    # ロック部材がある階の削除は保護（先にロック解除が必要）。
    # 人手ロック（is_locked）と承認由来ロック（is_locked_by_approval）の
    # **どちらでも**保護する（2026-08-03 段階4-4）。承認済み案件は入口の
    # require_floor_editable で 409 になるが、ロックの意味を1箇所でしか
    # 守らない状態を作らない
    locked = await db.execute(
        select(func.count()).select_from(Member)
        .where(Member.floor_id == floor_id,
               (func.coalesce(Member.is_locked, False) == True)  # noqa: E712
               | (func.coalesce(Member.is_locked_by_approval, False) == True))  # noqa: E712
    )
    locked_count = locked.scalar_one()
    if locked_count > 0:
        raise HTTPException(
            status_code=409,
            detail=f"確定済み（ロック中）の部材が{locked_count}件あります。ロックを解除してから削除してください",
        )

    # 消える部材を**中身ごと**先に取る（削除後は取れない）。
    #
    # 2026-08-03 段階4 是正: 旧実装は件数だけ数えて mark_stale を立てていた。
    # あれは「再計算が要る」印であって「誰が・何を消したか」ではない。
    # 部材を1本ずつ消す DELETE /api/members/{id} は記録されるのに、
    # 階ごと全消しする経路が記録ゼロだと、『157本が2本になった、誰がやったか
    # 記録が無い』がゼネコン提出前提の積算で成立してしまう（実測 PROBE_C: logs=0）。
    # 消える部材1本につき1件の DELETE を、階の削除1件と合わせて追記する。
    doomed_members = (await db.execute(
        select(Member).where(Member.floor_id == floor_id)
    )).scalars().all()
    doomed = len(doomed_members)

    entries = [
        build_entry(
            user_id=current_user.id,
            project_id=floor.project_id,
            action_type="DELETE",
            target_table="members",
            target_id=m.id,
            target_name=m.name,
            old_value=member_snapshot(m),
            new_value=None,
            ai_instruction=f"階「{floor.name}」の削除に伴う部材削除",
        )
        for m in doomed_members
    ]
    entries.append(build_entry(
        user_id=current_user.id,
        project_id=floor.project_id,
        action_type="DELETE",
        target_table="floors",
        target_id=floor_id,
        target_name=floor.name,
        old_value={"name": floor.name, "elevation": floor.elevation,
                   "story_height": floor.story_height, "member_count": doomed},
        new_value=None,
    ))

    await db.execute(
        update(Member).where(Member.floor_id == floor_id).values(parent_member_id=None)
    )
    await db.execute(delete(Member).where(Member.floor_id == floor_id))
    await db.execute(delete(Grid).where(Grid.floor_id == floor_id))
    await db.execute(delete(Floor).where(Floor.id == floor_id))
    # 「要再計算」の印は log_operations が entries から立てる
    # （members / floors はどちらも QUANTITY_INPUT_TABLES）。
    # log_operations が commit を担う＝記録に失敗したら削除ごと巻き戻る
    await db.flush()
    await log_operations(db, entries)
    return {"message": f"階「{floor.name}」を削除しました"}
