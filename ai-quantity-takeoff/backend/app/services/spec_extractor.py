"""
仕様書から型枠仕様を抽出するサービス

Neuro-Symbolic AI積算システムの一部として、
仕様書ページから型枠種別・仕上げ指定を自動抽出します。
"""

from typing import Optional, List
import re
from pydantic import BaseModel, Field
from PIL import Image
import pytesseract

class FormworkSpecification(BaseModel):
    """型枠仕様スキーマ"""
    
    formwork_type: str = Field(
        description="型枠種別（普通合板/化粧/打放し）"
    )
    
    finish_type: Optional[str] = Field(
        default=None,
        description="仕上げ指定（打放しB種、塗装等）"
    )
    
    special_notes: Optional[str] = Field(
        default=None,
        description="特記事項"
    )
    
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="抽出の信頼度"
    )


class SpecificationExtractor:
    """仕様書抽出サービス"""
    
    def __init__(self):
        self.formwork_patterns = {
            "普通合板": [
                r"普通.*合板.*型枠",
                r"合板.*型枠",
                r"普通.*型枠"
            ],
            "化粧": [
                r"化粧.*型枠",
                r"化粧.*合板"
            ],
            "打放し": [
                r"打.*放.*し.*型枠",
                r"打放.*し",
                r"コンクリート.*打.*放.*し"
            ]
        }
        
        self.finish_patterns = {
            "打放しB種": r"打.*放.*し.*B.*種",
            "打放しC種": r"打.*放.*し.*C.*種",
            "塗装仕上げ": r"塗装.*仕上",
            "吹付仕上げ": r"吹.*付.*仕上"
        }
    
    def extract_text_from_image(self, image_path: str) -> str:
        """画像からOCRでテキストを抽出"""
        try:
            image = Image.open(image_path)
            # 日本語OCR
            text = pytesseract.image_to_string(image, lang='jpn')
            return text
        except Exception as e:
            print(f"❌ OCR failed: {e}")
            return ""
    
    def extract_formwork_type(self, text: str) -> tuple[str, float]:
        """型枠種別を抽出（正規表現ベース）"""
        
        for formwork_type, patterns in self.formwork_patterns.items():
            for pattern in patterns:
                if re.search(pattern, text, re.IGNORECASE):
                    # マッチした場合、信頼度を計算
                    confidence = 0.9 if "型枠" in pattern else 0.7
                    return formwork_type, confidence
        
        # マッチしない場合はデフォルト
        return "普通合板", 0.3
    
    def extract_finish_type(self, text: str) -> tuple[Optional[str], float]:
        """仕上げ指定を抽出"""
        
        for finish_type, pattern in self.finish_patterns.items():
            if re.search(pattern, text, re.IGNORECASE):
                return finish_type, 0.85
        
        return None, 0.0
    
    def extract_special_notes(self, text: str) -> Optional[str]:
        """特記事項を抽出"""
        
        # 「特記」「注意」などのキーワード周辺のテキストを抽出
        special_keywords = [r"特記.*事項", r"注意.*事項", r"備考"]
        
        for keyword in special_keywords:
            match = re.search(f"{keyword}[：:](.*?)(?:\n|$)", text)
            if match:
                return match.group(1).strip()
        
        return None
    
    def extract_formwork_specs(self, image_path: str) -> FormworkSpecification:
        """仕様書から型枠仕様を抽出（メイン関数）"""
        
        print(f"📄 仕様書を分析中: {image_path}")
        
        # OCRでテキスト抽出
        text = self.extract_text_from_image(image_path)
        
        if not text:
            print("⚠️ テキストが抽出できませんでした。デフォルト値を使用します。")
            return FormworkSpecification(
                formwork_type="普通合板",
                finish_type=None,
                special_notes=None,
                confidence=0.1
            )
        
        print(f"✅ テキスト抽出完了: {len(text)}文字")
        
        # 型枠種別の抽出
        formwork_type, formwork_confidence = self.extract_formwork_type(text)
        print(f"   型枠種別: {formwork_type} (信頼度: {formwork_confidence:.2f})")
        
        # 仕上げ指定の抽出
        finish_type, finish_confidence = self.extract_finish_type(text)
        if finish_type:
            print(f"   仕上げ: {finish_type} (信頼度: {finish_confidence:.2f})")
        
        # 特記事項の抽出
        special_notes = self.extract_special_notes(text)
        if special_notes:
            print(f"   特記事項: {special_notes}")
        
        # 総合信頼度（型枠種別と仕上げの平均）
        overall_confidence = (formwork_confidence + finish_confidence) / 2 if finish_type else formwork_confidence
        
        return FormworkSpecification(
            formwork_type=formwork_type,
            finish_type=finish_type,
            special_notes=special_notes,
            confidence=overall_confidence
        )


# テスト用のヘルパー関数
def test_extractor():
    """仕様書抽出のテスト"""
    
    extractor = SpecificationExtractor()
    
    # テストテキスト
    test_texts = [
        "型枠工事は普通合板型枠とする。",
        "化粧型枠を使用すること。",
        "コンクリート打放し仕上げ（B種）とする。",
        "型枠は打放し型枠とし、塗装仕上げとする。"
    ]
    
    for text in test_texts:
        print(f"\n--- テスト: {text} ---")
        formwork_type, confidence = extractor.extract_formwork_type(text)
        print(f"型枠種別: {formwork_type} (信頼度: {confidence:.2f})")
        
        finish_type, finish_conf = extractor.extract_finish_type(text)
        if finish_type:
            print(f"仕上げ: {finish_type} (信頼度: {finish_conf:.2f})")


if __name__ == "__main__":
    test_extractor()
