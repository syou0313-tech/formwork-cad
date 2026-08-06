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

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_pro: Optional[str] = None,
        model_flash: Optional[str] = None,
        on_status=None,
    ):
        # on_status: Optional[Callable[[str | None], Awaitable[None]]]
        # 429リトライ待機・モデル切替を「起きた瞬間に」人へ伝える口（2026-08-06 S5）。
        # 実測の背景: 無料枠上限時に1頁最大210秒の無言待機が発生し、進捗カードが
        # 止まって見えた（TaskProgressReporter.note が受け皿・None で表示を消す）。
        # 通知の失敗で解析を殺さない（_notify が握り潰す）
        self._on_status = on_status
        # 鍵の優先順: 明示引数（管理画面でDB登録した組織別キー）> 環境変数（開発・既定）
        # モデル名の優先順: 明示引数（DB・組織別）> 環境変数（config）> ハードコード既定
        # 旧実装は両スロットに flash が入っており use_pro=True が構造的に無効だった
        # （2026-07-30 実測）。pro が 404/quota の環境では analyze_with_prompt が
        # flash へ自動フォールバックするため、pro 既定化で取込が止まることはない
        resolved_key = api_key or settings.GEMINI_API_KEY
        self.model_pro_name = model_pro or settings.GEMINI_MODEL_PRO
        self.model_flash_name = model_flash or settings.GEMINI_MODEL_FLASH
        if resolved_key:
            genai.configure(api_key=resolved_key)
            self.model = genai.GenerativeModel(self.model_pro_name)
            self.flash_model = genai.GenerativeModel(self.model_flash_name)
            self.enabled = True
        else:
            logger.warning("Gemini APIキー未設定。MOCK モードで動作します。")
            self.enabled = False

    async def _notify(self, message: Optional[str]) -> None:
        """待機・切替の状況を進捗へ流す。書けなくても解析は続ける"""
        if self._on_status is None:
            return
        try:
            await self._on_status(message)
        except Exception:
            logger.warning("AI状況通知に失敗（解析は継続）", exc_info=True)

    @staticmethod
    def _is_model_unavailable(error_text: str) -> bool:
        """モデル自体が使えない系のエラーか（→ flash へのフォールバック対象）"""
        t = error_text.lower()
        return any(s in t for s in ("404", "not found", "does not exist", "is not supported", "permission"))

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
            # max_output_tokens は常時指定: 未指定だと大きい図面で JSON が途中で切れ
            # 「JSONパースエラー」として表面化していた（2026-07-30 実測の解析失敗）
            generation_config = {"max_output_tokens": settings.GEMINI_MAX_OUTPUT_TOKENS}
            if response_schema:
                generation_config["response_mime_type"] = "application/json"
                generation_config["response_schema"] = response_schema

            # 画像解析実行
            # - to_thread: generate_content は同期I/Oのためイベントループを塞がない
            # - 429（無料枠のRPM/日次上限）は 15/30/60 秒の指数バックオフで最大3回リトライ
            # - pro が利用不可（404等）または 429 リトライ枯渇の場合は flash へ1回だけ
            #   フォールバックして完走させる（model_fallback として結果に記録）
            attempts = 0
            model_fallback = False
            while True:
                try:
                    response = await asyncio.to_thread(
                        model.generate_content,
                        [
                            full_prompt,
                            {"mime_type": mime_type, "data": image_data}
                        ],
                        generation_config=generation_config,
                    )
                    # 待機・切替の表示を消す（待ちが明けたことを伝える）
                    await self._notify(None)
                    break
                except Exception as e:
                    error_text = str(e)
                    can_fallback = use_pro and not model_fallback and model is self.model
                    if can_fallback and self._is_model_unavailable(error_text):
                        logger.warning(
                            f"高精度モデル {self.model_pro_name} が利用不可のため "
                            f"{self.model_flash_name} へフォールバック: {e}")
                        await self._notify(
                            "高精度AIが利用できないため標準AIへ切り替えて続行しています")
                        model = self.flash_model
                        model_fallback = True
                        attempts = 0
                        continue
                    if "429" in error_text and attempts < 3:
                        attempts += 1
                        delay = 15 * (2 ** (attempts - 1))
                        logger.warning(f"Gemini 429: {delay}秒待機してリトライ {attempts}/3")
                        await self._notify(
                            f"AIの利用上限に達したため{delay}秒待機して再試行します"
                            f"（{attempts}/3回目）")
                        await asyncio.sleep(delay)
                        continue
                    if "429" in error_text and can_fallback:
                        # pro の quota 枯渇（新規キーは quota 0 の実測あり）→ flash で完走を試みる
                        logger.warning(
                            f"高精度モデル {self.model_pro_name} の利用上限のため "
                            f"{self.model_flash_name} へフォールバック: {e}")
                        await self._notify(
                            "高精度AIの利用上限に達したため標準AIへ切り替えて続行しています")
                        model = self.flash_model
                        model_fallback = True
                        attempts = 0
                        continue
                    raise

            # 応答の実体検査（response.text 参照前）: 空応答・トークン上限切れを
            # 「JSONパースエラー」でなく原因種別つきの日本語で返す
            from src.core.error_codes import user_message
            candidates = getattr(response, "candidates", None) or []
            if not candidates:
                return {
                    "success": False,
                    "error": user_message("E_AI_BLOCKED"),
                    "error_code": "E_AI_BLOCKED",
                    "members": [], "openings": [], "rebars": [],
                }
            finish_reason = getattr(candidates[0], "finish_reason", None)
            finish_name = getattr(finish_reason, "name", str(finish_reason) if finish_reason is not None else "")
            if finish_name == "MAX_TOKENS":
                return {
                    "success": False,
                    "error": user_message("E_AI_TRUNCATED"),
                    "error_code": "E_AI_TRUNCATED",
                    "members": [], "openings": [], "rebars": [],
                }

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
                # どのモデルで解析したか（フォールバック発生時は警告として人間に届ける）
                "model_used": self.model_flash_name if (not use_pro or model_fallback) else self.model_pro_name,
                "model_fallback": model_fallback,
            }
            if isinstance(parsed, dict):
                result_dict.update(parsed)
            elif isinstance(parsed, list):
                # 配列が返ってきた場合、membersキーにラップする
                result_dict["members"] = parsed
            
            return result_dict

        except json.JSONDecodeError as e:
            logger.error(f"JSON parse error: {e}")
            from src.core.error_codes import user_message
            return {
                "success": False,
                # 表示は日本語・詳細は error_detail（従来の message は顧客に生パース位置を見せていた）
                "error": user_message("E_AI_PARSE"),
                "error_code": "E_AI_PARSE",
                "error_detail": f"JSONパースエラー: {e}",
                "raw_response": text if 'text' in locals() else "",
            }
        except Exception as e:
            from src.core.error_codes import classify_exception, user_message
            error_str = str(e)
            # リトライ3回を使い切った 429 は、ユーザーが対処できる文言で構造化返却する
            # （旧実装の re-raise は受け手のリトライ実装が存在せず即失敗していた）
            if "429" in error_str:
                logger.warning(f"Rate limit: リトライ上限到達: {e}")
                return {
                    "success": False,
                    "error": user_message("E_AI_RATE_LIMIT"),
                    "error_code": "E_AI_RATE_LIMIT",
                    "error_detail": error_str,
                    "members": [],
                    "openings": [],
                    "rebars": [],
                }
            logger.exception("Gemini API呼び出し中にエラー")
            code = classify_exception(e)
            return {
                "success": False,
                "error": user_message(code) if code != "E_INTERNAL" else error_str,
                "error_code": code,
                "error_detail": error_str,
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
