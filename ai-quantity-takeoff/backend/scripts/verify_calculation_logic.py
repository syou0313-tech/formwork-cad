
"""
型枠数量積算ロジックの検証スクリプト
1. カラムの表面積 - 梁との接続面積（控除）
2. 壁の表面積 - 開口部面積（控除）
上記が幾何学的に正しく計算されているか確認する。
"""

import os
import sys
import os
import sys
import json
try:
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session
    from geoalchemy2.shape import to_shape
    from shapely.geometry import Polygon
    DB_AVAILABLE = True
except ImportError:
    print("[WARNING] DB libraries not found. DB verification will be skipped.")
    DB_AVAILABLE = False
import math

# プロジェクトルートをパスに追加
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if DB_AVAILABLE:
    DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/formwork_db")
    engine = create_engine(DATABASE_URL.replace("+asyncpg", ""))

def verify_calculations():
    with Session(engine) as session:
        print("--- 1. Column-Beam Deduction Verification ---")
        # ターゲット: 2Fの柱 C1 (400x400) と、それに接続する梁 G11 (300x500)
        # 期待値: 柱の表面積 (0.4 * 4 * 3.0 = 4.8m2) から、梁の断面 (0.3 * 0.5 = 0.15m2) が引かれるべき...
        # ※注: 実際には接続面の数や、スラブとの取り合いも関係するが、まずは単純な干渉チェック
        
        # C1 (2F) を取得
        c1 = session.execute(text("""
            SELECT id, width_mm, depth_mm, height_mm, ST_AsText(geometry) as wkt
            FROM spatial_columns 
            WHERE member_name = '柱 C1' AND floor = '2F'
            LIMIT 1
        """)).fetchone()
        
        if c1:
            print(f"Target Column: C1 (id={c1.id}) {c1.width_mm}x{c1.depth_mm}x{c1.height_mm}")
            
            # G11 (2F) を取得（C1と交差しているもの）
            g11 = session.execute(text("""
                SELECT id, width_mm, height_mm, ST_AsText(geometry) as wkt
                FROM spatial_beams 
                WHERE member_name = '大梁 G11' AND floor = '2F'
                AND ST_Intersects(geometry, ST_GeomFromText(:col_wkt, 4326))
            """), {"col_wkt": c1.wkt}).fetchone()
            
            if g11:
                print(f"Intersecting Beam: G11 (id={g11.id}) {g11.width_mm}x{g11.height_mm}")
                print("Deduction Logic Check: (To be implemented in Calculator Service)")
                print("Expected Deduction Area (approx): Beam Cross Section")
            else:
                print("No intersecting beam found for calculation check.")
        
        print("\n--- 2. Wall Opening Deduction Verification (High Priority) ---")
        # ターゲット: 壁 (W12) と AW-1
        # 壁の面積から、AW-1 (1.8 * 2.0 = 3.6m2) が控除されるか。
        # 0.5m2超なので控除対象。
        
        walls_with_openings = session.execute(text("""
            SELECT id, member_name, original_ai_data 
            FROM spatial_walls 
            WHERE original_ai_data::text LIKE '%AW-1%'
        """)).fetchall()
        
        for w in walls_with_openings:
            print(f"Wall: {w.member_name} (id={w.id})")
            ai_data = w.original_ai_data
            if ai_data and "openings" in ai_data:
                for op in ai_data["openings"]:
                    if op.get("symbol") == "AW-1":
                        dims = op.get("dimensions", {})
                        w_mm = dims.get("width_mm") or op.get("width")
                        h_mm = dims.get("height_mm") or op.get("height")
                        
                        if w_mm and h_mm:
                            area_m2 = (w_mm * h_mm) / 1000000
                            print(f"  Found Opening AW-1: {w_mm}x{h_mm} = {area_m2} m2")
                            if area_m2 > 0.5:
                                print(f"  -> DEDUCTION REQUIRED (> 0.5m2) [Schema: {'Nested' if dims.get('width_mm') else 'Flat'}]")
                            else:
                                 print("  -> NO DEDUCTION (<= 0.5m2)")
                        else:
                            print(f"  [WARNING] AW-1 found but dimensions missing: {op}")

def analyze_json_coverage():
    """
    shinei_verified.json を直接読み込み、データカバレッジ（階数、部材数）を分析する。
    DBの状態に依存せず、元データそのものを検証する。
    """
    print("\n" + "="*60)
    print("--- 3. Data Coverage Analysis (JSON Direct) ---")
    print("="*60)
    
    json_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "mock_detections", "shinei_verified.json")
    
    if not os.path.exists(json_path):
        print(f"[ERROR] JSON file not found: {json_path}")
        return

    try:
        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            
        print(f"File loaded: {os.path.basename(json_path)}")
        
        # 1. 階数の分析
        print("\n[Floor Coverage]")
        metadata_floors = data.get("metadata", {}).get("floors", {})
        print(f"Metadata definied floors: {metadata_floors}")
        
        # 実際のデータから階数を抽出
        detected_floors = set()
        
        # Columns
        col_count = 0
        for col in data.get("columns", []):
            col_count += 1
            for loc in col.get("locations", []):
                for f_name in loc.get("floors", []):
                    detected_floors.add(f_name)
                    
        # Beams
        beam_count = 0
        beams = data.get("beams", {})
        for cat in ["girders", "secondary_beams", "cantilevers"]:
            for b in beams.get(cat, []):
                beam_count += 1
                for span in b.get("spans", []):
                    for f_name in span.get("floors", []):
                        detected_floors.add(f_name)

        # Walls
        wall_count = 0
        for w in data.get("walls", []):
            wall_count += 1
            for loc in w.get("locations", []):
                for f_name in loc.get("floors", []):
                    detected_floors.add(f_name)

        # Slabs
        slab_count = 0
        for s in data.get("slabs", []):
            slab_count += 1
            for loc in s.get("locations", []):
                for f_name in loc.get("floors", []):
                    detected_floors.add(f_name)

        sorted_floors = sorted(list(detected_floors))
        print(f"Actually detected floors in elements: {sorted_floors}")
        
        # 2. 部材別カウント
        print("\n[Element Counts]")
        print(f"Columns: {col_count} types")
        print(f"Beams  : {beam_count} types")
        print(f"Walls  : {wall_count} types")
        print(f"Slabs  : {slab_count} types")
        
        # 3. 面積概算 (簡易)
        print("\n[Rough Area Estimation by Type]")
        # Slabs are the biggest contributor usually
        total_slab_area_m2 = 0.0
        
        # Grid sizes for estimation (simplified)
        # X spans: 3350, 3050, 1500, 7810, 1400 -> Total X approx 17m
        # Y spans: 1470, 3000, 1350, 3450, 1600, 5970 -> Total Y approx 16m
        # Total floor area approx 17*16 = 272m2 per floor?
        
        print("Calculating approximate slab areas based on grid definitions...")
        grid = data.get("metadata", {}).get("grid_system", {})
        x_spans = grid.get("x_spans_mm", [])
        y_spans = grid.get("y_spans_mm", [])
        total_x = sum(x_spans)
        total_y = sum(y_spans)
        
        floor_area_m2 = (total_x * total_y) / 1000000
        print(f"Total Grid Area (1 Floor): {floor_area_m2:.2f} m2")
        
        # Count number of slab floors occurences
        slab_floor_occurences = 0
        for s in data.get("slabs", []):
            for loc in s.get("locations", []):
                num_f = len(loc.get("floors", []))
                slab_floor_occurences += num_f
                
        estimated_total_slab_area = floor_area_m2 * slab_floor_occurences
        print(f"Total Slab Area (Estimate): {estimated_total_slab_area:.2f} m2 (assuming full coverage for {slab_floor_occurences} slab-floors)")
        
        # Wall Area Estimate
        total_wall_area_m2 = 0.0
        floor_height = 3.0 # Default 3m
        
        print("\nCalculating approximate wall areas...")
        for w in data.get("walls", []):
            thickness = w.get("thickness_mm", 200) / 1000
            for loc in w.get("locations", []):
                # Calculate length from grids if possible, or assume typical length
                # Here we leverage the fact that start_grid/end_grid might define length
                # Simplified: Just count them as "Major Walls"
                num_f = len(loc.get("floors", []))
                
                # Try to parse grid distance? Too complex for now, assume average wall length 10m?
                # or use PERIMETER.
                # Let's count Perimeter walls vs Internal?
                pass
                
        print("(Wall area calculation requires parsing grid coordinates - skipping for now)")
        
        print("\n" + "="*60)
        
    except Exception as e:
        print(f"[ERROR] Reading JSON: {e}")

if __name__ == "__main__":
    if DB_AVAILABLE:
        verify_calculations()
    # analyze_json_coverage()  # Run manually for coverage analysis
