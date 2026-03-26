"""
PDF図面からのベクターデータ抽出サービス
PyMuPDFを使用して、PDF内の線分・曲線・ポリゴンを抽出
"""

import fitz  # PyMuPDF (インポート名は fitz)
from typing import List, Dict, Tuple
import math


class VectorExtractor:
    """PDF図面からベクターデータを抽出するサービス"""
    
    def __init__(self):
        self.structural_layers = ["壁", "躯体", "Con", "Concrete", "Structure", "柱", "梁"]
    
    def extract_structural_lines(
        self, 
        pdf_path: str, 
        page_num: int = 0,
        filter_layers: bool = True
    ) -> List[Dict]:
        """
        躯体線（壁、柱、梁）のベクターパスを抽出
        
        Args:
            pdf_path: PDFファイルのパス
            page_num: ページ番号（0-indexed）
            filter_layers: OCGレイヤーフィルタリングを有効にするか
        
        Returns:
            [
                {
                    "type": "line" | "bezier" | "rect" | "polygon",
                    "points": [[x1, y1], [x2, y2], ...],
                    "layer": "壁",
                    "stroke_width": 1.0,
                    "color": [0, 0, 0]
                },
                ...
            ]
        """
        try:
            doc = fitz.open(pdf_path)
            
            if page_num >= len(doc):
                raise ValueError(f"ページ番号 {page_num} が範囲外です（総ページ数: {len(doc)}）")
            
            page = doc[page_num]
            
            # OCGレイヤーフィルタリング
            if filter_layers:
                self._filter_by_ocg(doc)
            
            # ベクターパスを取得（extended=True で詳細情報を取得）
            paths = page.get_drawings(extended=True)
            
            structural_lines = []
            
            for path in paths:
                # 属性によるフィルタリング（黒色かつ一定の太さ以上の線）
                if not self._is_structural_path(path):
                    continue
                
                # パス内の各描画要素を処理
                for item in path.get('items', []):
                    item_type = item[0]  # 'l', 'c', 're', etc.
                    
                    if item_type == "l":  # 直線 (line)
                        p1, p2 = item[1], item[2]
                        structural_lines.append({
                            "type": "line",
                            "points": [list(p1), list(p2)],
                            "layer": self._detect_layer(path),
                            "stroke_width": path.get('width', 1.0),
                            "color": path.get('color', [0, 0, 0])
                        })
                    
                    elif item_type == "c":  # ベジェ曲線 (curve)
                        p1, p2, p3, p4 = item[1], item[2], item[3], item[4]
                        # ベジェ曲線を直線集合に離散化
                        discretized_points = self.discretize_bezier(
                            [p1, p2, p3, p4], 
                            tolerance=1.0
                        )
                        structural_lines.append({
                            "type": "polyline",  # 離散化後は polyline として扱う
                            "points": discretized_points,
                            "layer": self._detect_layer(path),
                            "stroke_width": path.get('width', 1.0),
                            "color": path.get('color', [0, 0, 0])
                        })
                    
                    elif item_type == "re":  # 矩形 (rectangle)
                        rect = item[1]  # pymupdf.Rect
                        structural_lines.append({
                            "type": "rect",
                            "points": [
                                [rect.x0, rect.y0],
                                [rect.x1, rect.y0],
                                [rect.x1, rect.y1],
                                [rect.x0, rect.y1]
                            ],
                            "layer": self._detect_layer(path),
                            "stroke_width": path.get('width', 1.0),
                            "color": path.get('color', [0, 0, 0])
                        })
            
            doc.close()
            return structural_lines
        
        except Exception as e:
            print(f"❌ Error extracting vectors from PDF: {e}")
            raise
    
    def _filter_by_ocg(self, doc: fitz.Document) -> None:
        """
        OCG（Optional Content Groups）によるレイヤーフィルタリング
        不要なレイヤー（寸法線、文字、家具など）を非表示にする
        
        Args:
            doc: PyMuPDF Document オブジェクト
        """
        try:
            ocgs = doc.get_ocgs()
            if not ocgs:
                return  # OCG情報がない場合はスキップ
            
            for ocg_id, ocg_info in ocgs.items():
                layer_name = ocg_info.get('name', '')
                
                # 躯体関連レイヤーのみを有効化
                is_structural = any(
                    keyword in layer_name 
                    for keyword in self.structural_layers
                )
                
                # 非表示にすべきレイヤー（寸法線、文字など）
                should_hide = any(
                    keyword in layer_name 
                    for keyword in ["寸法", "文字", "家具", "設備", "Dimension", "Text"]
                )
                
                if should_hide or not is_structural:
                    doc.set_ocg(ocg_id, 0)  # 非表示
                else:
                    doc.set_ocg(ocg_id, 1)  # 表示
        
        except Exception as e:
            print(f"⚠️ Warning: OCG filtering failed: {e}")
            # OCGフィルタリングに失敗しても処理を続行
    
    def _is_structural_path(self, path: Dict) -> bool:
        """
        パスが躯体線かどうかを判定
        
        Args:
            path: PyMuPDFのパス情報
        
        Returns:
            躯体線と判定された場合 True
        """
        # ストローク（線画）であることを確認
        if path.get('stroke_opacity', 0) <= 0.1:
            return False
        
        # 線の太さが一定以上（0.1以上に緩和）
        if path.get('width', 0) < 0.1:
            return False
        
        # 色が黒系（グレースケール値が低い）
        color = path.get('color', [0, 0, 0])
        if isinstance(color, list) and len(color) >= 3:
            # RGB値の平均が0.3以下（黒っぽい）
            if sum(color[:3]) / 3 > 0.3:
                return False
        
        return True
    
    def _detect_layer(self, path: Dict) -> str:
        """
        パスが属するレイヤーを推定
        
        Args:
            path: PyMuPDFのパス情報
        
        Returns:
            レイヤー名（"壁", "柱", "梁", "不明"）
        """
        # TODO: より高度なレイヤー検出ロジック
        # 現時点では線の太さや色から推定
        width = path.get('width', 1.0)
        
        if width > 2.0:
            return "壁"
        elif width > 1.0:
            return "柱"
        else:
            return "梁"
    
    def discretize_bezier(
        self, 
        control_points: List[Tuple[float, float]], 
        tolerance: float = 1.0
    ) -> List[List[float]]:
        """
        3次ベジェ曲線を直線集合（Polyline）に離散化
        
        Args:
            control_points: 制御点 [P0, P1, P2, P3]
            tolerance: 許容誤差（ピクセル単位）
        
        Returns:
            離散化された点の配列 [[x1, y1], [x2, y2], ...]
        """
        if len(control_points) != 4:
            raise ValueError("ベジェ曲線には4つの制御点が必要です")
        
        P0, P1, P2, P3 = control_points
        
        # 適応的サンプリング（曲率に応じて分割数を調整）
        # 簡易実装: 固定分割数（実用的には曲率を計算して動的に調整）
        num_segments = max(10, int(self._bezier_length_estimate(control_points) / tolerance))
        
        points = []
        for i in range(num_segments + 1):
            t = i / num_segments
            # 3次ベジェ曲線の公式
            x = (
                (1 - t)**3 * P0[0] +
                3 * (1 - t)**2 * t * P1[0] +
                3 * (1 - t) * t**2 * P2[0] +
                t**3 * P3[0]
            )
            y = (
                (1 - t)**3 * P0[1] +
                3 * (1 - t)**2 * t * P1[1] +
                3 * (1 - t) * t**2 * P2[1] +
                t**3 * P3[1]
            )
            points.append([x, y])
        
        return points
    
    def _bezier_length_estimate(self, control_points: List[Tuple[float, float]]) -> float:
        """
        ベジェ曲線の長さを推定（制御多角形の長さで近似）
        
        Args:
            control_points: 制御点 [P0, P1, P2, P3]
        
        Returns:
            推定長さ
        """
        P0, P1, P2, P3 = control_points
        
        # 制御多角形の長さ
        length = (
            math.hypot(P1[0] - P0[0], P1[1] - P0[1]) +
            math.hypot(P2[0] - P1[0], P2[1] - P1[1]) +
            math.hypot(P3[0] - P2[0], P3[1] - P2[1])
        )
        
        return length
