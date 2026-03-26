
import shapely.geometry
from shapely.geometry import Polygon, box
import unittest

def calculate_step_formwork_area(step_poly: Polygon, obstacle_polys: list[Polygon], depth_mm: float) -> dict:
    """
    スラブ段差の型枠面積を計算する。
    
    Args:
        step_poly: 段差の領域（Polygon）
        obstacle_polys: 干渉する柱・壁・梁の領域（List[Polygon]）
        depth_mm: 段差の深さ（mm）
        
    Returns:
        dict: {
            "total_perimeter_mm": 全周長,
            "contact_length_mm": 干渉部分の長さ（型枠不要）,
            "effective_perimeter_mm": 有効周長,
            "formwork_area_sqm": 型枠面積(m2)
        }
    """
    # 1. 全周長の計算
    total_perimeter = step_poly.length
    
    # 2. 干渉部分（接触長）の計算
    contact_length = 0.0
    step_boundary = step_poly.boundary
    
    for obstacle in obstacle_polys:
        if step_poly.intersects(obstacle):
            # 段差の境界線と障害物の交差（共有）部分を取得
            intersection = step_boundary.intersection(obstacle)
            if not intersection.is_empty:
                contact_length += intersection.length
                
    # 3. 有効周長
    effective_perimeter = total_perimeter - contact_length
    
    # 4. 面積計算 (mm -> m変換)
    # 深さもmmなので、面積 = (有効周長mm * 深さmm) / 1,000,000
    area_sqm = (effective_perimeter * abs(depth_mm)) / 1_000_000.0
    
    return {
        "total_perimeter_mm": total_perimeter,
        "contact_length_mm": contact_length,
        "effective_perimeter_mm": effective_perimeter,
        "formwork_area_sqm": area_sqm
    }

class TestSlabStepCalculation(unittest.TestCase):
    
    def test_simple_box_step(self):
        """単純な1m x 1mの段差（障害物なし）"""
        # 1000mm x 1000mm の正方形
        step = box(0, 0, 1000, 1000)
        obstacles = []
        depth = 200 # 200mm
        
        result = calculate_step_formwork_area(step, obstacles, depth)
        
        self.assertEqual(result["total_perimeter_mm"], 4000)
        self.assertEqual(result["contact_length_mm"], 0)
        self.assertEqual(result["effective_perimeter_mm"], 4000)
        self.assertAlmostEqual(result["formwork_area_sqm"], (4000 * 200) / 1e6) # 0.8 m2

    def test_step_touching_column(self):
        """
        1m x 1m の段差の右辺が 500mm x 500mm の柱に接しているケース
        段差: (0,0) - (1000, 1000)
        柱: (1000, 250) - (1500, 750)  -> 接しているのは長さ500mm分
        """
        step = box(0, 0, 1000, 1000)
        # 柱は右側の辺の中央に接する
        col = box(1000, 250, 1500, 750) 
        
        depth = 100
        
        result = calculate_step_formwork_area(step, [col], depth)
        
        self.assertEqual(result["total_perimeter_mm"], 4000)
        # 接しているのは (1000, 250) to (1000, 750) の線分 = 長さ500
        self.assertAlmostEqual(result["contact_length_mm"], 500)
        self.assertAlmostEqual(result["effective_perimeter_mm"], 3500)
        self.assertAlmostEqual(result["formwork_area_sqm"], (3500 * 100) / 1e6) # 0.35 m2

    def test_step_corner_column(self):
        """
        コーナーに柱があるケース（入り隅）
        段差: (0,0) - (1000, 1000)
        柱: (800, 800) - (1200, 1200) -> 右上の角200x200が重なる...というか食い込んでいる？
        今回は「接している」判定なので、Stepの境界線と柱のPolygonのIntersectionを見る。
        
        もし柱が段差の内側にある場合（貫通）や、完全に外側にある場合は挙動が異なるが、
        ここでは「隣接・接触して型枠が不要になる」ケースを想定。
        
        SlabStepは通常「凹み」なので、柱がある部分は「凹んでいない」= 柱が壁になる。
        しかし、柱の面と段差の側面が一致しているなら型枠は不要。
        
        ケース：柱が段差領域の角をえぐっている場合。
        段差エリア定義から柱を除外した形状（L字型）に対して計算すべきだが、
        データ構造上「段差ポリゴン」と「柱ポリゴン」が別にある場合、
        段差ポリゴンが柱を含んでしまっているなら、まずは形状の差分を取る必要がある。
        
        この関数の前提: `step_poly` はすでに柱分が控除された「正味の段差形状」であるか、
        あるいは「柱の面」に接しているか。
        
        実装上の戦略として、PostGIS側で ST_Difference(step_geom, column_geom) をしてから
        このロジックに渡すのが正解。
        ここでは「L字型の正味ポリゴン」に対して、柱が埋まっている部分の境界線長さを引くテストを行う。
        """
        
        # L字型の段差（右上が欠けている、そこに柱がある）
        # 全体 1000x1000 から 右上 400x400 を引いた形
        base = box(0, 0, 1000, 1000)
        col_hole = box(600, 600, 1000, 1000) # 右上400x400
        step_l_shape = base.difference(col_hole)
        
        # 実際にそこに柱がある
        col = box(600, 600, 1200, 1200)
        
        depth = 300
        
        # L字形の周長
        # 外周: 1000(下) + 1000(左) + 600(上) + 600(右の中断) = 3200
        # 入隅部分: (600,600) -> (600,1000) の400 と (600,600) -> (1000,600) の400
        # 合計周長 = 1000+1000+600(top-edge)+400(inner-vertical)+400(inner-horizontal)+600(right-edge) ??
        # 座標で追う: (0,0)-(1000,0)-(1000,600)-(600,600)-(600,1000)-(0,1000)-(0,0)
        # 長さ: 1000 + 600 + 400 + 400 + 600 + 1000 = 4000
        # 元の正方形と同じ周長になる（凹ませても周長は変わらない法則）
        
        result = calculate_step_formwork_area(step_l_shape, [col], depth)
        
        self.assertEqual(result["total_perimeter_mm"], 4000)
        
        # 接触している部分（柱との境界）
        # (600,600)-(1000,600) 長さ400
        # (600,600)-(600,1000) 長さ400
        # 合計800mmが柱に接している -> 型枠不要
        
        self.assertAlmostEqual(result["contact_length_mm"], 800)
        self.assertAlmostEqual(result["effective_perimeter_mm"], 3200)
        self.assertAlmostEqual(result["formwork_area_sqm"], (3200 * 300) / 1e6)

if __name__ == '__main__':
    unittest.main()
