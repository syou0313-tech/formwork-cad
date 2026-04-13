"""
新栄1丁目 検証済みデータ → formwork-cad DB 投入スクリプト

shinei_verified_complete.json から全部材を読み込み、
grid座標計算 → Members/Openings テーブルに投入 → 積算実行
"""
import asyncio
import json
import sys
import os
from uuid import uuid4

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import select, text
from src.db.session import get_db_session
from src.db.models import Project, Floor, Member, Grid, Opening, User
from src.services.estimation_service import EstimationService

# データファイル
DATA_PATH = os.path.join(
    os.path.dirname(__file__), "..", "..",
    "ai-quantity-takeoff", "backend", "data", "mock_detections",
    "shinei_verified_complete.json"
)

PROJECT_NAME = "新栄1丁目 (Verified Import)"


def build_grid_coords(grid_system: dict) -> tuple[dict[str, float], dict[str, float]]:
    """通り芯ラベル → 座標(m) のマッピングを構築"""
    x_labels = grid_system['x_axis']
    y_labels = grid_system['y_axis']
    x_spans_mm = grid_system['x_spans_mm']
    y_spans_mm = grid_system['y_spans_mm']

    x_map = {}
    x_pos = 0.0
    for i, label in enumerate(x_labels):
        x_map[label] = x_pos / 1000.0  # mm → m
        if i < len(x_spans_mm):
            x_pos += x_spans_mm[i]

    y_map = {}
    y_pos = 0.0
    for i, label in enumerate(y_labels):
        y_map[label] = y_pos / 1000.0
        if i < len(y_spans_mm):
            y_pos += y_spans_mm[i]

    return x_map, y_map


def parse_grid_ref(grid_ref: str) -> tuple[str, str]:
    """'①-A' → ('①', 'A')"""
    parts = grid_ref.split('-')
    if len(parts) == 2:
        return parts[0], parts[1]
    return grid_ref, grid_ref


def get_grid_coord(grid_ref: str, x_map: dict, y_map: dict) -> tuple[float, float]:
    """'①-A' → (x_m, y_m)"""
    gx, gy = parse_grid_ref(grid_ref)
    x = x_map.get(gx, 0.0)
    y = y_map.get(gy, 0.0)
    return x, y


async def main():
    print(f"=== 新栄1丁目 データ投入 ===")

    # データ読み込み
    with open(DATA_PATH) as f:
        data = json.load(f)

    meta = data['metadata']
    grid_system = meta['grid_system']
    floor_heights = meta['floor_heights']
    x_map, y_map = build_grid_coords(grid_system)

    print(f"X通り芯: {x_map}")
    print(f"Y通り芯: {y_map}")

    async with get_db_session() as db:
        # 既存プロジェクト削除
        result = await db.execute(select(Project).where(Project.name == PROJECT_NAME))
        for p in result.scalars().all():
            await db.delete(p)
        await db.commit()

        # ユーザー取得
        result = await db.execute(select(User).where(User.email == "admin@example.com"))
        user = result.scalar_one_or_none()
        if not user:
            print("Admin user not found")
            return

        # プロジェクト作成
        project = Project(
            id=uuid4(),
            name=PROJECT_NAME,
            description="新栄1丁目 verified_complete.json からのインポート",
            organization_id=user.organization_id,
            created_by=user.id
        )
        db.add(project)

        # フロア作成
        floors = {}
        floor_order = ['1F', '2F', '3F', 'RF']
        for fname in floor_order:
            fh = floor_heights.get(fname, {})
            fl = Floor(
                id=uuid4(),
                project_id=project.id,
                name=fname,
                elevation=fh.get('fl_mm', 0) / 1000.0
            )
            db.add(fl)
            floors[fname] = fl

        # 地中梁用にB1Fフロアも作成
        fl_b1 = Floor(
            id=uuid4(),
            project_id=project.id,
            name="B1F",
            elevation=-1.0
        )
        db.add(fl_b1)
        floors['B1F'] = fl_b1

        await db.flush()

        # グリッド登録
        for label, coord in x_map.items():
            db.add(Grid(
                id=uuid4(),
                floor_id=floors['1F'].id,
                axis_type='X',
                label=label,
                coordinate=coord
            ))
        for label, coord in y_map.items():
            db.add(Grid(
                id=uuid4(),
                floor_id=floors['1F'].id,
                axis_type='Y',
                label=label,
                coordinate=coord
            ))

        member_count = 0
        opening_count = 0

        def create_member(floor_id, m_type, name, cx, cy, bot_z, w, h, d):
            """部材作成 (pos_z = 重心Z)"""
            return Member(
                id=uuid4(),
                floor_id=floor_id,
                type=m_type,
                name=name,
                pos_x=cx,
                pos_y=cy,
                pos_z=bot_z + h / 2,
                width=w,
                height=h,
                depth=d,
            )

        # === 柱 ===
        print("\n■ 柱")
        for col in data['columns']:
            w_m = col['dimensions']['width_mm'] / 1000
            d_m = col['dimensions']['depth_mm'] / 1000
            for loc in col['locations']:
                gx, gy = parse_grid_ref(f"{loc['grid_x']}-{loc['grid_y']}")
                cx = x_map.get(gx, 0.0)
                cy = y_map.get(gy, 0.0)
                for fname in loc['floors']:
                    fh = floor_heights.get(fname, {})
                    fl_m = fh.get('fl_mm', 0) / 1000
                    h_m = fh.get('height_mm', 3000) / 1000
                    m = create_member(floors[fname].id, 'COL', col['symbol'], cx, cy, fl_m, w_m, h_m, d_m)
                    db.add(m)
                    member_count += 1
        print(f"  → {member_count}本")

        # === 梁 (girders, secondary_beams, cantilevers) ===
        beam_count = 0
        for cat, beams in data['beams'].items():
            if cat == 'foundation_beams':
                continue  # 地中梁は別処理
            for beam in beams:
                w_m = beam['dimensions']['width_mm'] / 1000
                h_m = beam['dimensions']['height_mm'] / 1000
                m_type = 'GIR' if cat in ('girders', 'cantilevers') else 'BEM'

                for span in beam.get('spans', []):
                    from_ref = span['from_grid']
                    to_ref = span['to_grid']
                    fx, fy = get_grid_coord(from_ref, x_map, y_map)
                    tx, ty = get_grid_coord(to_ref, x_map, y_map)

                    # 方向判定: X方向 = Y座標が同じ, Y方向 = X座標が同じ
                    if abs(fy - ty) < 0.01:  # X方向梁
                        span_len = abs(tx - fx)
                        cx = (fx + tx) / 2
                        cy = fy
                        m_w = span_len  # width = スパン長
                        m_d = w_m       # depth = 梁幅
                    elif abs(fx - tx) < 0.01:  # Y方向梁
                        span_len = abs(ty - fy)
                        cx = fx
                        cy = (fy + ty) / 2
                        m_w = w_m       # width = 梁幅
                        m_d = span_len  # depth = スパン長
                    else:
                        # 斜め梁（片持等）
                        cx = (fx + tx) / 2
                        cy = (fy + ty) / 2
                        m_w = w_m
                        m_d = w_m

                    for fname in span.get('floors', []):
                        fh = floor_heights.get(fname, {})
                        fl_m = fh.get('fl_mm', 0) / 1000
                        floor_h = fh.get('height_mm', 3000) / 1000
                        # 梁は各階の天井レベル（上階FL）に配置
                        # 梁底面 = FL + 階高 - 梁成
                        bot_z = fl_m + floor_h - h_m
                        m = create_member(floors[fname].id, m_type, beam['symbol'], cx, cy, bot_z, m_w, h_m, m_d)
                        db.add(m)
                        beam_count += 1

        print(f"\n■ 梁（大梁/小梁/片持）")
        print(f"  → {beam_count}本")

        # === 地中梁 ===
        fgb_count = 0
        for beam in data['beams'].get('foundation_beams', []):
            w_m = beam['dimensions']['width_mm'] / 1000
            h_m = beam['dimensions']['height_mm'] / 1000

            for span in beam.get('spans', []):
                from_ref = span['from_grid']
                to_ref = span['to_grid']
                fx, fy = get_grid_coord(from_ref, x_map, y_map)
                tx, ty = get_grid_coord(to_ref, x_map, y_map)

                if abs(fy - ty) < 0.01:
                    span_len = abs(tx - fx)
                    cx, cy = (fx + tx) / 2, fy
                    m_w, m_d = span_len, w_m
                elif abs(fx - tx) < 0.01:
                    span_len = abs(ty - fy)
                    cx, cy = fx, (fy + ty) / 2
                    m_w, m_d = w_m, span_len
                else:
                    cx, cy = (fx + tx) / 2, (fy + ty) / 2
                    m_w, m_d = w_m, w_m

                # 地中梁底面 = GL - 梁成（仮にGL=0として）
                bot_z = -h_m
                m = create_member(floors['B1F'].id, 'FGB', beam['symbol'], cx, cy, bot_z, m_w, h_m, m_d)
                db.add(m)
                fgb_count += 1

        print(f"\n■ 地中梁")
        print(f"  → {fgb_count}本")

        # === 独立基礎 (柱直下に自動生成) ===
        fnd_count = 0
        FND_SIZE = 1.2  # 1200mm角
        FND_H = 0.8     # 800mm厚
        for col in data['columns']:
            for loc in col['locations']:
                if '1F' in loc['floors']:
                    gx, gy = parse_grid_ref(f"{loc['grid_x']}-{loc['grid_y']}")
                    cx = x_map.get(gx, 0.0)
                    cy = y_map.get(gy, 0.0)
                    m = create_member(floors['B1F'].id, 'FND', f"F-{col['symbol']}", cx, cy, -FND_H, FND_SIZE, FND_H, FND_SIZE)
                    db.add(m)
                    fnd_count += 1

        print(f"\n■ 独立基礎（柱直下自動生成）")
        print(f"  → {fnd_count}基")

        # === 壁 ===
        wall_count = 0
        for wall in data['walls']:
            t_m = wall['thickness_mm'] / 1000
            for loc in wall.get('locations', []):
                start_ref = loc['start_grid']
                end_ref = loc['end_grid']
                sx, sy = get_grid_coord(start_ref, x_map, y_map)
                ex, ey = get_grid_coord(end_ref, x_map, y_map)

                if abs(sy - ey) < 0.01:  # X方向壁
                    wall_len = abs(ex - sx)
                    cx, cy = (sx + ex) / 2, sy
                    m_w, m_d = wall_len, t_m
                elif abs(sx - ex) < 0.01:  # Y方向壁
                    wall_len = abs(ey - sy)
                    cx, cy = sx, (sy + ey) / 2
                    m_w, m_d = t_m, wall_len
                else:
                    cx, cy = (sx + ex) / 2, (sy + ey) / 2
                    m_w, m_d = t_m, t_m

                for fname in loc.get('floors', []):
                    fh = floor_heights.get(fname, {})
                    fl_m = fh.get('fl_mm', 0) / 1000
                    floor_h = fh.get('height_mm', 3000) / 1000
                    # 壁高さ = 階高 - 梁成（梁下まで）。標準梁成0.8mと仮定
                    beam_depth = 0.8
                    wall_h = floor_h - beam_depth

                    m = create_member(floors[fname].id, 'WAL', wall['symbol'], cx, cy, fl_m, m_w, wall_h, m_d)
                    db.add(m)
                    wall_count += 1

                    # 開口登録
                    for opn in loc.get('openings', []):
                        o = Opening(
                            id=uuid4(),
                            member_id=m.id,
                            type=opn.get('type', 'OTHER').upper(),
                            name=opn.get('symbol', 'OP'),
                            width=opn['width_mm'] / 1000,
                            height=opn['height_mm'] / 1000,
                            offset_x=0.0,
                            offset_z=opn.get('sill_height_mm', 0) / 1000,
                        )
                        db.add(o)
                        opening_count += 1

        print(f"\n■ 壁")
        print(f"  → {wall_count}枚, 開口{opening_count}件")

        # === スラブ ===
        slab_count = 0
        for slab in data['slabs']:
            t_m = slab['thickness_mm'] / 1000
            for loc in slab.get('locations', []):
                gr = loc.get('grid_range', {})
                x_range = gr.get('x', [])
                y_range = gr.get('y', [])
                if len(x_range) >= 2 and len(y_range) >= 2:
                    sx = x_map.get(x_range[0], 0.0)
                    ex = x_map.get(x_range[1], 0.0)
                    sy = y_map.get(y_range[0], 0.0)
                    ey = y_map.get(y_range[1], 0.0)
                    cx = (sx + ex) / 2
                    cy = (sy + ey) / 2
                    m_w = abs(ex - sx)
                    m_d = abs(ey - sy)

                    for fname in loc.get('floors', []):
                        fh = floor_heights.get(fname, {})
                        fl_m = fh.get('fl_mm', 0) / 1000
                        floor_h = fh.get('height_mm', 3000) / 1000
                        # スラブは各階の天井（上階FL）に配置
                        bot_z = fl_m + floor_h - t_m
                        m = create_member(floors[fname].id, 'SLB', slab['symbol'], cx, cy, bot_z, m_w, t_m, m_d)
                        db.add(m)
                        slab_count += 1

        print(f"\n■ スラブ")
        print(f"  → {slab_count}枚")

        # === 階段 ===
        stair_count = 0
        for stair in data.get('stairs', []):
            dims = stair.get('dimensions', {})
            stair_w = dims.get('width_mm', 1200) / 1000
            for loc in stair.get('locations', []):
                gr = loc.get('grid_range', {})
                x_range = gr.get('x', [])
                y_range = gr.get('y', [])
                if len(x_range) >= 2 and len(y_range) >= 2:
                    sx = x_map.get(x_range[0], 0.0)
                    ex = x_map.get(x_range[1], 0.0)
                    sy = y_map.get(y_range[0], 0.0)
                    ey = y_map.get(y_range[1], 0.0)

                    for fname in loc.get('floors', []):
                        fh = floor_heights.get(fname, {})
                        fl_m = fh.get('fl_mm', 0) / 1000
                        h_m = fh.get('height_mm', 3000) / 1000
                        m = create_member(floors[fname].id, 'STR', stair['symbol'], (sx+ex)/2, (sy+ey)/2, fl_m, stair_w, h_m, abs(ey-sy))
                        db.add(m)
                        stair_count += 1

        print(f"\n■ 階段")
        print(f"  → {stair_count}基")

        # === パラペット（屋上外周を自動生成） ===
        par_count = 0
        PAR_H = 0.6  # 600mm
        PAR_T = 0.15  # 150mm
        rf_fl = floor_heights.get('RF', {}).get('fl_mm', 9350) / 1000
        x_min = min(x_map.values())
        x_max = max(x_map.values())
        y_min = min(y_map.values())
        y_max = max(y_map.values())

        # 南北パラペット（X方向）
        for y_val in [y_min, y_max]:
            m = create_member(floors['RF'].id, 'PAR', 'PAR', (x_min+x_max)/2, y_val, rf_fl, x_max-x_min, PAR_H, PAR_T)
            db.add(m)
            par_count += 1

        # 東西パラペット（Y方向）
        for x_val in [x_min, x_max]:
            m = create_member(floors['RF'].id, 'PAR', 'PAR', x_val, (y_min+y_max)/2, rf_fl, PAR_T, PAR_H, y_max-y_min)
            db.add(m)
            par_count += 1

        print(f"\n■ パラペット（屋上外周自動生成）")
        print(f"  → {par_count}本")

        await db.commit()

        total = member_count + beam_count + fgb_count + fnd_count + wall_count + slab_count + stair_count + par_count
        print(f"\n{'='*50}")
        print(f"合計: {total}部材, 開口{opening_count}件")
        print(f"Project ID: {project.id}")
        print(f"{'='*50}")

        # 積算実行
        print("\n■ 積算実行中...")
        est_result = await EstimationService.calculate_project(db, project.id)
        print(f"  型枠面積: {est_result['summary']['total_formwork']} m²")
        print(f"  コンクリート: {est_result['summary']['total_concrete']} m³")
        print(f"  部材種別:")
        for t, info in est_result['summary']['by_type'].items():
            print(f"    {t}: {info['count']}件, 型枠{info['formwork']}m², コンクリ{info['concrete']}m³")

        print(f"\nDone! Project: {project.id}")


if __name__ == "__main__":
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
