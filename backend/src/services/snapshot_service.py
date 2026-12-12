"""スナップショットの作成・復元（完全往復）

旧実装の問題（2026-06-11 監査で検出・修正）:
- 復元時に geometry の Y 境界へ pos_z を使う軸バグ → 部材が誤った平面に再構築される
- 型枠区分(formwork_type/location_type)・確信度・needs_review・通り芯・開口が
  スナップショットに含まれず、復元のたびに業務データが消失する

本サービスが「何を保存し何を戻すか」の単一情報源。作成側(自動/手動)と復元側の両方が使う。
"""
import logging
from uuid import UUID, uuid4

from geoalchemy2.elements import WKTElement
from shapely.geometry import box
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.db.models import Anchor, Floor, Grid, IntegrityStatus, Member, Opening, Project
from src.services.member_evidence_review import invalidate_source_input

logger = logging.getLogger(__name__)


def _enum_value(v):
    """SQLAlchemy Enum / str / None を JSON 安全な値へ"""
    if v is None:
        return None
    return v.value if hasattr(v, "value") else v


class SnapshotService:
    """プロジェクト状態の完全スナップショット（floors + grids + members + openings）"""

    @staticmethod
    async def build_project_data(db: AsyncSession, project_id: UUID) -> dict:
        """現在のプロジェクト状態を完全な dict にシリアライズする"""
        proj_result = await db.execute(
            select(Project)
            .execution_options(populate_existing=True)
            .options(
                selectinload(Project.floors).selectinload(Floor.members).selectinload(Member.openings),
                selectinload(Project.floors).selectinload(Floor.grids),
            )
            .where(Project.id == project_id)
        )
        proj = proj_result.scalar_one_or_none()
        if proj is None:
            return {"floors": [], "anchors": [], "schema_version": 3}

        anchors = (await db.execute(
            select(Anchor).where(Anchor.project_id == project_id)
        )).scalars().all()

        floors = []
        for f in proj.floors:
            floors.append({
                "id": str(f.id),
                "name": f.name,
                "elevation": f.elevation,
                # 階高（2026-08-03 段階3-2）。載せないと復元で必ず NULL に戻り、
                # 人が入れた階高が黙って消える＝支保工の階高区分の単価が
                # 気づかないうちに外れる（金額が静かに変わる）。
                # 段階3-2 以前に取ったスナップショットにはこのキーが無いので、
                # 復元側は .get(..., None)＝未入力として扱う（推測で埋めない）
                "story_height": f.story_height,
                "grids": [
                    {
                        "id": str(g.id),
                        "axis_type": g.axis_type,
                        "label": g.label,
                        "coordinate": g.coordinate,
                    }
                    for g in (f.grids or [])
                ],
                "members": [
                    {
                        "id": str(m.id),
                        "type": m.type,
                        "name": m.name,
                        "width": m.width,
                        "height": m.height,
                        "depth": m.depth,
                        "pos_x": m.pos_x,
                        "pos_y": m.pos_y,
                        "pos_z": m.pos_z,
                        "offset_x": m.offset_x,
                        "offset_y": m.offset_y,
                        "offset_z": m.offset_z,
                        "grid_id_x": str(m.grid_id_x) if m.grid_id_x else None,
                        "grid_id_y": str(m.grid_id_y) if m.grid_id_y else None,
                        "is_confirmed": m.is_confirmed,
                        "is_locked": m.is_locked,
                        "is_deleted": m.is_deleted,
                        "is_snapped": m.is_snapped,
                        "confidence_score": m.confidence_score,
                        "integrity_status": _enum_value(m.integrity_status),
                        "integrity_message": m.integrity_message,
                        "rebar_size": m.rebar_size,
                        "formwork_type": _enum_value(m.formwork_type),
                        "location_type": _enum_value(m.location_type),
                        "formwork_area": m.formwork_area,
                        "formwork_area_sfcgal": m.formwork_area_sfcgal,
                        "concrete_volume": m.concrete_volume,
                        "effective_area": m.effective_area,
                        "needs_review": m.needs_review,
                        "review_reason": m.review_reason,
                        "review_source": m.review_source,
                        # 人が選んだ入力・図面の出所（2026-08-11 是正）。
                        # 収録漏れのまま復元すると NULL に戻り、restore が直後に
                        # mark_stale を立てるので利用者は指示どおり再計算する。
                        # その再計算で **数量が黙って動く**（承認済み→取消→提出版を復元、
                        # という実際に案内している手順で起きる）。
                        #   bottom_face_policy … 耐圧盤・土間の底面型枠の扱い。A式(_calc_slab)と
                        #     B式(is_excluded_bottom)の両方が読む。実案件で 204.43 m² の差が出る列
                        #   properties … 階段の段数・蹴上・側板等。無いと _calc_stairs が
                        #     「段数未入力のため蹴上を計上していない」に落ちて過小になる
                        #   source_* / ai_extracted … 図面の出所
                        #     （フェーズ3-3 の視覚トレーサビリティ）。
                        #     数量は動かないが「どの図面のどこから読んだか」を辿る手段が消える
                        "bottom_face_policy": m.bottom_face_policy,
                        # 面ごとの型枠の区分（2026-11-11）。区分の一覧と決まりは案件の設定にあり、
                        # スナップショットには入らない（復元しても今の一覧のまま）。一覧に無い区分を指す
                        # 部材は、内訳ではコードのまま「別の行」に出る（face_classes.FaceContext）
                        "side_class": m.side_class,
                        "bottom_class": m.bottom_class,
                        "properties": m.properties,
                        "source_drawing_id": (
                            str(m.source_drawing_id) if m.source_drawing_id else None
                        ),
                        "source_page": m.source_page,
                        "source_bbox": m.source_bbox,
                        "ai_extracted": m.ai_extracted,
                        "parent_member_id": str(m.parent_member_id) if m.parent_member_id else None,
                        "offset_from_parent_x": m.offset_from_parent_x,
                        "offset_from_parent_y": m.offset_from_parent_y,
                        "offset_from_parent_z": m.offset_from_parent_z,
                        "openings": [
                            {
                                "id": str(o.id),
                                "type": o.type,
                                "name": o.name,
                                "width": o.width,
                                "height": o.height,
                                "offset_x": o.offset_x,
                                "offset_z": o.offset_z,
                                "area": o.area,
                                # S9: 円形開口（旧スナップショットには無い＝復元側は get で None）
                                "shape": getattr(o, "shape", None),
                                "diameter": getattr(o, "diameter", None),
                                "is_deducted": getattr(o, "is_deducted", None),
                            }
                            for o in (m.openings or [])
                        ],
                    }
                    for m in f.members
                ],
            })
        return {
            "floors": floors,
            "anchors": [
                {
                    "id": str(a.id),
                    "floor_id": str(a.floor_id) if a.floor_id else None,
                    "source_key": a.source_key,
                    "is_partial": a.is_partial,
                    "type": a.type,
                    "start_x": a.start_x,
                    "start_y": a.start_y,
                    "end_x": a.end_x,
                    "end_y": a.end_y,
                    "length": a.length,
                    "original_length": a.original_length,
                    "confidence": a.confidence,
                }
                for a in anchors
            ],
            "schema_version": 3,
        }

    @staticmethod
    async def restore_project_data(
        db: AsyncSession,
        project_id: UUID,
        data: dict,
        *,
        commit: bool = True,
    ) -> dict:
        """スナップショット dict からプロジェクト状態を復元する。

        - geometry は pos_x/pos_y（正しい軸）で再構築
        - solid/net geometry は復元しない（次回の積算実行で再生成される）
        - 旧形式（v1: フィールド欠落）のデータも .get フォールバックで復元可能
        """
        # 旧形式の復元でも、作り直す階の寸法線を CASCADE で失わないように控える。
        legacy_missing_anchors = "anchors" not in data
        restored_floors = {UUID(f["id"]) for f in data.get("floors", [])}
        if legacy_missing_anchors:
            saved_anchors = (await db.execute(select(Anchor.__table__).where(
                Anchor.project_id == project_id, Anchor.floor_id.in_(restored_floors)
            ))).mappings().all()
        else:
            saved_anchors = data.get("anchors") or []
            for anchor in saved_anchors:
                if anchor.get("floor_id") and UUID(anchor["floor_id"]) not in restored_floors:
                    raise ValueError("基準寸法線が復元対象外の階を参照しています")
        # 既存データの削除は FK 依存順に明示的に行う。
        # DB の FK は grids.floor_id / members.floor_id / members.parent_member_id が
        # NO ACTION のため、floors への bulk DELETE は FK 違反で必ず失敗する
        # （ORM の relationship cascade は bulk delete では発火しない・2026-07-28 実測）。
        # members 削除で calculation_reasons / openings / rebars は DB CASCADE で消える。
        floor_ids = select(Floor.id).where(Floor.project_id == project_id)
        await db.execute(
            update(Member)
            .where(Member.floor_id.in_(floor_ids))
            .values(parent_member_id=None)
        )
        await db.execute(delete(Member).where(Member.floor_id.in_(floor_ids)))
        await db.execute(delete(Grid).where(Grid.floor_id.in_(floor_ids)))
        await db.execute(delete(Floor).where(Floor.project_id == project_id))

        if not legacy_missing_anchors:
            await db.execute(delete(Anchor).where(Anchor.project_id == project_id))
        await db.flush()

        floors_restored = 0
        members_restored = 0
        # 親子リンクは全部材の INSERT 後に張る（親が後方の行にあると FK 先が未挿入のため）
        member_objs: dict[str, Member] = {}
        parent_links: dict[str, str] = {}

        # このスナップショットで作り直す通り芯の集合（2026-08-03 段階5）。
        #
        # なぜ要るか: POST /projects/{id}/snapshots は data を丸ごと受け取れるので、
        # 手で書いた data の grid_id_x に**他組織の通り芯ID**を入れて復元させると、
        # 「自社の部材が他社の通り芯を FK 参照する」行を作れる。
        # そうなると被害者側は自社の通り芯・案件を削除できなくなる
        # （members_grid_id_x_fkey で 409／500・原因は被害者の画面から見えない）。
        # api/members.verify_grid_refs と同じ不変条件をこちらにも置く。
        #
        # 復元対象の通り芯以外を指す参照は落とす。落とした事実は戻り値と
        # ログに出す（黙って捨てない）。
        known_grid_ids = {
            g_data["id"]
            for f_data in data.get("floors", [])
            for g_data in (f_data.get("grids") or [])
            if g_data.get("id")
        }
        dropped_grid_refs = 0
        # 旧形式スナップショット（2026-08-11 より前）は人の選択・図面出所の列を
        # 持たない。復元すると NULL に戻り、直後の再計算で数量が動く可能性がある。
        # 「戻したのに数字が変わった」を黙って起こさないため、事実として返す
        legacy_missing_columns = False

        def _grid_ref(raw):
            """復元対象の通り芯だけを残す（それ以外は None にする）"""
            nonlocal dropped_grid_refs
            if not raw:
                return None
            if str(raw) not in known_grid_ids:
                dropped_grid_refs += 1
                return None
            return UUID(str(raw))

        for f_data in data.get("floors", []):
            floor_id = UUID(f_data["id"])
            db.add(Floor(
                id=floor_id,
                project_id=project_id,
                name=f_data["name"],
                elevation=f_data.get("elevation", 0.0),
                # 旧スナップショット（段階3-2 以前）はキーを持たない → None＝未入力。
                # elevation の差から埋めたりしない（推測で階高区分の単価を当てない）
                story_height=f_data.get("story_height"),
            ))
            floors_restored += 1

            for g_data in f_data.get("grids", []):
                db.add(Grid(
                    id=UUID(g_data["id"]) if g_data.get("id") else uuid4(),
                    floor_id=floor_id,
                    axis_type=g_data["axis_type"],
                    label=g_data.get("label", ""),
                    coordinate=g_data.get("coordinate", 0.0),
                ))

            for m_data in f_data.get("members", []):
                width = m_data.get("width") or 0.5
                depth = m_data.get("depth") or 0.5
                pos_x = m_data.get("pos_x", 0.0)
                pos_y = m_data.get("pos_y", 0.0)

                # 2D フットプリントは XY 平面（旧実装は Y に pos_z を使う軸バグがあった）
                polygon = box(
                    pos_x - width / 2, pos_y - depth / 2,
                    pos_x + width / 2, pos_y + depth / 2,
                )

                integrity = m_data.get("integrity_status")
                try:
                    integrity_enum = (
                        IntegrityStatus(integrity)
                        if integrity
                        else IntegrityStatus.VALID
                    )
                except ValueError:
                    integrity_enum = IntegrityStatus.VALID

                if "bottom_face_policy" not in m_data or "properties" not in m_data:
                    legacy_missing_columns = True
                member = Member(
                    id=UUID(m_data["id"]),
                    floor_id=floor_id,
                    type=m_data["type"],
                    name=m_data["name"],
                    width=m_data.get("width"),
                    height=m_data.get("height"),
                    depth=m_data.get("depth"),
                    pos_x=pos_x,
                    pos_y=pos_y,
                    pos_z=m_data.get("pos_z", 0.0),
                    offset_x=m_data.get("offset_x", 0.0),
                    offset_y=m_data.get("offset_y", 0.0),
                    offset_z=m_data.get("offset_z", 0.0),
                    grid_id_x=_grid_ref(m_data.get("grid_id_x")),
                    grid_id_y=_grid_ref(m_data.get("grid_id_y")),
                    geometry=WKTElement(polygon.wkt, srid=0),
                    is_confirmed=m_data.get("is_confirmed", False),
                    is_locked=m_data.get("is_locked", False),
                    is_deleted=m_data.get("is_deleted", False),
                    is_snapped=m_data.get("is_snapped", False),
                    confidence_score=m_data.get("confidence_score", 1.0),
                    integrity_status=integrity_enum,
                    integrity_message=m_data.get("integrity_message"),
                    rebar_size=m_data.get("rebar_size"),
                    formwork_type=m_data.get("formwork_type") or "NORMAL",
                    location_type=m_data.get("location_type") or "ABOVE_GROUND",
                    formwork_area=m_data.get("formwork_area"),
                    formwork_area_sfcgal=m_data.get("formwork_area_sfcgal"),
                    concrete_volume=m_data.get("concrete_volume"),
                    effective_area=m_data.get("effective_area"),
                    needs_review=m_data.get("needs_review", False),
                    review_reason=m_data.get("review_reason"),
                    review_source=m_data.get("review_source"),
                    offset_from_parent_x=m_data.get("offset_from_parent_x"),
                    offset_from_parent_y=m_data.get("offset_from_parent_y"),
                    offset_from_parent_z=m_data.get("offset_from_parent_z"),
                    # 人が選んだ入力・図面の出所（2026-08-11 是正）。
                    # **旧スナップショット（これらのキーが無い）は .get() で None になる**＝
                    # 従来どおりの復元結果になり、後方互換は保たれる。
                    # ただし旧スナップショットからの復元では元々これらが失われているため、
                    # 復元後に数量が動き得る事実は変わらない（下の警告で人へ伝える）
                    bottom_face_policy=m_data.get("bottom_face_policy"),
                    side_class=m_data.get("side_class"),
                    bottom_class=m_data.get("bottom_class"),
                    properties=m_data.get("properties"),
                    source_drawing_id=(UUID(m_data["source_drawing_id"])
                                       if m_data.get("source_drawing_id") else None),
                    source_page=m_data.get("source_page"),
                    source_bbox=m_data.get("source_bbox"),
                    ai_extracted=m_data.get("ai_extracted"),
                )
                invalidate_source_input(member)
                db.add(member)
                member_objs[m_data["id"]] = member
                if m_data.get("parent_member_id"):
                    parent_links[m_data["id"]] = m_data["parent_member_id"]
                members_restored += 1

                for o_data in m_data.get("openings", []):
                    opening_kwargs = dict(
                        id=UUID(o_data["id"]) if o_data.get("id") else uuid4(),
                        member_id=member.id,
                        type=o_data.get("type", "WIN"),
                        name=o_data.get("name"),
                        width=o_data.get("width", 0.0),
                        height=o_data.get("height", 0.0),
                        offset_x=o_data.get("offset_x", 0.0),
                        offset_z=o_data.get("offset_z", 0.0),
                        area=o_data.get("area"),
                        shape=o_data.get("shape"),
                        diameter=o_data.get("diameter"),
                    )
                    if o_data.get("is_deducted") is not None:
                        opening_kwargs["is_deducted"] = o_data["is_deducted"]
                    db.add(Opening(**opening_kwargs))

        if saved_anchors:
            await db.flush()  # 先に階を確定し、復元した階だけを参照させる
            for a_data in saved_anchors:
                db.add(Anchor(
                    id=UUID(str(a_data["id"])) if a_data.get("id") else uuid4(),
                    floor_id=UUID(str(a_data["floor_id"])) if a_data.get("floor_id") else None,
                    source_key=a_data.get("source_key"),
                    is_partial=a_data.get("is_partial", False),
                    project_id=project_id,
                    type=a_data["type"],
                    start_x=a_data.get("start_x", 0.0),
                    start_y=a_data.get("start_y", 0.0),
                    end_x=a_data.get("end_x", 0.0),
                    end_y=a_data.get("end_y", 0.0),
                    length=a_data.get("length", 0.0),
                    original_length=a_data.get("original_length"),
                    confidence=a_data.get("confidence", 1.0),
                ))

        # 親子リンクの復元（スナップショット外の親を指す旧データは安全に無視）
        if parent_links:
            await db.flush()
            for child_id, parent_id in parent_links.items():
                if parent_id in member_objs:
                    member_objs[child_id].parent_member_id = UUID(parent_id)

        if commit:
            await db.commit()
        else:
            await db.flush()
        if dropped_grid_refs:
            logger.warning(
                "復元対象外の通り芯を指す参照を %d 件落としました "
                "(project_id=%s)。部材は復元済みで、通り芯の紐付けだけが外れています",
                dropped_grid_refs, project_id,
            )
        if legacy_missing_columns:
            logger.warning(
                "旧形式のスナップショットから復元しました (project_id=%s)。"
                "耐圧盤の底面型枠の扱い・階段の詳細・図面の出所はこの記録に含まれておらず、"
                "復元後は未設定に戻ります。再計算すると数量が変わる可能性があります",
                project_id,
            )
        if legacy_missing_anchors:
            logger.warning(
                "旧形式のスナップショットには基準寸法線が含まれないため、"
                "現在のanchorsを保持しました (project_id=%s)",
                project_id,
            )
        return {"floors": floors_restored, "members": members_restored,
                "dropped_grid_refs": dropped_grid_refs,
                # 旧形式から戻した事実。API はこれを人へ伝える（黙って欠けさせない）
                "legacy_missing_columns": legacy_missing_columns,
                "legacy_missing_anchors": legacy_missing_anchors}
