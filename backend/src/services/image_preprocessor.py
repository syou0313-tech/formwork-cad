# 翔理論: 画像前処理パイプライン
# モルフォロジー演算による構造線抽出

import cv2
import numpy as np
from pathlib import Path
import logging

logger = logging.getLogger(__name__)


class ImagePreprocessor:
    """
    構造図面の画像前処理サービス
    
    ディープリサーチレポートに基づく実装:
    - モルフォロジー演算で構造線を分離
    - テキスト・シンボルを除去
    - クリーンプレート画像を生成
    """
    
    def __init__(self, structural_line_thickness: int = 3):
        """
        Args:
            structural_line_thickness: 構造線と見なす最小の太さ（ピクセル）
        """
        self.structural_line_thickness = structural_line_thickness
    
    def load_image(self, image_path: str) -> np.ndarray:
        """画像を読み込む"""
        img = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise FileNotFoundError(f"画像が見つかりません: {image_path}")
        return img
    
    def extract_structural_lines(self, image: np.ndarray) -> np.ndarray:
        """
        モルフォロジー演算で構造線を抽出
        
        手順:
        1. 二値化
        2. 収縮（Erosion）で細い線を消去
        3. 膨張（Dilation）で残った線を復元
        4. オープニング処理でノイズ除去
        """
        # 二値化（白黒反転: 線を白に）
        _, binary = cv2.threshold(image, 200, 255, cv2.THRESH_BINARY_INV)
        
        # 構造要素（カーネル）の定義
        # 寸法線（約1px）より大きく、構造線（約3-5px）より小さい
        kernel_size = self.structural_line_thickness
        kernel = cv2.getStructuringElement(
            cv2.MORPH_RECT, 
            (kernel_size, kernel_size)
        )
        
        # 収縮: 細い線を消去
        eroded = cv2.erode(binary, kernel, iterations=1)
        
        # 膨張: 残った線を復元
        dilated = cv2.dilate(eroded, kernel, iterations=1)
        
        # オープニング: 微細なノイズを除去
        opened = cv2.morphologyEx(dilated, cv2.MORPH_OPEN, kernel)
        
        logger.info(f"構造線抽出完了: 入力サイズ={image.shape}, 出力サイズ={opened.shape}")
        
        return opened
    
    def remove_text_symbols(self, image: np.ndarray) -> np.ndarray:
        """
        Top-Hat変換でテキスト・シンボルを除去
        
        ホワイトトップハット変換により、小さな明るい領域（文字）を抽出し、
        元の画像から減算する
        """
        # 二値化
        _, binary = cv2.threshold(image, 200, 255, cv2.THRESH_BINARY_INV)
        
        # 大きな構造要素でオープニング
        # 文字サイズ（約10-20px）より大きいカーネル
        large_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 25))
        opened = cv2.morphologyEx(binary, cv2.MORPH_OPEN, large_kernel)
        
        # 元の画像からオープニング結果を引く → 文字が残る
        text_mask = cv2.subtract(binary, opened)
        
        # 元の画像から文字マスクを除去
        cleaned = cv2.subtract(binary, text_mask)
        
        logger.info("テキスト・シンボル除去完了")
        
        return cleaned
    
    def detect_line_weight(self, image: np.ndarray) -> dict:
        """
        線の太さを分析
        
        Returns:
            {
                "thin_lines": np.ndarray,   # 寸法線等
                "thick_lines": np.ndarray,  # 構造線
            }
        """
        _, binary = cv2.threshold(image, 200, 255, cv2.THRESH_BINARY_INV)
        
        # 細い線（1-2px）のマスク
        thin_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
        thin_eroded = cv2.erode(binary, thin_kernel, iterations=1)
        thin_dilated = cv2.dilate(thin_eroded, thin_kernel, iterations=1)
        thin_lines = cv2.subtract(binary, thin_dilated)
        
        # 太い線（3px以上）のマスク
        thick_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        thick_eroded = cv2.erode(binary, thick_kernel, iterations=1)
        thick_lines = cv2.dilate(thick_eroded, thick_kernel, iterations=1)
        
        return {
            "thin_lines": thin_lines,
            "thick_lines": thick_lines
        }
    
    def generate_clean_plate(self, image_path: str, output_suffix: str = "_clean") -> str:
        """
        クリーンプレート画像を生成して保存
        
        Args:
            image_path: 入力画像パス
            output_suffix: 出力ファイルのサフィックス
            
        Returns:
            出力画像のパス
        """
        # 画像読み込み
        image = self.load_image(image_path)
        
        # 構造線抽出
        structural = self.extract_structural_lines(image)
        
        # テキスト除去
        cleaned = self.remove_text_symbols(image)
        
        # 両方を合成（構造線を強調）
        result = cv2.bitwise_or(structural, cleaned)
        
        # 出力パス生成
        input_path = Path(image_path)
        output_path = input_path.parent / f"{input_path.stem}{output_suffix}{input_path.suffix}"
        
        # 保存（白黒反転して元の色調に戻す）
        result_inverted = cv2.bitwise_not(result)
        cv2.imwrite(str(output_path), result_inverted)
        
        logger.info(f"クリーンプレート生成完了: {output_path}")
        
        return str(output_path)
    
    def enhance_for_detection(self, image: np.ndarray) -> np.ndarray:
        """
        部材検出用に画像を強調処理
        
        - コントラスト強調
        - エッジ強調
        - ノイズ除去
        """
        # コントラスト強調（CLAHE）
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        enhanced = clahe.apply(image)
        
        # エッジ強調（アンシャープマスク）
        blurred = cv2.GaussianBlur(enhanced, (5, 5), 0)
        sharpened = cv2.addWeighted(enhanced, 1.5, blurred, -0.5, 0)
        
        # ノイズ除去（バイラテラルフィルタ）
        denoised = cv2.bilateralFilter(sharpened, 9, 75, 75)
        
        return denoised


# テスト用スクリプト
if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python image_preprocessor.py <image_path>")
        sys.exit(1)
    
    preprocessor = ImagePreprocessor()
    
    image_path = sys.argv[1]
    print(f"処理中: {image_path}")
    
    # クリーンプレート生成
    output_path = preprocessor.generate_clean_plate(image_path)
    print(f"出力: {output_path}")
    
    # 線の太さ分析
    image = preprocessor.load_image(image_path)
    line_weights = preprocessor.detect_line_weight(image)
    
    # 結果保存
    input_path = Path(image_path)
    thin_path = input_path.parent / f"{input_path.stem}_thin.png"
    thick_path = input_path.parent / f"{input_path.stem}_thick.png"
    
    cv2.imwrite(str(thin_path), cv2.bitwise_not(line_weights["thin_lines"]))
    cv2.imwrite(str(thick_path), cv2.bitwise_not(line_weights["thick_lines"]))
    
    print(f"細い線: {thin_path}")
    print(f"太い線: {thick_path}")
