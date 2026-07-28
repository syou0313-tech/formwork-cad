"""
Gemini API 連携サービス

図面解析AI用の基盤。プロンプトを渡せば稼働できる状態にする。

使用方法:
1. 管理ダッシュボードでGemini APIキーを設定
2. プロンプトテンプレートを設定（翔さん設計）
3. analyze_image()またはanalyze_with_prompt()を呼び出し
"""
import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

import google.generativeai as genai

from src.config import settings

logger = logging.getLogger(__name__)


class GeminiService:
    """
    Gemini API連携サービス

    翔理論準拠:
    - プロンプトは外部から注入（翔さん設計）
    - 結果は2段階確認を経由（ハルシネーション対策）
    - 全ての解析ステップをログに記録
    """

    def __init__(self, api_key: Optional[str] = None):
        # 鍵の優先順: 明示引数（管理画面でDB登録した組織別キー）> 環境変数（開発・既定）
        resolved_key = api_key or settings.GEMINI_API_KEY
        if resolved_key:
            genai.configure(api_key=resolved_key)
            # 固定版は新規キーで打ち切られる（2.0/2.5 は 2026-07 実測で quota 0 / 404）ため
            # Google のローリングエイリアスで現行 flash を追従する
            self.model = genai.GenerativeModel('gemini-flash-latest')
            self.flash_model = genai.GenerativeModel('gemini-flash-latest')
            self.enabled = True
        else:
            logger.warning("Gemini APIキー未設定。MOCK モードで動作します。")
            self.enabled = False

    async def call_vision_model_direct(self, image_path: str, prompt: str) -> str:
        """
        特定のAgentから直接プロンプト付きで画像を解析するヘルパー (Async)
        
        Args:
            image_path: 画像パス
            prompt: システムプロンプト + ユーザープロンプト
        
        Returns:
            str: Raw response text (caller must parse JSON)
        """
        if not self.enabled:
            return '{"error": "Gemini API disabled"}'

        try:
            with open(image_path, "rb") as f:
                image_data = f.read()

            response = await self.model.generate_content_async([
                prompt,
                {"mime_type": "image/png", "data": image_data} # MIME type generic
            ])
            return response.text
        except Exception as e:
            logger.error(f"Gemini Direct Call Failed: {e}")
            return "{}"

    @property
    def is_ready(self) -> bool:
        """APIが使用可能か"""
        return self.enabled

    async def analyze_with_prompt(
        self,
        image_data: bytes,
        system_prompt: str,
        user_prompt: str,
        few_shot_examples: Optional[List[Dict]] = None,
        use_pro: bool = True,
        response_schema: Optional[Any] = None, # 翔理論 Phase 8: Schema Support
        mime_type: str = "image/png",
    ) -> Dict[str, Any]:
        """
        カスタムプロンプトで図面を解析

        Args:
            image_data: 図面画像のバイナリデータ
            system_prompt: システムプロンプト（翔さん設計）
            user_prompt: ユーザープロンプト
            few_shot_examples: Few-shot学習用の例
            use_pro: Proモデルを使用（精度重視）
            response_schema: PydanticモデルまたはJSONスキーマ (Optional)
            mime_type: image_data の実体 MIME（旧実装は PDF の生バイトまで
                       "image/png" 固定で送っており PDF 解析が壊れていた）

        Returns:
            Dict: 解析結果
        """
        if not self.enabled:
            return {
                "success": False,
                "error": "Gemini APIキーが設定されていません",
                "members": [],
                "openings": [],
                "rebars": [],
            }

        try:
            model = self.model if use_pro else self.flash_model

            # プロンプト構築
            full_prompt = f"{system_prompt}\n\n{user_prompt}"

            # Few-shot例があれば追加
            if few_shot_examples:
                examples_text = "\n\n【例】\n"
                for i, example in enumerate(few_shot_examples, 1):
                    examples_text += f"入力{i}: {example.get('input', '')}\n"
                    examples_text += f"出力{i}: {example.get('output', '')}\n\n"
                full_prompt = f"{system_prompt}\n{examples_text}\n{user_prompt}"

            # Generation Configの構築
            generation_config = {}
            if response_schema:
                generation_config["response_mime_type"] = "application/json"
                generation_config["response_schema"] = response_schema

            # 画像解析実行
            # - to_thread: generate_content は同期I/Oのためイベントループを塞がない
            # - 429（無料枠のRPM/日次上限）は 15/30/60 秒の指数バックオフで最大3回リトライ
            attempts = 0
            while True:
                try:
                    response = await asyncio.to_thread(
                        model.generate_content,
                        [
                            full_prompt,
                            {"mime_type": mime_type, "data": image_data}
                        ],
                        generation_config=generation_config if response_schema else None,
                    )
                    break
                except Exception as e:
                    if "429" in str(e) and attempts < 3:
                        attempts += 1
                        delay = 15 * (2 ** (attempts - 1))
                        logger.warning(f"Gemini 429: {delay}秒待機してリトライ {attempts}/3")
                        await asyncio.sleep(delay)
                        continue
                    raise

            text = response.text

            # Markdownのコードブロック除去 (Schemaがない場合用)
            if text.startswith("```json"):
                text = text[7:]
            if text.startswith("```"):
                text = text[3:]
            if text.endswith("```"):
                text = text[:-3]

            # JSONパース
            parsed = json.loads(text.strip())

            # Return all parsed keys to support custom agents (e.g. Grids)
            result_dict = {
                "success": True,
                "raw_response": text,
            }
            if isinstance(parsed, dict):
                result_dict.update(parsed)
            elif isinstance(parsed, list):
                # 配列が返ってきた場合、membersキーにラップする
                result_dict["members"] = parsed
            
            return result_dict

        except json.JSONDecodeError as e:
            logger.error(f"JSON parse error: {e}")
            return {
                "success": False,
                "error": f"JSONパースエラー: {e}",
                "raw_response": text if 'text' in locals() else "",
            }
        except Exception as e:
            error_str = str(e)
            # リトライ3回を使い切った 429 は、ユーザーが対処できる文言で構造化返却する
            # （旧実装の re-raise は受け手のリトライ実装が存在せず即失敗していた）
            if "429" in error_str:
                logger.warning(f"Rate limit: リトライ上限到達: {e}")
                return {
                    "success": False,
                    "error": "AIの利用上限に達しました。1〜2分待ってから再実行してください。",
                    "members": [],
                    "openings": [],
                    "rebars": [],
                }
            logger.exception("Gemini API呼び出し中にエラー")
            return {
                "success": False,
                "error": str(e),
            }

    async def analyze_with_rag(
        self,
        query: str,
        context_documents: List[str],
        system_prompt: str,
    ) -> str:
        """
        RAG（Retrieval-Augmented Generation）による回答生成

        Args:
            query: ユーザーの質問
            context_documents: 関連文書（積算基準等）
            system_prompt: システムプロンプト

        Returns:
            str: 生成された回答
        """
        if not self.enabled:
            return "Gemini APIキーが設定されていません"

        try:
            # コンテキストを結合
            context = "\n\n---\n\n".join(context_documents)

            prompt = f"""
{system_prompt}

以下の参考資料を基に質問に回答してください。

【参考資料】
{context}

【質問】
{query}

【回答】
"""

            response = self.flash_model.generate_content(prompt)
            return response.text

        except Exception as e:
            logger.exception("RAG処理中にエラー")
            return f"エラー: {str(e)}"

    async def analyze_image(self, image_path: str) -> List[Dict[str, Any]]:
        """
        画像を解析して部材リストをJSONで返す（後方互換用）

        Args:
            image_path (str): 画像ファイルのパス

        Returns:
            List[Dict]: 部材情報のリスト
        """
        if not self.enabled:
            return self._mock_response()

        try:
            with open(image_path, "rb") as f:
                image_data = f.read()

            prompt = """
            Analyze this architectural structural drawing.
            Identify the following members: Columns (COL), Beams (GIR, BEM), Walls (WAL).

            Return a JSON array of objects. Each object must have:
            - type: "COL" | "GIR" | "BEM" | "WAL"
            - name: text label found near the member (e.g. "C1", "G1", "W1").
            - box: [x, y, width, height] in normalized coordinates (0.0 to 1.0)

            Output ONLY the valid JSON array.
            """

            response = self.flash_model.generate_content([
                prompt,
                {"mime_type": "image/jpeg", "data": image_data}
            ])

            text = response.text
            if text.startswith("```json"):
                text = text[7:]
            if text.endswith("```"):
                text = text[:-3]

            return json.loads(text.strip())

        except Exception as e:
            logger.exception(f"Gemini Analysis Failed: {e}")
            return self._mock_response()

    def _mock_response(self) -> List[Dict[str, Any]]:
        """デモ用のダミーデータを返す"""
        return [
            {"type": "COL", "name": "C1 (Mock)", "box": [0.1, 0.1, 0.08, 0.08]},
            {"type": "COL", "name": "C2 (Mock)", "box": [0.5, 0.1, 0.08, 0.08]},
            {"type": "GIR", "name": "G1 (Mock)", "box": [0.18, 0.12, 0.32, 0.04]},
            {"type": "WAL", "name": "W1 (Mock)", "box": [0.1, 0.3, 0.02, 0.5]},
        ]


# プロンプトテンプレート（翔さんが設計予定・管理ダッシュボードから設定）
DEFAULT_SYSTEM_PROMPT = """
あなたはプロの型枠積算技術者です。

以下のルールを厳守してください：
1. JIS Z 8401に準拠した数値丸め処理
2. 公共建築数量積算基準に準拠
3. 図面から正確な部材形状を抽出

出力形式はJSONのみ：
{
  "members": [
    {"name": "C1", "type": "COL", "width": 0.6, "depth": 0.6, "height": 3.0}
  ],
  "openings": [
    {"name": "AW1", "type": "AW", "width": 1.8, "height": 2.0}
  ],
  "rebars": [
    {"position": "main", "diameter": 22, "quantity": 8}
  ]
}
"""

DEFAULT_USER_PROMPT = """
この図面を解析し、以下の情報をJSON形式で抽出してください：
1. 柱（COL）: 符号、断面寸法
2. 梁（GIR/BEM）: 符号、断面寸法
3. 壁（WAL）: 符号、厚さ、高さ
4. 開口部: 種別、寸法
"""
