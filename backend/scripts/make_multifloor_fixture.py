#!/usr/bin/env python3
"""多階プロジェクトの合成フィクスチャ生成（段階0-3・2026-08-01）

開発DBには複数階の実プロジェクトが1件も無い（最大159部材の実質単一階）。
「階をまたぐ誤控除」と「階数の2乗で増える計算量」を実測するには、
階数を自由に変えられる土台が先に要る。本スクリプトはその土台を作る。

## pos_z は階内相対のまま複製する（＝確定したZ基準そのもの）
複製した部材の pos_z は **階内相対のまま** 置く（階の elevation を足さない）。
2026-08-02 の段階2で「pos_z ＝ その階の床を0とした階内相対Z／世界座標は
pos_z + floors.elevation」を全アプリ共通の規約として確定したため、
本スクリプトの複製方法がそのまま正しい挙動になった
（規約の正典: backend/src/db/queries/spatial_queries.py 冒頭）。

作成当初（段階0）は「pos_z を絶対Zとして扱う階複製API（src/api/floors.py）と
取込側の実データが食い違う」状態を再現するための選択だったが、
段階2で API 側を階内相対へ揃えたので、両者は同じ規約になった。

使用方法:
  python scripts/make_multifloor_fixture.py \
      --source-project 45e3180f-0de0-46a4-9c49-8ee8b5026b5d \
      --floors 5 --floor-height 3.5 --name '_検証_多階フィクスチャ_5F'

元プロジェクトは読むだけで、一切変更しない（新しいプロジェクトとして作る）。
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

# バックエンドルートをパスに追加（他の scripts/ と同じ規約）
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from src.db.models import Floor, Grid, Member, Opening, Project  # noqa: E402
from src.db.session import get_db_session  # noqa: E402


@dataclass
class MultiFloorFixture:
    """生成結果（呼び出し側・テストが検証に使う）"""
    project_id: UUID
    project_name: str
    source_floor_name: str
    floor_count: int
    floor_height: float
    members_per_floor: int
    grids_per_floor: int
    openings_per_floor: int


async def _copy_geometry_verbatim(
    db: AsyncSession, table: str, columns: tuple[str, ...], id_map: dict[UUID, UUID],
) -> None:
    """複製先の幾何列を、原本の値のまま SQL で上書きする。

    PostGIS の SOLID フラグは EWKB/EWKT 出力に載らない（内部シリアライズにしか無い）。
    そのため ORM 経由の複製（geoalchemy2 は読取で ST_AsEWKB・書込で ST_GeomFromEWKT）は
    ソリッド性を落とし、複製部材の ST_Volume が 0・ST_3DArea が実面積、という
    原本と別物の挙動になる（2026-08-01 実測: 原本 3.15m3 → ORM複製 0m3）。
    数量が原本と変わってしまうため、幾何列だけは DB 内で datum を直接コピーする。
    """
    if not id_map:
        return
    assignments = ", ".join(f"{c} = src.{c}" for c in columns)
    await db.execute(
        text(
            f"UPDATE {table} AS dst SET {assignments} "
            f"FROM {table} AS src "
            "JOIN unnest(CAST(:old_ids AS uuid[]), CAST(:new_ids AS uuid[])) "
            "  AS idmap(old_id, new_id) ON src.id = idmap.old_id "
            "WHERE dst.id = idmap.new_id"
        ),
        {
            "old_ids": [str(k) for k in id_map],
            "new_ids": [str(v) for v in id_map.values()],
        },
    )


async def _pick_source_floor(db: AsyncSession, source_project_id: UUID,
                             source_floor_name: str | None) -> Floor:
    """複製元の階を決める。

    名前指定が無ければ「部材が最も多い階」を基準階とする。
    実測プロジェクトは 1F が0件・2F が157件という偏りがあり、
    先頭階を機械的に選ぶと部材0件のフィクスチャができてしまうため。
    """
    floors = (await db.execute(
        select(Floor).where(Floor.project_id == source_project_id).order_by(Floor.elevation)
    )).scalars().all()
    if not floors:
        raise ValueError(f"元プロジェクト {source_project_id} に階がありません")

    if source_floor_name is not None:
        for f in floors:
            if f.name == source_floor_name:
                return f
        names = "/".join(f.name for f in floors)
        raise ValueError(f"階「{source_floor_name}」がありません（存在する階: {names}）")

    counts = dict((await db.execute(
        select(Member.floor_id, func.count())
        .where(Member.floor_id.in_([f.id for f in floors]))
        .group_by(Member.floor_id)
    )).all())
    best = max(floors, key=lambda f: counts.get(f.id, 0))
    if counts.get(best.id, 0) == 0:
        raise ValueError(f"元プロジェクト {source_project_id} に部材が1件もありません")
    return best


async def build_multifloor_fixture(
    db: AsyncSession,
    source_project_id: UUID,
    floor_count: int,
    floor_height: float,
    new_project_name: str,
    source_floor_name: str | None = None,
) -> MultiFloorFixture:
    """元プロジェクトの1階分を floor_count 階ぶん複製した新プロジェクトを作る。

    階の登録高さ（Floor.elevation）は階高ぶん階段状（0, h, 2h, …）に入れるが、
    部材の pos_z は階内相対のまま複製する（モジュール docstring 参照）。
    通り芯も各階へ複製する（部材長さの解決に要るため）。
    """
    if floor_count < 1:
        raise ValueError("階数は1以上を指定してください")
    if floor_height <= 0:
        raise ValueError("階高は正の値を指定してください")

    src_project = (await db.execute(
        select(Project).where(Project.id == source_project_id)
    )).scalar_one_or_none()
    if src_project is None:
        raise ValueError(f"元プロジェクト {source_project_id} が見つかりません")

    src_floor = await _pick_source_floor(db, source_project_id, source_floor_name)

    src_grids = (await db.execute(
        select(Grid).where(Grid.floor_id == src_floor.id).order_by(Grid.label)
    )).scalars().all()
    src_members = (await db.execute(
        select(Member)
        .options(selectinload(Member.openings))
        .where(Member.floor_id == src_floor.id)
        .order_by(Member.name)
    )).scalars().all()
    opening_count = sum(len(m.openings or []) for m in src_members)

    # 元プロジェクトと同じ組織・作成者に属させる（現場一覧の絞り込みが効くように）
    new_project = Project(
        id=uuid4(),
        name=new_project_name,
        description=(f"段階0-3 合成フィクスチャ: {src_project.name} の "
                     f"{src_floor.name} を {floor_count} 階へ複製（階高 {floor_height}m）"),
        organization_id=src_project.organization_id,
        created_by=src_project.created_by,
        settings=dict(src_project.settings) if src_project.settings else None,
    )
    db.add(new_project)

    for i in range(floor_count):
        new_floor = Floor(
            id=uuid4(),
            project_id=new_project.id,
            name=f"{i + 1}F",
            elevation=i * floor_height,
        )
        db.add(new_floor)

        # 通り芯: 各階に同じ座標で複製する（部材の長さ解決が階内で完結するため）
        grid_map: dict[UUID, UUID] = {}
        for g in src_grids:
            new_grid_id = uuid4()
            grid_map[g.id] = new_grid_id
            db.add(Grid(id=new_grid_id, floor_id=new_floor.id, axis_type=g.axis_type,
                        label=g.label, coordinate=g.coordinate))

        # 部材: 幾何・数量値ごと複製する。pos_z は階内相対のまま（=現状の挙動）
        id_map: dict[UUID, UUID] = {}
        opening_id_map: dict[UUID, UUID] = {}
        new_members: dict[UUID, Member] = {}
        for m in src_members:
            new_id = uuid4()
            id_map[m.id] = new_id
            nm = Member(
                id=new_id,
                floor_id=new_floor.id,
                # 通り芯参照は複製先の階の通り芯へ張り替える（他階を指させない）
                grid_id_x=grid_map.get(m.grid_id_x) if m.grid_id_x else None,
                grid_id_y=grid_map.get(m.grid_id_y) if m.grid_id_y else None,
                offset_x=m.offset_x, offset_y=m.offset_y, offset_z=m.offset_z,
                pos_x=m.pos_x, pos_y=m.pos_y, pos_z=m.pos_z,
                type=m.type, name=m.name,
                width=m.width, height=m.height, depth=m.depth,
                is_confirmed=m.is_confirmed, is_locked=m.is_locked,
                is_deleted=m.is_deleted, is_snapped=m.is_snapped,
                confidence_score=m.confidence_score,
                integrity_status=m.integrity_status,
                integrity_message=m.integrity_message,
                rebar_size=m.rebar_size,
                formwork_type=m.formwork_type, location_type=m.location_type,
                # 幾何列はここで一旦入れ、直後に _copy_geometry_verbatim で
                # 原本の datum に入れ直す（ORM 経由だとソリッド性が落ちるため）
                geometry=m.geometry,
                solid_geometry=m.solid_geometry,
                net_geometry=m.net_geometry,
                concrete_volume=m.concrete_volume,
                solid_volume=m.solid_volume,
                formwork_area=m.formwork_area,
                formwork_area_sfcgal=m.formwork_area_sfcgal,
                effective_area=m.effective_area,
                needs_review=m.needs_review, review_reason=m.review_reason,
                geometry_hash=m.geometry_hash,
                offset_from_parent_x=m.offset_from_parent_x,
                offset_from_parent_y=m.offset_from_parent_y,
                offset_from_parent_z=m.offset_from_parent_z,
                is_anchor=m.is_anchor,
                relative_x=m.relative_x, relative_y=m.relative_y,
                pickup_order=m.pickup_order,
                # 図面出所は別プロジェクトの drawings を指すため引き継がない
                # （プロジェクトをまたぐ参照を作らない）
                source_drawing_id=None,
                source_page=m.source_page,
                source_bbox=m.source_bbox,
                ai_extracted=m.ai_extracted,
            )
            db.add(nm)
            new_members[new_id] = nm

            # 開口は数量（控除）に直結するので部材と一緒に複製する
            for o in (m.openings or []):
                new_opening_id = uuid4()
                opening_id_map[o.id] = new_opening_id
                db.add(Opening(
                    id=new_opening_id, member_id=new_id,
                    type=o.type, name=o.name,
                    width=o.width, height=o.height,
                    offset_x=o.offset_x, offset_z=o.offset_z,
                    area=o.area, is_deducted=o.is_deducted, edge_area=o.edge_area,
                    geometry=o.geometry, geometry_2d=o.geometry_2d,
                ))

        # 親子リンクは複製セット内で張り直す（外部＝元プロジェクトの部材は指さない）
        await db.flush()
        for m in src_members:
            if m.parent_member_id and m.parent_member_id in id_map:
                new_members[id_map[m.id]].parent_member_id = id_map[m.parent_member_id]

        # 幾何列は原本の datum をそのまま入れ直す（ソリッド性の欠落を防ぐ）
        await db.flush()
        await _copy_geometry_verbatim(
            db, Member.__tablename__,
            ("geometry", "solid_geometry", "net_geometry"), id_map,
        )
        await _copy_geometry_verbatim(
            db, Opening.__tablename__,
            ("geometry", "geometry_2d"), opening_id_map,
        )

    await db.commit()

    return MultiFloorFixture(
        project_id=new_project.id,
        project_name=new_project_name,
        source_floor_name=src_floor.name,
        floor_count=floor_count,
        floor_height=floor_height,
        members_per_floor=len(src_members),
        grids_per_floor=len(src_grids),
        openings_per_floor=opening_count,
    )


async def main() -> int:
    parser = argparse.ArgumentParser(description="多階の合成フィクスチャを生成する")
    parser.add_argument("--source-project", required=True,
                        help="複製元プロジェクトID（読むだけで変更しない）")
    parser.add_argument("--floors", type=int, default=5, help="生成する階数（既定5）")
    parser.add_argument("--floor-height", type=float, default=3.5,
                        help="階高（m・既定3.5）")
    parser.add_argument("--name", default=None,
                        help="新プロジェクト名（既定 _検証_多階フィクスチャ_{階数}F）")
    parser.add_argument("--source-floor", default=None,
                        help="複製元の階名（既定は部材が最も多い階）")
    args = parser.parse_args()

    name = args.name or f"_検証_多階フィクスチャ_{args.floors}F"

    async with get_db_session() as db:
        result = await build_multifloor_fixture(
            db=db,
            source_project_id=UUID(args.source_project),
            floor_count=args.floors,
            floor_height=args.floor_height,
            new_project_name=name,
            source_floor_name=args.source_floor,
        )

    print(f"複製元プロジェクト: {args.source_project}", file=sys.stderr)
    print(f"複製元の階: {result.source_floor_name}", file=sys.stderr)
    print(f"生成: {result.project_name} / {result.floor_count}階 "
          f"(階高 {result.floor_height}m)", file=sys.stderr)
    print(f"1階あたり 部材{result.members_per_floor}件 "
          f"通り芯{result.grids_per_floor}本 開口{result.openings_per_floor}件 "
          f"→ 合計部材 {result.members_per_floor * result.floor_count}件", file=sys.stderr)
    # プロジェクトIDだけを標準出力に出す（後続コマンドがそのまま食えるように）
    print(result.project_id)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
