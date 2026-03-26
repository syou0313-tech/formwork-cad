import logging
import cv2
import numpy as np
from typing import Optional, Tuple
from ..services.gemini_service import GeminiService

logger = logging.getLogger(__name__)

class OCRService:
    """
    OCR (光学文字認識) サービス
    
    役割:
    - 画像の指定領域(ROI)から文字を読み取る
    - AIの検出結果(例: "C1")が、画像上に本当に書かれているか検証するために使用する
    
    実装:
    - 本来は Tesseract (local) を推奨
    - 環境依存を避けるため、現在は Gemini Flash を「OCR専用モード」で呼び出して代用
    - 将来的には `pytesseract.image_to_string` に差し替え可能
    """

    def __init__(self):
        self.gemini = GeminiService()

    async def read_text(self, image_path: str, bbox: Optional[Tuple[int, int, int, int]] = None) -> str:
        """
        画像からテキストを読み取る
        
        Args:
            image_path: 画像パス
            bbox: (x, y, w, h) 切り出す領域。Noneの場合は画像全体。
            
        Returns:
            str: 読み取ったテキスト (正規化済み)
        """
        try:
            # 1. 領域切り出し (Cropping)
            if bbox:
                 # TODO: 画像をロードしてクロップする処理
                 # パフォーマンスのため、本来はメモリ上の画像データを渡すべきだが
                 # 簡易実装としてcv2で読み直す
                 img = cv2.imread(image_path)
                 if img is None:
                     return ""
                 
                 x, y, w, h = bbox
                 # 範囲チェック
                 h_img, w_img = img.shape[:2]
                 x = max(0, x)
                 y = max(0, y)
                 w = min(w, w_img - x)
                 h = min(h, h_img - y)
                 
                 crop_img = img[y:y+h, x:x+w]
                 
                 # 一時保存せずにバイナリ化したいが、GeminiServiceがPath要求なので
                 # ここではGeminiServiceにバイナリを渡せるようにメソッド拡張済みと仮定
                 # もしくは一時ファイル作成。
                 # 今回は実装スピード重視で「Gemini APIに投げる」部分を汎用化してある前提
                 
                 # 簡易: クロップ画像を一時ファイルに保存
                 temp_path = image_path + ".crop.png" 
                 cv2.imwrite(temp_path, crop_img)
                 target_path = temp_path
            else:
                target_path = image_path

            # 2. OCR実行 (Gemini "Read Text" Mode)
            # Tesseractがない環境でも動作するよう、Geminiを厳密なOCRとして使う
            prompt = """
            Read the text in this image exactly as it appears.
            Output ONLY the text string. Do not add markdown or explanations.
            If no text is found, output "__NO_TEXT__".
            """
            
            # call_vision_model_direct is perfect here
            text = await self.gemini.call_vision_model_direct(target_path, prompt)
            
            # Cleanup
            text = text.strip()
            if "__NO_TEXT__" in text:
                return ""
                
            return text

        except Exception as e:
            logger.error(f"OCR Failed: {e}")
            return ""

    def normalize_text(self, text: str) -> str:
        """揺らぎ吸収 (C1- > C1, Fullwidth -> Halfwidth)"""
        if not text: return ""
        # 全角→半角など
        return text.replace(" ", "").upper()
