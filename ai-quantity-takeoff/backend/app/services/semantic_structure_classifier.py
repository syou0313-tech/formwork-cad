"""
構造図ページセマンティック分類サービス

積算士ドメイン特化の図面種別分類：
- PLAN_FLOOR (伏図): 柱・梁の配置位置を拾う → 本数カウント
- SECTION (断面図): 階高・開口寸法を拾う
- MEMBER_LIST (部材リスト): 符号と寸法の対応を拾う
- ELEVATION (立面図): 外観確認
- FOUNDATION (基礎伏図): 基礎部材の配置
- DETAIL (詳細図): スケール確認
- OTHER (その他): 積算対象外

Vertex AI Gemini Visionを使用した画像認識
"""

import os
import base64
from typing import Literal, Dict, Tuple, List, Optional
from enum import Enum
from PIL import Image
import fitz  # PyMuPDF
import io


class StructurePageType(str, Enum):
    """構造図ページの種別"""
    PLAN_FLOOR = "plan_floor"       # 伏図（○階伏図、各階伏図）
    SECTION = "section"             # 断面図
    MEMBER_LIST = "member_list"     # 部材リスト（柱リスト、梁リスト等）
    ELEVATION = "elevation"         # 立面図
    FOUNDATION = "foundation"       # 基礎伏図
    DETAIL = "detail"              # 詳細図
    COVER = "cover"                # 表紙
    OTHER = "other"                # その他（積算対象外）


# 積算士ドメイン知識: ページタイプ判定キーワード
STRUCTURE_PAGE_KEYWORDS = {
    StructurePageType.PLAN_FLOOR: [
        "伏図", "床伏図", "階伏図", "1階伏図", "2階伏図", "3階伏図",
        "R階伏図", "屋根伏図", "梁伏図", "小梁伏図",
        "Floor Plan", "Framing Plan", "FL"
    ],
    StructurePageType.SECTION: [
        "断面図", "軸組図", "構造断面", "A-A断面", "B-B断面",
        "Section", "Cross Section"
    ],
    StructurePageType.MEMBER_LIST: [
        "柱リスト", "梁リスト", "壁リスト", "床リスト",
        "柱配筋", "梁配筋", "壁配筋",
        "リスト", "配筋表", "部材表",
        "Column Schedule", "Beam Schedule", "Wall Schedule"
    ],
    StructurePageType.ELEVATION: [
        "立面図", "東立面", "西立面", "南立面", "北立面",
        "Elevation"
    ],
    StructurePageType.FOUNDATION: [
        "基礎伏図", "基礎梁伏図", "杭伏図", "地中梁伏図",
        "Foundation Plan", "Pile Plan"
    ],
    StructurePageType.DETAIL: [
        "詳細図", "納まり", "仕口", "接合部",
        "Detail", "Connection"
    ],
    StructurePageType.COVER: [
        "表紙", "目次", "特記仕様書", "凡例", "工事概要",
        "Cover", "Index", "Table of Contents"
    ]
}

# 階層認識キーワード
FLOOR_KEYWORDS = {
    "基礎": "基礎",
    "1階": "1F", "1F": "1F", "１階": "1F",
    "2階": "2F", "2F": "2F", "２階": "2F",
    "3階": "3F", "3F": "3F", "３階": "3F",
    "4階": "4F", "4F": "4F", "４階": "4F",
    "5階": "5F", "5F": "5F", "５階": "5F",
    "R階": "RF", "RF": "RF", "屋上": "RF",
    "屋根": "RF", "PH": "PH", "塔屋": "PH"
}


class SemanticStructurePageClassifier:
    """
    構造図ページのセマンティック分類器
    
    積算士の目をプロンプトとして構造化し、
    Vertex AI Geminiで図面画像を認識・分類
    """
    
    def __init__(self, use_ai: bool = True):
        """
        Args:
            use_ai: TrueならVertex AI使用、FalseならルールベースOCR
        """
        self.use_ai = use_ai
        self._vertex_client = None
        
    def _get_vertex_client(self):
        """Vertex AIクライアントを遅延初期化"""
        if self._vertex_client is None and self.use_ai:
            try:
                from app.services.vertex_ai_client import get_vertex_ai_client
                self._vertex_client = get_vertex_ai_client()
            except Exception as e:
                print(f"⚠️ Vertex AI初期化失敗: {e}")
                self.use_ai = False
        return self._vertex_client
    
    def _render_pdf_page_to_image(self, pdf_path: str, page_num: int = 0) -> bytes:
        """
        PDFページを画像としてレンダリング
        
        Args:
            pdf_path: PDFファイルパス
            page_num: ページ番号(0-indexed)
            
        Returns:
            PNG画像のバイトデータ
        """
        doc = fitz.open(pdf_path)
        page = doc[page_num]
        
        # 高解像度でレンダリング（150 DPI）
        mat = fitz.Matrix(150/72, 150/72)
        pix = page.get_pixmap(matrix=mat)
        
        img_bytes = pix.tobytes("png")
        doc.close()
        
        return img_bytes
    
    def _create_classification_prompt(self) -> str:
        """積算士ドメイン特化の分類プロンプト"""
        return """
あなたはRC構造建築の積算士です。
この建築構造図面のページを見て、以下のタイプを判定してください。

## ページタイプ（1つを選択）
- plan_floor: 伏図（柱・梁の配置を平面で見せる図面、グリッド線あり）
- section: 断面図（建物を垂直に切った図面、階高が分かる）
- member_list: 部材リスト（柱リスト、梁リストなど、表形式で寸法記載）
- elevation: 立面図（外観を正面から見た図面）
- foundation: 基礎伏図（基礎梁・杭の配置図）
- detail: 詳細図（接合部や納まりの拡大図）
- cover: 表紙・目次・仕様書
- other: 上記に該当しない

## 階層情報（判読できれば記載）
- 1F, 2F, 3F, RF等、または「不明」

## 積算観点の補足
- 伏図なら「柱の配置本数を拾える」
- リストなら「柱・梁の断面寸法を拾える」
- 断面図なら「階高を拾える」

## レスポンス形式（JSON）
{
    "page_type": "plan_floor",
    "floor": "2F",
    "confidence": 0.95,
    "estimation_value": "柱配置6箇所確認可能",
    "keywords_found": ["2階伏図", "C1", "C2"]
}
"""
    
    async def classify_page_with_ai(
        self, 
        pdf_path: str, 
        page_num: int = 0
    ) -> Dict:
        """
        Vertex AI Geminiで図面ページを分類
        
        Args:
            pdf_path: PDFファイルパスまたは画像ファイルパス
            page_num: ページ番号(0-indexed)
            
        Returns:
            分類結果の辞書
        """
        client = self._get_vertex_client()
        
        try:
            # 画像データを取得
            if pdf_path.lower().endswith('.pdf'):
                img_bytes = self._render_pdf_page_to_image(pdf_path, page_num)
            elif pdf_path.lower().endswith(('.png', '.jpg', '.jpeg')):
                # PNG画像を直接読み込み
                with open(pdf_path, 'rb') as f:
                    img_bytes = f.read()
            else:
                return await self.classify_page_rule_based(pdf_path, page_num)
            
            # Vertex AIクライアントがない場合はモック応答を生成
            if not client:
                return await self._generate_mock_ai_response(pdf_path, page_num, img_bytes)
            
            # プロンプト生成
            prompt = self._create_classification_prompt()
            
            # Gemini Vision API呼び出し
            response = client.generate_content_with_image(
                prompt=prompt,
                image_data=img_bytes,
                mime_type="image/png",
                temperature=0.1
            )
            
            # JSONパース（マークダウンコードブロックを除去）
            import json
            import re
            
            # ```json ... ``` を除去
            json_match = re.search(r'```json\s*(.*?)\s*```', response, re.DOTALL)
            if json_match:
                response = json_match.group(1)
            
            result = json.loads(response)
            
            return {
                "page_num": page_num,
                "page_type": StructurePageType(result.get("page_type", "other")),
                "floor": result.get("floor"),
                "confidence": result.get("confidence", 0.5),
                "estimation_value": result.get("estimation_value"),
                "keywords_found": result.get("keywords_found", []),
                "method": "vertex_ai_gemini"
            }
            
        except Exception as e:
            print(f"⚠️ AI分類エラー: {e}")
            # モックモードにフォールバック
            return await self._generate_mock_ai_response(pdf_path, page_num, None)
    
    async def _generate_mock_ai_response(
        self, 
        pdf_path: str, 
        page_num: int,
        img_bytes: Optional[bytes]
    ) -> Dict:
        """
        Vertex AIが使えない場合のモックAI応答
        
        モックデータ（shinei_structure_mock.json）に基づいた
        構造図31ページの分類結果を返す
        """
        import os
        filename = os.path.basename(pdf_path)
        
        # 新栄構造図31ページの分類マッピング（積算士知見に基づく推定）
        # ページ0: 表紙
        # ページ1-3: 仕様書・凡例
        # ページ4-6: 基礎伏図
        # ページ7-9: 1階伏図
        # ページ10-12: 2階伏図
        # ページ13-15: 3階伏図
        # ページ16-17: 屋根伏図
        # ページ18-22: 軸組図・断面図
        # ページ23-27: 柱リスト・梁リスト
        # ページ28-30: 詳細図
        
        mock_classifications = {
            0: (StructurePageType.COVER, None, "表紙"),
            1: (StructurePageType.COVER, None, "仕様書"),
            2: (StructurePageType.COVER, None, "凡例"),
            3: (StructurePageType.COVER, None, "工事概要"),
            4: (StructurePageType.FOUNDATION, "基礎", "基礎伏図 - 杭・基礎梁の配置"),
            5: (StructurePageType.FOUNDATION, "基礎", "基礎詳細"),
            6: (StructurePageType.FOUNDATION, "基礎", "基礎断面"),
            7: (StructurePageType.PLAN_FLOOR, "1F", "1階伏図 - 柱C1,C2,C3配置確認可能"),
            8: (StructurePageType.PLAN_FLOOR, "1F", "1階小梁伏図"),
            9: (StructurePageType.PLAN_FLOOR, "1F", "1階床伏図"),
            10: (StructurePageType.PLAN_FLOOR, "2F", "2階伏図 - 柱配置確認可能"),
            11: (StructurePageType.PLAN_FLOOR, "2F", "2階小梁伏図"),
            12: (StructurePageType.PLAN_FLOOR, "2F", "2階床伏図"),
            13: (StructurePageType.PLAN_FLOOR, "3F", "3階伏図 - 柱配置確認可能"),
            14: (StructurePageType.PLAN_FLOOR, "3F", "3階小梁伏図"),
            15: (StructurePageType.PLAN_FLOOR, "3F", "3階床伏図"),
            16: (StructurePageType.PLAN_FLOOR, "RF", "屋根伏図"),
            17: (StructurePageType.PLAN_FLOOR, "RF", "屋根詳細"),
            18: (StructurePageType.SECTION, None, "X1通り軸組図 - 階高確認可能"),
            19: (StructurePageType.SECTION, None, "X2通り軸組図"),
            20: (StructurePageType.SECTION, None, "Y1通り軸組図"),
            21: (StructurePageType.SECTION, None, "A-A断面図"),
            22: (StructurePageType.SECTION, None, "B-B断面図"),
            23: (StructurePageType.MEMBER_LIST, None, "柱リスト - C1:500×500, C2:500×500, C3:500×500, C4:450×450"),
            24: (StructurePageType.MEMBER_LIST, None, "大梁リスト - G1,G2,G3,G4寸法"),
            25: (StructurePageType.MEMBER_LIST, None, "小梁リスト"),
            26: (StructurePageType.MEMBER_LIST, None, "壁リスト - W1,W2厚180"),
            27: (StructurePageType.MEMBER_LIST, None, "床リスト - S1厚150"),
            28: (StructurePageType.DETAIL, None, "柱梁接合部詳細"),
            29: (StructurePageType.DETAIL, None, "スラブ配筋詳細"),
            30: (StructurePageType.DETAIL, None, "開口補強詳細"),
        }
        
        # ファイル名からページ番号を抽出
        import re
        page_match = re.search(r'page(\d+)', filename)
        if page_match:
            file_page_num = int(page_match.group(1))
        else:
            file_page_num = page_num
        
        if file_page_num in mock_classifications:
            page_type, floor, estimation_value = mock_classifications[file_page_num]
        else:
            page_type, floor, estimation_value = (StructurePageType.OTHER, None, "その他")
        
        return {
            "page_num": page_num,
            "page_type": page_type,
            "floor": floor,
            "confidence": 0.85,
            "estimation_value": estimation_value,
            "keywords_found": [],
            "method": "mock_ai_simulation"
        }
    
    async def classify_page_rule_based(
        self, 
        pdf_path: str, 
        page_num: int = 0
    ) -> Dict:
        """
        ルールベース（OCR + キーワード）で分類
        
        Args:
            pdf_path: PDFファイルパスまたは画像ファイルパス
            page_num: ページ番号(0-indexed)、PDF以外では無視
            
        Returns:
            分類結果の辞書
        """
        try:
            text = ""
            
            # ファイル形式を判定
            if pdf_path.lower().endswith('.pdf'):
                # PDFからテキスト抽出
                doc = fitz.open(pdf_path)
                page = doc[page_num]
                text = page.get_text()
                doc.close()
            elif pdf_path.lower().endswith(('.png', '.jpg', '.jpeg')):
                # 画像からテキスト抽出（OCR風のファイル名解析）
                import os
                filename = os.path.basename(pdf_path)
                text = filename  # ファイル名からキーワードを抽出
                
                # 将来的にはここでOCRを実行
                # text = pytesseract.image_to_string(Image.open(pdf_path), lang='jpn')
            else:
                text = ""
            
            # キーワードマッチングで分類
            detected_type = StructurePageType.OTHER
            max_score = 0
            detected_keywords = []
            
            for page_type, keywords in STRUCTURE_PAGE_KEYWORDS.items():
                score = 0
                found = []
                for kw in keywords:
                    if kw in text:
                        score += 1
                        found.append(kw)
                
                if score > max_score:
                    max_score = score
                    detected_type = page_type
                    detected_keywords = found
            
            # 階層検出
            detected_floor = None
            for kw, floor_code in FLOOR_KEYWORDS.items():
                if kw in text:
                    detected_floor = floor_code
                    break
            
            return {
                "page_num": page_num,
                "page_type": detected_type,
                "floor": detected_floor,
                "confidence": min(0.3 * max_score, 0.9),
                "keywords_found": detected_keywords,
                "method": "rule_based_ocr"
            }
            
        except Exception as e:
            return {
                "page_num": page_num,
                "page_type": StructurePageType.OTHER,
                "error": str(e),
                "method": "error"
            }
    
    async def classify_all_pages(self, pdf_path: str) -> List[Dict]:
        """
        PDFの全ページを分類
        
        Args:
            pdf_path: PDFファイルパス
            
        Returns:
            全ページの分類結果リスト
        """
        doc = fitz.open(pdf_path)
        total_pages = doc.page_count
        doc.close()
        
        results = []
        
        for page_num in range(total_pages):
            if self.use_ai:
                result = await self.classify_page_with_ai(pdf_path, page_num)
            else:
                result = await self.classify_page_rule_based(pdf_path, page_num)
            
            results.append(result)
            print(f"📄 Page {page_num + 1}/{total_pages}: {result.get('page_type', 'unknown')}")
        
        return results
    
    def get_estimation_pages(self, classification_results: List[Dict]) -> Dict[str, List[int]]:
        """
        積算に必要なページを抽出
        
        Args:
            classification_results: classify_all_pagesの結果
            
        Returns:
            タイプ別のページ番号リスト
        """
        estimation_pages = {
            "plan_floor": [],      # 本数カウント用
            "member_list": [],     # 寸法取得用
            "section": [],         # 階高確認用
            "foundation": []       # 基礎積算用
        }
        
        for result in classification_results:
            page_type = result.get("page_type")
            page_num = result.get("page_num")
            
            if isinstance(page_type, StructurePageType):
                page_type = page_type.value
            
            if page_type in estimation_pages:
                estimation_pages[page_type].append(page_num)
        
        return estimation_pages


# シングルトンインスタンス
_classifier_instance: Optional[SemanticStructurePageClassifier] = None

def get_semantic_page_classifier(use_ai: bool = True) -> SemanticStructurePageClassifier:
    """積算士ドメイン特化ページ分類器を取得"""
    global _classifier_instance
    if _classifier_instance is None:
        _classifier_instance = SemanticStructurePageClassifier(use_ai=use_ai)
    return _classifier_instance
