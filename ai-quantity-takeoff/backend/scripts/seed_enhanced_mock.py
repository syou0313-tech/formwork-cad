#!/usr/bin/env python3
"""
充実したモックデータをシードするスクリプト
より現実的な建物構造（3x3グリッド、梁ネットワーク、複数スラブ）を生成
"""

import psycopg2
from psycopg2.extras import RealDictCursor
import os

DATABASE_URL = 'postgresql://postgres:postgres@db:5432/formwork_db'
DEMO_PROJECT_ID = "00000000-0000-0000-0000-000000000001"

def seed_enhanced_mock_data():
    """充実したモックデータをDBにシードする"""
    
    conn = psycopg2.connect(DATABASE_URL)
    conn.autocommit = True
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    try:
        print("🏗️ 充実したモック構造データを生成中...")
        
        # 既存データを削除
        cur.execute("DELETE FROM spatial_columns WHERE project_id = %s", (DEMO_PROJECT_ID,))
        cur.execute("DELETE FROM spatial_beams WHERE project_id = %s", (DEMO_PROJECT_ID,))
        cur.execute("DELETE FROM spatial_walls WHERE project_id = %s", (DEMO_PROJECT_ID,))
        cur.execute("DELETE FROM spatial_slabs WHERE project_id = %s", (DEMO_PROJECT_ID,))
        cur.execute("DELETE FROM member_master WHERE project_id = %s", (DEMO_PROJECT_ID,))
        print("✅ 既存データを削除")
        
        # ========================================
        # 部材マスター（MemberMaster）データの生成
        # ========================================
        import json
        
        # 柱マスター
        column_specs = {
            'C1': {'w': 500, 'd': 500, 'rebar': {"main": "12-D22", "hoop": "D10@100"}},
            'C2': {'w': 400, 'd': 600, 'rebar': {"main": "10-D22", "hoop": "D10@100"}},
            'C3': {'w': 350, 'd': 350, 'rebar': {"main": "8-D19", "hoop": "D10@150"}},
        }
        
        member_master_map = {} # code -> id
        
        for code, spec in column_specs.items():
            cur.execute("""
                INSERT INTO member_master (
                    project_id, member_code, member_type, member_name,
                    width_mm, depth_mm, concrete_fc, rebar_spec,
                    detected_by_ai, verified_by_user, created_at, updated_at
                )
                VALUES (%s, %s, 'column', %s, %s, %s, 24, %s, true, false, NOW(), NOW())
                RETURNING id
            """, (
                DEMO_PROJECT_ID, code, f"{code}柱",
                spec['w'], spec['d'], json.dumps(spec['rebar'])
            ))
            member_master_map[code] = cur.fetchone()['id']
            print(f"  マスター登録: {code} (ID: {member_master_map[code]})")
            
        # 梁マスター
        beam_specs = {
            'G1': {'w': 300, 'd': 600},
            'G2': {'w': 350, 'd': 700},
            'FG1': {'w': 400, 'd': 800},
        }
        
        for code, spec in beam_specs.items():
            name = f"{code}梁"
            cur.execute("""
                INSERT INTO member_master (
                    project_id, member_code, member_type, member_name,
                    width_mm, depth_mm, concrete_fc,
                    detected_by_ai, verified_by_user, created_at, updated_at
                )
                VALUES (%s, %s, 'beam', %s, %s, %s, 24, true, false, NOW(), NOW())
                RETURNING id
            """, (
                DEMO_PROJECT_ID, code, name,
                spec['w'], spec['d']
            ))
            member_master_map[code] = cur.fetchone()['id']
            print(f"  マスター登録: {code} (ID: {member_master_map[code]})")

        # 壁マスター
        wall_specs = {
            'W15': {'t': 150},
            'W18': {'t': 180},
            'W20': {'t': 200},
        }
        
        for code, spec in wall_specs.items():
             name = f"壁{spec['t']}"
             cur.execute("""
                INSERT INTO member_master (
                    project_id, member_code, member_type, member_name,
                    thickness_mm, concrete_fc,
                    detected_by_ai, verified_by_user, created_at, updated_at
                )
                VALUES (%s, %s, 'wall', %s, %s, 24, true, false, NOW(), NOW())
                RETURNING id
            """, (
                DEMO_PROJECT_ID, code, name, spec['t']
            ))
             member_master_map[code] = cur.fetchone()['id']
             print(f"  マスター登録: {code} (ID: {member_master_map[code]})")
             
        # スラブマスター
        slab_specs = {
            'S1': {'t': 150},
            'CS1': {'t': 180},
        }
        
        for code, spec in slab_specs.items():
             name = f"スラブ{spec['t']}"
             cur.execute("""
                INSERT INTO member_master (
                    project_id, member_code, member_type, member_name,
                    thickness_mm, concrete_fc,
                    detected_by_ai, verified_by_user, created_at, updated_at
                )
                VALUES (%s, %s, 'slab', %s, %s, 24, true, false, NOW(), NOW())
                RETURNING id
            """, (
                DEMO_PROJECT_ID, code, name, spec['t']
            ))
             member_master_map[code] = cur.fetchone()['id']
             print(f"  マスター登録: {code} (ID: {member_master_map[code]})")

        # ========================================
        # 建物パラメータ（現実的な3階建てRC造）
        # ========================================
        FLOOR_HEIGHT_MM = 2800  # 階高 2.8m
        NUM_FLOORS = 3
        
        # グリッドスパン（メートル単位）
        GRID_X = [0.0, 4.0, 8.0, 12.0]  # X方向グリッド（4mスパン x 3）
        GRID_Y = [0.0, 3.5, 7.0]         # Y方向グリッド（3.5mスパン x 2）
        
        # 柱サイズ（マスター参照のため辞書は簡素化、サイズはマスターから引くのが理想だがここは単純化）
        COLUMN_SIZES = {
            'C1': {'w': 500, 'd': 500},
            'C2': {'w': 400, 'd': 600}, 
            'C3': {'w': 350, 'd': 350},
        }
        
        # ========================================
        # 柱の配置（4x3 = 12本）
        # ========================================
        columns_created = 0
        column_positions = []  # 梁生成用に位置を記録
        
        for ix, x in enumerate(GRID_X):
            for iy, y in enumerate(GRID_Y):
                # 柱タイプを位置に応じて決定
                if (ix == 0 or ix == len(GRID_X)-1) and (iy == 0 or iy == len(GRID_Y)-1):
                    col_type = 'C1'
                elif ix == 0 or ix == len(GRID_X)-1 or iy == 0 or iy == len(GRID_Y)-1:
                    col_type = 'C2'
                else:
                    col_type = 'C3'
                
                size = COLUMN_SIZES[col_type]
                half_w = (size['w'] / 1000.0) / 2.0
                half_d = (size['d'] / 1000.0) / 2.0
                master_id = member_master_map[col_type]
                
                polygon = f'''POLYGON((
                    {x - half_w} {y - half_d},
                    {x + half_w} {y - half_d},
                    {x + half_w} {y + half_d},
                    {x - half_w} {y + half_d},
                    {x - half_w} {y - half_d}
                ))'''.replace('\n', ' ').replace('  ', ' ')
                
                cur.execute("""
                    INSERT INTO spatial_columns (
                        project_id, geometry, width_mm, depth_mm, height_mm,
                        column_type_name, member_master_id, layer, status, edited_by_user, created_at, updated_at
                    )
                    VALUES (%s, ST_GeomFromText(%s, 4326), %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                """, (
                    DEMO_PROJECT_ID, polygon,
                    size['w'], size['d'], FLOOR_HEIGHT_MM * NUM_FLOORS,
                    col_type, master_id, 'L1_AI', 'detected', False
                ))
                
                column_positions.append({'x': x, 'y': y, 'type': col_type, 'ix': ix, 'iy': iy})
                columns_created += 1
                print(f"  柱 {col_type} at ({x:.1f}, {y:.1f}) Grid=X{ix+1}-Y{iy+1}")
        
        print(f"✅ 柱 {columns_created} 本を登録")
        
        # ========================================
        # 梁の配置（X方向 + Y方向のグリッド梁）
        # ========================================
        beams_created = 0
        BEAM_WIDTH_MM = 300
        BEAM_HEIGHT_MM = 600
        beam_type = 'G1'
        master_id_beam = member_master_map[beam_type]
        
        # X方向の梁（各Y座標で水平）
        for iy, y in enumerate(GRID_Y):
            for i in range(len(GRID_X) - 1):
                sx, ex = GRID_X[i], GRID_X[i+1]
                beam_name = f"GX{iy+1}-{i+1}"
                length_mm = int(abs(ex - sx) * 1000)
                
                # バッファで生成（幅15cm = 0.15m）
                linestring = f'LINESTRING({sx} {y}, {ex} {y})'
                
                cur.execute("""
                    INSERT INTO spatial_beams (
                        project_id, geometry, width_mm, height_mm, length_mm,
                        beam_type_name, member_master_id, layer, status, edited_by_user, created_at, updated_at
                    )
                    VALUES (%s, ST_Buffer(ST_GeomFromText(%s, 4326)::geography, 0.15)::geometry,
                            %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                """, (
                    DEMO_PROJECT_ID, linestring,
                    BEAM_WIDTH_MM, BEAM_HEIGHT_MM, length_mm,
                    beam_type, master_id_beam, 'L1_AI', 'detected', False
                ))
                beams_created += 1
                print(f"  梁 {beam_name}: ({sx:.1f}, {y:.1f}) -> ({ex:.1f}, {y:.1f})")
        
        # Y方向の梁（各X座標で垂直）
        for ix, x in enumerate(GRID_X):
            for i in range(len(GRID_Y) - 1):
                sy, ey = GRID_Y[i], GRID_Y[i+1]
                beam_name = f"GY{ix+1}-{i+1}"
                length_mm = int(abs(ey - sy) * 1000)
                
                linestring = f'LINESTRING({x} {sy}, {x} {ey})'
                
                cur.execute("""
                    INSERT INTO spatial_beams (
                        project_id, geometry, width_mm, height_mm, length_mm,
                        beam_type_name, member_master_id, layer, status, edited_by_user, created_at, updated_at
                    )
                    VALUES (%s, ST_Buffer(ST_GeomFromText(%s, 4326)::geography, 0.15)::geometry,
                            %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                """, (
                    DEMO_PROJECT_ID, linestring,
                    BEAM_WIDTH_MM, BEAM_HEIGHT_MM, length_mm,
                    beam_type, master_id_beam, 'L1_AI', 'detected', False
                ))
                beams_created += 1
                print(f"  梁 {beam_name}: ({x:.1f}, {sy:.1f}) -> ({x:.1f}, {ey:.1f})")
        
        print(f"✅ 梁 {beams_created} 本を登録")
        
        # ========================================
        # 壁の配置（外周壁 + 一部内壁）
        # ========================================
        walls_created = 0
        WALL_THICKNESS_MM = 180
        WALL_HEIGHT_MM = 2800
        
        wall_configs = [
            # (始点x, 始点y, 終点x, 終点y, 名前, Type)
            (0.0, 0.0, 12.0, 0.0, "W-S", "W18"),
            (0.0, 7.0, 12.0, 7.0, "W-N", "W18"),
            (0.0, 0.0, 0.0, 7.0, "W-W", "W18"),
            (12.0, 0.0, 12.0, 7.0, "W-E", "W18"),
            (6.0, 0.0, 6.0, 7.0, "W-C1", "W15"),
            (0.0, 3.5, 6.0, 3.5, "W-C2", "W15"),
        ]
        
        for sx, sy, ex, ey, wall_name, w_type in wall_configs:
            # 壁を矩形ポリゴンとして生成
            thickness = WALL_THICKNESS_MM / 1000.0 / 2.0
            master_id_wall = member_master_map[w_type]
            
            if abs(ex - sx) > abs(ey - sy):
                # 水平壁
                polygon = f'''POLYGON((
                    {sx} {sy - thickness},
                    {ex} {sy - thickness},
                    {ex} {sy + thickness},
                    {sx} {sy + thickness},
                    {sx} {sy - thickness}
                ))'''.replace('\n', ' ').replace('  ', ' ')
            else:
                # 垂直壁
                polygon = f'''POLYGON((
                    {sx - thickness} {sy},
                    {sx + thickness} {sy},
                    {sx + thickness} {ey},
                    {sx - thickness} {ey},
                    {sx - thickness} {sy}
                ))'''.replace('\n', ' ').replace('  ', ' ')
            
            cur.execute("""
                INSERT INTO spatial_walls (
                    project_id, geometry, thickness_mm, height_mm,
                    wall_type_name, member_master_id, layer, status, edited_by_user, created_at, updated_at
                )
                VALUES (%s, ST_GeomFromText(%s, 4326), %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
            """, (
                DEMO_PROJECT_ID, polygon,
                WALL_THICKNESS_MM, WALL_HEIGHT_MM,
                w_type, master_id_wall, 'L1_AI', 'detected', False
            ))
            walls_created += 1
            print(f"  壁 {wall_name} ({w_type}): ({sx:.1f}, {sy:.1f}) -> ({ex:.1f}, {ey:.1f})")
        
        print(f"✅ 壁 {walls_created} 枚を登録")
        
        # ========================================
        # スラブの配置（各フロアに1枚ずつ）
        # ========================================
        slabs_created = 0
        SLAB_THICKNESS_MM = 150
        slab_type = 'S1'
        master_id_slab = member_master_map[slab_type]
        
        # 建物全体を覆うスラブ
        min_x, max_x = min(GRID_X), max(GRID_X)
        min_y, max_y = min(GRID_Y), max(GRID_Y)
        
        for floor in range(1, NUM_FLOORS + 1):
            slab_name = f"S-{floor}F"
            polygon = f'''POLYGON((
                {min_x} {min_y},
                {max_x} {min_y},
                {max_x} {max_y},
                {min_x} {max_y},
                {min_x} {min_y}
            ))'''.replace('\n', ' ').replace('  ', ' ')
            
            cur.execute("""
                INSERT INTO spatial_slabs (
                    project_id, geometry, thickness_mm,
                    slab_type_name, member_master_id, layer, status, edited_by_user, created_at, updated_at
                )
                VALUES (%s, ST_GeomFromText(%s, 4326), %s, %s, %s, %s, %s, %s, NOW(), NOW())
            """, (
                DEMO_PROJECT_ID, polygon,
                SLAB_THICKNESS_MM, slab_type, master_id_slab, 'L1_AI', 'detected', False
            ))
            slabs_created += 1
            print(f"  スラブ {slab_name}: ({min_x:.1f}, {min_y:.1f}) - ({max_x:.1f}, {max_y:.1f})")
        
        print(f"✅ スラブ {slabs_created} 枚を登録")
        
        # ========================================
        # サマリー
        # ========================================
        print("\n" + "=" * 50)
        print("📊 登録完了サマリー:")
        print("=" * 50)
        print(f"  柱: {columns_created} 本")
        print(f"  梁: {beams_created} 本")
        print(f"  壁: {walls_created} 枚")
        print(f"  スラブ: {slabs_created} 枚")
        print(f"  合計部材数: {columns_created + beams_created + walls_created + slabs_created}")
        print("=" * 50)
        
    except Exception as e:
        print(f"❌ エラー: {e}")
        import traceback
        traceback.print_exc()
    finally:
        cur.close()
        conn.close()


if __name__ == '__main__':
    seed_enhanced_mock_data()
