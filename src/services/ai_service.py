import os
from typing import List, Dict, Any, Optional
import json
from pathlib import Path
try:
    from pdf2image import convert_from_path
except ImportError:
    convert_from_path = None

try:
    import openai
except ImportError:
    openai = None

from fastapi import UploadFile

class AIService:
    """
    AIを活用した図面解析サービス
    
    PDFを図面として読み込み、マルチモーダルAIに解析させることで
    構造化された積算データを抽出する。
    """
    
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        if self.api_key and openai:
            openai.api_key = self.api_key
            
    async def analyze_pdf(self, file_path: str) -> Dict[str, Any]:
        """互換性用: 単一ファイルの解析"""
        return await self.analyze_pdf_multi([file_path])

    async def analyze_pdf_multi(self, file_paths: List[str]) -> Dict[str, Any]:
        """
        複数のPDFファイルを一括解析し、統合されたプロジェクト情報と積算明細を返す
        
        Args:
            file_paths: PDFファイルの一時パスのリスト
            
        Returns:
            Dict: 解析結果（JSON）
        """
        # 1. 全PDFを画像に変換
        all_images = []
        for path in file_paths:
            # 各PDFから最初の3ページを取得 (デモ用)
            images = self._convert_pdf_to_images(path)[:3]
            if images:
                all_images.extend(images)
        
        if not all_images:
            raise ValueError("PDFから画像を生成できませんでした")
            
        # 2. AIによる解析
        if self.api_key and openai:
            try:
                return await self._analyze_with_openai(all_images)
            except Exception as e:
                print(f"AI解析エラー: {e}")
                return self._mock_analysis(all_images)
        else:
            print("OpenAI APIキーが設定されていない、またはopenaiライブラリがないため、モックデータを使用します")
            return self._mock_analysis(all_images)
    
    def _convert_pdf_to_images(self, pdf_path: str) -> List[Any]:
        """PDFを画像リストに変換"""
        if convert_from_path is None:
            print("pdf2imageライブラリが見つかりません")
            return []
            
        try:
            # popplerのパスはDocker環境のデフォルトを使用
            return convert_from_path(pdf_path)
        except Exception as e:
            print(f"画像変換エラー: {e}")
            return []

    async def _analyze_with_openai(self, images: List[Any]) -> Dict[str, Any]:
        """OpenAI GPT-4oを使用して画像を解析"""
        if not openai:
            raise RuntimeError("openai libraries are not installed.")
            
        import base64
        import io

        # 画像をBase64エンコード
        content_images = []
        for img in images:
            # 画像をリサイズしてトークン節約（長辺2000px程度に）
            img.thumbnail((2000, 2000))
            buffered = io.BytesIO()
            img.save(buffered, format="JPEG")
            img_str = base64.b64encode(buffered.getvalue()).decode("utf-8")
            content_images.append({
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/jpeg;base64,{img_str}"
                }
            })

        # システムプロンプト（型枠積算の専門家として振る舞う）
        system_prompt = """
あなたは熟練の建築積算士であり、AI図面解析のエキスパートです。
提供された建築図面（平面図・躯体図）を解析し、デジタル拾い出し（Digital Takeoff）に必要な「幾何学的なオブジェクトデータ」を抽出してください。

以下のJSONフォーマットで出力してください。
```json
{
    "success": true,
    "message": "解析コメント",
    "scale_inference": {
        "unit": "mm", 
        "pixels_per_unit": 数値（推定スケール。図中の寸法線から推測）
    },
    "detected_objects": [
        {
            "id": "一意のID",
            "type": "rect" | "line",
            "category": "wall" | "column" | "beam" | "slab",
            "label": "部材記号 (例: W1, C1, G1)",
            "geometry": {
                "x": 数値(pixel),
                "y": 数値(pixel),
                "width": 数値(pixel), 
                "height": 数値(pixel),
                "x1": 数値, "y1": 数値, "x2": 数値, "y2": 数値 (線の場合)
            },
            "confidence": 0.0〜1.0
        }
    ]
}
```

解析ルール:
1. **壁 (Wall)**: 二重線で囲まれた領域を検出。「W」や「EW」の記号があれば紐付ける。
2. **柱 (Column)**: 正方形または長方形の独立した領域。「C」記号を探す。
3. **梁 (Beam)**: 破線または実線で囲まれた細長い領域。「G」または「B」記号。
4. **座標**: 画像の左上を(0,0)としたピクセル座標で返してください。
5. **精度**: 確信度が低い場合でも、見逃しよりは検出過多（Over-detection）の方が修正しやすいため、積極的に拾ってください。
"""

        client = openai.AsyncOpenAI(api_key=self.api_key)
        
        response = await client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {
                    "role": "system",
                    "content": system_prompt
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "この図面から型枠拾い出し用の壁・柱・梁オブジェクトを検出してください。"},
                        *content_images
                    ]
                }
            ],
            response_format={"type": "json_object"},
            max_tokens=4000
        )

        result_text = response.choices[0].message.content
        return json.loads(result_text)

    def _mock_analysis(self, images: List[Any]) -> Dict[str, Any]:
        """AI解析のシミュレーション（新栄1丁目プロジェクトのデータを使用）"""
        
        # 1. 表示用の画像データを準備 (Base64)
        # 画像変換が成功していればその画像を使用、なければダミー画像
        import base64
        import io
        from PIL import Image, ImageDraw

        base64_image = None
        img_width = 800
        img_height = 1131 # A4 ratio approx

        if images and len(images) > 0:
            # 実際のPDFから変換された画像を使用
            target_img = images[0].copy()
            target_img.thumbnail((800, 800)) # 表示用にリサイズ
            img_width, img_height = target_img.size
            
            buffered = io.BytesIO()
            target_img.save(buffered, format="JPEG")
            base64_image = "data:image/jpeg;base64," + base64.b64encode(buffered.getvalue()).decode("utf-8")
        else:
            # ダミー図面を生成 (Pillowで描画)
            dummy_img = Image.new('RGB', (img_width, img_height), color='white')
            draw = ImageDraw.Draw(dummy_img)
            # 枠線
            draw.rectangle([50, 50, img_width-50, img_height-50], outline='black', width=2)
            # 通り芯
            for x in range(100, img_width-50, 150):
                draw.line([x, 50, x, img_height-50], fill='gray', width=1)
            for y in range(100, img_height-50, 150):
                draw.line([50, y, img_width-50, y], fill='gray', width=1)
            # 柱・壁らしきもの
            draw.rectangle([100, 100, 150, 150], fill='#e2e8f0', outline='black')
            draw.text((110, 110), "C1", fill='black')
            
            buffered = io.BytesIO()
            dummy_img.save(buffered, format="JPEG")
            base64_image = "data:image/jpeg;base64," + base64.b64encode(buffered.getvalue()).decode("utf-8")

        # 2. シミュレーションデータ + バウンディングボックス (box_2d)
        
        return {
            "success": True,
            "message": "AI解析が完了しました (Mock Mode)",
            "scale_inference": {
                "unit": "mm", 
                "pixels_per_unit": 0.5 # 1mm = 0.5px (Example)
            },
            "detected_objects": [
                # 柱 (Columns) - Grid Layout
                { "id": "m_c1", "type": "rect", "category": "column", "label": "C1", "geometry": { "x": 100, "y": 100, "width": 60, "height": 60 }, "confidence": 0.99 },
                { "id": "m_c2", "type": "rect", "category": "column", "label": "C2", "geometry": { "x": 400, "y": 100, "width": 60, "height": 60 }, "confidence": 0.99 },
                { "id": "m_c3", "type": "rect", "category": "column", "label": "C1", "geometry": { "x": 700, "y": 100, "width": 60, "height": 60 }, "confidence": 0.98 },
                { "id": "m_c4", "type": "rect", "category": "column", "label": "C2", "geometry": { "x": 100, "y": 500, "width": 60, "height": 60 }, "confidence": 0.99 },
                { "id": "m_c5", "type": "rect", "category": "column", "label": "C1", "geometry": { "x": 400, "y": 500, "width": 60, "height": 60 }, "confidence": 0.99 },
                { "id": "m_c6", "type": "rect", "category": "column", "label": "C3", "geometry": { "x": 700, "y": 500, "width": 70, "height": 70 }, "confidence": 0.97 },

                # 壁 (Walls) - Connecting Columns
                { "id": "m_w1", "type": "line", "category": "wall", "label": "W1 (200)", "geometry": { "x1": 160, "y1": 130, "x2": 400, "y2": 130 }, "confidence": 0.95 },
                { "id": "m_w2", "type": "line", "category": "wall", "label": "W1 (200)", "geometry": { "x1": 460, "y1": 130, "x2": 700, "y2": 130 }, "confidence": 0.95 },
                { "id": "m_w3", "type": "line", "category": "wall", "label": "W2 (180)", "geometry": { "x1": 160, "y1": 530, "x2": 400, "y2": 530 }, "confidence": 0.94 },
                { "id": "m_w4", "type": "line", "category": "wall", "label": "W2 (180)", "geometry": { "x1": 460, "y1": 530, "x2": 700, "y2": 530 }, "confidence": 0.94 },
                { "id": "m_w5", "type": "line", "category": "wall", "label": "W3", "geometry": { "x1": 130, "y1": 160, "x2": 130, "y2": 500 }, "confidence": 0.96 },
                { "id": "m_w6", "type": "line", "category": "wall", "label": "W3", "geometry": { "x1": 730, "y1": 160, "x2": 730, "y2": 500 }, "confidence": 0.96 },

                # 大梁 (Girders/Beams)
                { "id": "m_g1", "type": "line", "category": "beam", "label": "G1", "geometry": { "x1": 430, "y1": 160, "x2": 430, "y2": 500 }, "confidence": 0.92 },
                
                # スラブ (Slabs) - Area (内法寸法に調整: 柱・梁・壁の内側に納まるように)
                # 柱(60x60), 壁厚(約100px相当?), 梁幅(約150px相当?)
                # S1: 左上エリア. 左柱C1(100,100), 右柱C2(400,100). 下柱C4(100,500).
                # 梁G1がX=430にある. 壁W1がY=130にある. 壁W3がX=130にある.
                # 内法推定:
                # Top: Y=130(壁芯) + 壁厚/2 -> 130 + 50 = 180
                # Bottom: Y=530(壁芯) - 壁厚/2 -> 530 - 50 = 480
                # Left: X=130(壁芯) + 壁厚/2 -> 130 + 50 = 180
                # Right: X=430(梁芯) - 梁幅/2 -> 430 - 75 = 355
                
                { "id": "m_s1", "type": "rect", "category": "slab", "label": "S1 (t150)", "geometry": { "x": 180, "y": 180, "width": 175, "height": 300 }, "confidence": 0.85 },
                
                # S2: 右上エリア. 
                # Left: X=430(梁芯) + 梁幅/2 -> 430 + 75 = 505
                # Right: X=730(壁芯) - 壁厚/2 -> 730 - 50 = 680
                { "id": "m_s2", "type": "rect", "category": "slab", "label": "S2 (t180)", "geometry": { "x": 505, "y": 180, "width": 175, "height": 300 }, "confidence": 0.85 }
            ],
            "debug_image": base64_image,
            "image_width": img_width, 
            "image_height": img_height
        }

# シングルトンインスタンス
ai_service = AIService()
