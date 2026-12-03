"""読取ハーネスの提供元の口。応答の原文と厳密な形検査を両方保持する。"""

import asyncio
import base64
import io
import json
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from PIL import Image

from src.config import settings
from src.services.ai_spend import CostLimitReached, request_upper_bound
from src.services.anthropic_service import (
    AnthropicService, _merge_usage, _waiting_note, logger, normalize_schema,
    schema_within_api_limits,
)

from .question_payload import fits, normalize_list_answer


class HarnessAnthropicService(AnthropicService):
    """送信のスキーマを維持し、受信時だけ旧形式を含めて扱う。"""

    async def analyze_with_prompt(
        self, image_data: bytes | None, system_prompt: str, user_prompt: str,
        few_shot_examples: list[dict] | None = None, use_pro: bool = True,
        response_schema: Any = None, mime_type: str = "image/png",
        question_type: str | None = None,
    ) -> dict[str, Any]:
        if not self.enabled:
            return self._failure("E_AI_AUTH", "Anthropic APIキーが設定されていません")
        if self._expires_at:
            try:
                expiry = datetime.fromisoformat(self._expires_at)
                if expiry.tzinfo is None:
                    raise ValueError("Timezone required")
                if datetime.now(timezone.utc) >= expiry:
                    return self._failure("E_AI_AUTH", "Anthropic APIキーの有効期限が切れています。キーを更新してください")
            except ValueError:
                return self._failure("E_AI_AUTH", "APIキー有効期限の設定が正しくありません")
        # image_data=None は文字だけの問い（読取のハーネス v2 の審査役 Q12 は図面の画像を見せない）
        if image_data is not None and mime_type not in {"image/png", "image/jpeg", "image/webp", "image/gif", "application/pdf"}:
            return self._failure("E_AI_PARSE", "この画像形式はAI解析に対応していません")
        model = self.model_pro_name if use_pro else self.model_flash_name
        image_size: tuple[int, int] | None = None
        if image_data is not None and mime_type.startswith("image/"):
            try:
                # Claudeは8000pxを超える画像を拒否する。正規化bboxは同比率縮小で不変。
                with Image.open(io.BytesIO(image_data)) as image:
                    if max(image.size) > 8000:
                        image.thumbnail((8000, 8000), Image.Resampling.LANCZOS)
                        output = io.BytesIO()
                        image.save(output, format="PNG")
                        image_data, mime_type = output.getvalue(), "image/png"
                    image_size = image.size
            except (OSError, ValueError, Image.DecompressionBombError):
                return self._failure("E_PREPROCESS", "画像を読み込めません。図面ファイルを確認してください")
            if len(image_data) * 4 / 3 > 10 * 1024 * 1024:
                return self._failure("E_PREPROCESS", "画像の容量がAIの上限を超えています。ページまたは画像を分割してください")
        prompt = user_prompt
        if few_shot_examples:
            prompt += "\n参考例:\n" + json.dumps(few_shot_examples, ensure_ascii=False)
        prompt += "\n出力はJSONのみ。図面にない部材や寸法を創作しないでください。"
        payload: dict[str, Any] = {
            "model": model, "max_tokens": settings.ANTHROPIC_MAX_OUTPUT_TOKENS,
            "stream": True, "system": system_prompt,
            "output_config": {"effort": "high" if use_pro else "medium"},
            "messages": [{"role": "user", "content": ([] if image_data is None else [
                {"type": "document" if mime_type == "application/pdf" else "image",
                 "source": {"type": "base64", "media_type": mime_type,
                            "data": base64.b64encode(image_data).decode("ascii")}},
            ]) + [{"type": "text", "text": prompt}]}],
        }
        normalized_schema = None
        if response_schema:
            try:
                normalized_schema = normalize_schema(response_schema)
                if schema_within_api_limits(normalized_schema):
                    payload["output_config"]["format"] = {
                        "type": "json_schema", "schema": normalized_schema}
                else:
                    payload["messages"][0]["content"][-1]["text"] += (
                        "\nこのJSON Schemaに従ってください。読めない任意項目は省略または許容されるnullにし、値を推測で埋めない:\n"
                        + json.dumps(normalized_schema, ensure_ascii=False))
            except ValueError:
                return self._failure("E_AI_PARSE")
        headers = {"x-api-key": self._api_key, "anthropic-version": "2023-06-01"}
        bound = None
        if self.spend is not None:
            # 画像のほか（指示・文字・スキーマ）は、送る JSON のバイト数をそのまま上限にする
            content = payload["messages"][0]["content"]
            if image_data is not None:
                content = [{"source": {**content[0]["source"], "data": ""}}, *content[1:]]
            else:
                image_size = (0, 0)  # 画像を送らない
            text_bytes = len(json.dumps({**payload, "messages": [{**payload["messages"][0], "content": content}]},
                                        ensure_ascii=False).encode("utf-8"))
            bound = request_upper_bound(model, text_bytes=text_bytes, image_size=image_size,
                                        max_output_tokens=settings.ANTHROPIC_MAX_OUTPUT_TOKENS)
        spent = None
        chunks: list[str] = []

        def failure(code, message=None):
            return {**self._failure(code, message), "raw_response": "".join(chunks)}

        async def finish(result):
            if spent is not None:
                if hasattr(spent, "receive_raw"):
                    spent.receive_raw("".join(chunks), result)
                if usage_final:
                    await spent.settle(usage)
                else:
                    await spent.unknown()
            return result

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=20)) as client:
                for attempt in range(4):
                    chunks: list[str] = []
                    stop_reason = None
                    message_complete = False
                    usage: dict[str, int] = {}
                    usage_final = False  # 出力の累計が届いた（届かないまま切れた要求の実額は分からない）
                    started = time.monotonic()
                    noted_at = started
                    spent = None
                    if self.spend is not None:
                        # 送る前に、この要求の最大の費用を取り置く（上限に達するなら送らない）
                        spent = await self.spend.reserve(model, bound)
                    async with client.stream("POST", "https://api.anthropic.com/v1/messages",
                                             headers=headers, json=payload) as response:
                        if response.status_code != 200 and spent is not None:
                            await spent.release()  # 断られた要求は課金されない
                        if response.status_code in {429, 529}:
                            if attempt == 3:
                                return failure("E_AI_RATE_LIMIT")
                            await self._notify(f"AIが混み合っています。{15 * 2 ** attempt}秒後に再試行します")
                            await asyncio.sleep(15 * 2 ** attempt)
                            continue
                        if response.status_code != 200:
                            # APIのエラー本文・request headersには秘密値や図面が含まれ得る。
                            if response.status_code in {401, 403}:
                                return failure("E_AI_AUTH")
                            again = "。時間をおいて、もう一度読み取ってください" if response.status_code >= 500 else ""
                            return failure(
                                "E_AI_PARSE", f"AIへの接続に失敗しました（HTTP {response.status_code}）{again}")
                        async for line in response.aiter_lines():
                            # 応答は数分〜十数分続く。受け取っている間は経過を進捗へ書き、
                            # 画面が「5分間更新なし＝詰まった可能性」と誤って知らせないようにする。
                            interval = settings.AI_PROGRESS_NOTE_INTERVAL_SECONDS
                            if interval > 0 and time.monotonic() - noted_at >= interval:
                                noted_at = time.monotonic()
                                await self._notify(_waiting_note(noted_at - started))
                            if not line.startswith("data: "):
                                continue
                            event = json.loads(line[6:])
                            if not isinstance(event, dict):
                                return await finish(failure("E_AI_PARSE"))
                            kind = event.get("type")
                            if kind == "message_start":
                                message = event.get("message")
                                _merge_usage(usage, message.get("usage") if isinstance(message, dict) else None)
                            if kind == "error":
                                return await finish(failure("E_AI_PARSE", "AI応答の途中でエラーが発生しました。再試行してください"))
                            if kind in {"content_block_delta", "message_delta"}:
                                delta = event.get("delta")
                                if not isinstance(delta, dict):
                                    return await finish(failure("E_AI_PARSE"))
                                if kind == "content_block_delta" and delta.get("type") == "text_delta":
                                    if not isinstance(delta.get("text"), str):
                                        return await finish(failure("E_AI_PARSE"))
                                    chunks.append(delta["text"])
                                elif kind == "message_delta":
                                    stop_reason = delta.get("stop_reason")
                                    _merge_usage(usage, event.get("usage"))
                                    usage_final = isinstance(event.get("usage"), dict) and (
                                        "output_tokens" in event["usage"])
                            elif kind == "message_stop":
                                message_complete = True
                            if kind in {"message_start", "content_block_delta", "message_delta"}:
                                if spent is not None and hasattr(spent, "receive_progress"):
                                    await spent.receive_progress(chunks, usage, usage_final)
                    # 1 要求ごとの使用量と所要時間を残す（費用の記録と上限は ai_spend）
                    # （図面の中身・指示文・キーは書かない）。途中で切れた要求も課金されるので、判定の前に書く。
                    logger.info(
                        "AI usage: model=%s stop_reason=%s complete=%s elapsed=%.1fs image_bytes=%d usage=%s",
                        model, stop_reason, message_complete, time.monotonic() - started, len(image_data or b""),
                        json.dumps(usage, sort_keys=True))
                    if stop_reason == "max_tokens":
                        return await finish(failure("E_AI_TRUNCATED"))
                    if not message_complete or stop_reason != "end_turn":
                        return await finish(failure("E_AI_BLOCKED"))
                    raw = "".join(chunks)
                    text = raw.strip()
                    if text.startswith("```") and "\n" in text:
                        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
                    parsed = normalize_list_answer(question_type, json.loads(text))
                    if not isinstance(parsed, (dict, list)):
                        return await finish(failure("E_AI_PARSE"))
                    if normalized_schema and not fits(parsed, normalized_schema):
                        return await finish(failure("E_AI_PARSE", "AI応答が図面データの形式に一致しません。再試行してください"))
                    result = dict(parsed) if isinstance(parsed, dict) else {"members": parsed}
                    result.update(success=True, raw_response=raw, model_used=model, model_fallback=False)
                    await finish(result)
                    await self._notify(None)
                    return result
        except CostLimitReached as exc:
            return failure(exc.info["code"], str(exc))
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if spent is not None:
                await spent.release()  # つながらなかった要求は送っていない
            return failure("E_AI_PARSE", "AIへの接続または応答の読み取りに失敗しました。再試行してください")
        except (httpx.HTTPError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            return await finish(failure("E_AI_PARSE", "AIへの接続または応答の読み取りに失敗しました。再試行してください"))
        finally:
            if spent is not None:
                # 使用量が分からないまま終わった要求（途中で切れた・中止）は、最大の額のまま数える
                if hasattr(spent, "receive_raw"):
                    spent.receive_raw("".join(chunks))
                await spent.unknown()
        return failure("E_AI_PARSE")
