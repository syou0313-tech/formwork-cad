
import os
import json
import base64
import requests
from typing import Dict, Any, Optional

class GeminiService:
    """
    Google Gemini Vision API と通信するためのサービス
    """

    def __init__(self):
        self.api_key = os.getenv("GOOGLE_API_KEY")
        if not self.api_key:
            print("[WARN] GOOGLE_API_KEY is not set. Gemini API calls will fail.")
        
        # モデル名 (必要に応じて環境変数で切り替え可能にする)
        self.model = "gemini-1.5-pro-latest" 
        self.api_endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"

    def analyze_image(self, image_path: str, prompt: str) -> Dict[str, Any]:
        """
        画像を解析し、JSONレスポンスを取得する
        APIキーがない場合は、開発用モックレスポンスを返す（フォールバック）
        """
        if not self.api_key:
            print("[WARN] API Key missing. Returning MOCK response for development.")
            # 開発用モックレスポンス
            return {
                "C1": {
                    "type": "column",
                    "count": 4,
                    "dimensions": { "width_mm": 700, "depth_mm": 700 },
                    "locations": ["X1-Y1", "X3-Y3"] 
                },
                "G1": {
                    "type": "girder",
                    "count": 2,
                    "dimensions": { "width_mm": 450, "depth_mm": 900 },
                    "locations": ["X1-Y2", "X2-Y2"]
                },
                "W1": {
                    "type": "wall",
                    "count": 1,
                    "dimensions": { "thickness_mm": 250 },
                    "locations": ["X5-Y5"]
                }
            }

        try:
            # 画像をBase64エンコード
            with open(image_path, "rb") as image_file:
                image_data = base64.b64encode(image_file.read()).decode("utf-8")

            # リクエストペイロード作成
            payload = {
                "contents": [
                    {
                        "parts": [
                            {"text": prompt},
                            {
                                "inline_data": {
                                    "mime_type": "image/png", # 拡張子に応じて変えるべきだが、一旦png固定
                                    "data": image_data
                                }
                            }
                        ]
                    }
                ],
                "generationConfig": {
                    "temperature": 0.1,
                    "topK": 32,
                    "topP": 1,
                    "maxOutputTokens": 4096,
                    "responseMimeType": "application/json" # JSONモード強制
                }
            }

            headers = {
                "Content-Type": "application/json"
            }

            # API呼び出し
            print(f"[INFO] Sending request to Gemini ({self.model})...")
            response = requests.post(self.api_endpoint, headers=headers, json=payload)
            
            if response.status_code != 200:
                print(f"[ERROR] Gemini API Error: {response.status_code} - {response.text}")
                return {"error": f"API Error: {response.text}"}

            # レスポンス解析
            result = response.json()
            
            # candidates[0].content.parts[0].text にJSON文字列が入っているはず
            try:
                text_content = result["candidates"][0]["content"]["parts"][0]["text"]
                parsed_json = json.loads(text_content)
                return parsed_json
            except (KeyError, IndexError, json.JSONDecodeError) as e:
                print(f"[ERROR] Failed to parse Gemini response: {e}")
                print(f"Raw Response: {result}")
                return {"error": "Parse Error", "raw": result}

        except Exception as e:
            print(f"[ERROR] Exception in analyze_image: {e}")
            return {"error": str(e)}

# シングルトン
_gemini_service = None

def get_gemini_service() -> GeminiService:
    global _gemini_service
    if _gemini_service is None:
        _gemini_service = GeminiService()
    return _gemini_service
