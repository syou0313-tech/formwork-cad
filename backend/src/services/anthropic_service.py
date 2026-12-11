"""Claude図面解析。既存の取込ゲートへ同じ結果契約で渡す。"""
import asyncio
import base64
import json
import io
import logging
import math
import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from PIL import Image

from src.config import settings
from src.core.error_codes import user_message
from src.core.reading_trace import reading_event, request_trace_id
from src.services.ai_spend import CostLimitReached, request_upper_bound

logger = logging.getLogger(__name__)

# 使用量として記録する項目（提供元の usage のうち、数え方の決まっているものだけ）
_USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


async def _is_credit_balance_failure(response: httpx.Response) -> bool:
    """Inspect only a bounded provider error body; never retain or expose it."""
    body = bytearray()
    async for chunk in response.aiter_bytes(chunk_size=4096):
        if len(body) + len(chunk) > 16_384:
            return False
        body.extend(chunk)
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeError):
        return False
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict) or error.get("type") != "invalid_request_error":
        return False
    message = error.get("message")
    return isinstance(message, str) and bool(re.search(
        r"\b(?:credit balance\b.{0,40}\b(?:too low|insufficient|exhausted|depleted)"
        r"|(?:insufficient|not enough)\s+(?:api\s+)?credits)\b", message, re.IGNORECASE,
    ))


def _waiting_note(elapsed_seconds: float) -> str:
    """AI の応答を受け取っている間の実況（処理は進んでいることと、経過した時間だけを伝える）"""
    minutes, seconds = divmod(int(elapsed_seconds), 60)
    elapsed = f"{minutes}分{seconds:02d}秒" if minutes else f"{seconds}秒"
    return f"AIが図面を読んでいます（{elapsed}経過）。1頁 6〜10分が目安です。このままお待ちください"


def _merge_usage(usage: dict[str, int], reported: Any) -> None:
    """提供元が途中で知らせる使用量を上書きで集める（出力は累計で届く）。数でない値は捨てる。"""
    if not isinstance(reported, dict):
        return
    for key in _USAGE_KEYS:
        value = reported.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            usage[key] = value


def normalize_schema(schema: Any) -> dict[str, Any]:
    """Gemini形式（大文字type/nullable）をJSON Schemaへ変換する。"""
    if hasattr(schema, "model_json_schema"):
        schema = schema.model_json_schema()
    if not isinstance(schema, dict):
        raise ValueError("Unsupported response schema")

    def convert(node: Any) -> Any:
        if isinstance(node, list):
            return [convert(item) for item in node]
        if not isinstance(node, dict):
            return node
        result = {key: convert(value) for key, value in node.items() if key != "nullable"}
        kind = result.get("type")
        if isinstance(kind, str):
            kind = kind.lower()
            result["type"] = [kind, "null"] if node.get("nullable") else kind
        if kind == "object":
            result["additionalProperties"] = False
        return result

    return convert(schema)


def schema_within_api_limits(schema: dict[str, Any]) -> bool:
    """複雑な部材スキーマはプロンプト指定＋ローカル検証へ回す。"""
    optional = unions = 0
    unsupported = False
    def walk(node: Any) -> None:
        nonlocal optional, unions, unsupported
        if isinstance(node, dict):
            if isinstance(node.get("type"), list) or "anyOf" in node:
                unions += 1
            if "properties" in node:
                optional += len(set(node["properties"]) - set(node.get("required", [])))
            if any(key in node for key in ("minimum", "maximum", "minLength", "maxLength", "maxItems", "multipleOf")):
                unsupported = True
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(schema)
    return optional <= 24 and unions <= 16 and not unsupported


def validate_response(value: Any, schema: dict[str, Any]) -> bool:
    """既存の図面スキーマの型・必須項目を送信方式によらず検証する。"""
    kinds = schema.get("type", [])
    kinds = [kinds] if isinstance(kinds, str) else kinds
    matches = {
        "null": value is None, "object": isinstance(value, dict),
        "array": isinstance(value, list), "string": isinstance(value, str),
        "boolean": isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "integer": isinstance(value, int) and not isinstance(value, bool),
    }
    if kinds and not any(matches.get(kind, False) for kind in kinds):
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not math.isfinite(value):
            return False
        if "minimum" in schema and value < schema["minimum"]:
            return False
        if "maximum" in schema and value > schema["maximum"]:
            return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    if value is None:
        return "null" in kinds
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        if any(key not in value for key in schema.get("required", [])):
            return False
        if schema.get("additionalProperties") is False and set(value) - set(properties):
            return False
        return all(validate_response(v, properties[k]) for k, v in value.items() if k in properties)
    if isinstance(value, list):
        return all(validate_response(item, schema.get("items", {})) for item in value)
    return True


class AnthropicService:
    def __init__(self, api_key: str | None = None, model_pro: str | None = None,
                 model_flash: str | None = None, on_status=None):
        self._api_key = api_key or settings.ANTHROPIC_API_KEY
        self._key_source = "organization" if api_key else "runtime" if self._api_key else "missing"
        self.model_pro_name = model_pro or settings.ANTHROPIC_MODEL_PRO
        self.model_flash_name = model_flash or settings.ANTHROPIC_MODEL_FLASH
        self.enabled = bool(self._api_key)
        self._on_status = on_status
        # 費用の上限の番（services/ai_spend.py）。製品の読取は bind_spend で必ず付ける
        self.spend = None
        # 期限は環境キーにのみ適用。組織で更新した別キーには持ち越さない。
        self._expires_at = settings.ANTHROPIC_API_KEY_EXPIRES_AT if not api_key else ""

    @property
    def is_ready(self) -> bool:
        return self.enabled

    async def _notify(self, message: str | None) -> None:
        if self._on_status:
            try:
                await self._on_status(message)
            except Exception:
                pass

    def _failure(self, code: str, message: str | None = None) -> dict[str, Any]:
        return {"success": False, "error_code": code,
                "error": message or user_message(code),
                "members": [], "openings": [], "rebars": []}

    async def analyze_with_prompt(
        self, image_data: bytes | None, system_prompt: str, user_prompt: str,
        few_shot_examples: list[dict] | None = None, use_pro: bool = True,
        response_schema: Any = None, mime_type: str = "image/png",
    ) -> dict[str, Any]:
        request_id = request_trace_id()
        attempt_number = None

        def trace(event, **fields):
            reading_event(event, provider="anthropic", request_id=request_id,
                          attempt=attempt_number, **fields)

        def failure(code, message=None, *, reason=None):
            trace("ai_failed", error_code=code, reason=reason)
            return self._failure(code, message)

        trace("ai_preflight", credential_source=self._key_source)
        if not self.enabled:
            return failure("E_AI_AUTH", "Anthropic APIキーが設定されていません", reason="key_missing")
        if self._expires_at:
            try:
                expiry = datetime.fromisoformat(self._expires_at)
                if expiry.tzinfo is None:
                    raise ValueError("Timezone required")
                if datetime.now(timezone.utc) >= expiry:
                    return failure("E_AI_AUTH", "Anthropic APIキーの有効期限が切れています。キーを更新してください", reason="key_expired")
            except ValueError:
                return failure("E_AI_AUTH", "APIキー有効期限の設定が正しくありません", reason="invalid_expiry")
        # image_data=None は文字だけの問い（読取のハーネス v2 の審査役 Q12 は図面の画像を見せない）
        if image_data is not None and mime_type not in {"image/png", "image/jpeg", "image/webp", "image/gif", "application/pdf"}:
            return failure("E_AI_PARSE", "この画像形式はAI解析に対応していません")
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
                return failure("E_PREPROCESS", "画像を読み込めません。図面ファイルを確認してください")
            if len(image_data) * 4 / 3 > 10 * 1024 * 1024:
                return failure("E_PREPROCESS", "画像の容量がAIの上限を超えています。ページまたは画像を分割してください")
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
                return failure("E_AI_PARSE")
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
                    attempt_number = attempt + 1
                    trace("ai_dispatch")
                    async with client.stream("POST", "https://api.anthropic.com/v1/messages",
                                             headers=headers, json=payload) as response:
                        trace("ai_http_response", http_status=response.status_code)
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
                            if response.status_code == 400 and await _is_credit_balance_failure(response):
                                return failure("E_AI_CREDIT_BALANCE", reason="provider_credit_balance")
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
                                return failure("E_AI_PARSE")
                            kind = event.get("type")
                            if kind == "message_start":
                                message = event.get("message")
                                _merge_usage(usage, message.get("usage") if isinstance(message, dict) else None)
                            if kind == "error":
                                return failure("E_AI_PARSE", "AI応答の途中でエラーが発生しました。再試行してください")
                            if kind in {"content_block_delta", "message_delta"}:
                                delta = event.get("delta")
                                if not isinstance(delta, dict):
                                    return failure("E_AI_PARSE")
                                if kind == "content_block_delta" and delta.get("type") == "text_delta":
                                    if not isinstance(delta.get("text"), str):
                                        return failure("E_AI_PARSE")
                                    chunks.append(delta["text"])
                                elif kind == "message_delta":
                                    stop_reason = delta.get("stop_reason")
                                    _merge_usage(usage, event.get("usage"))
                                    usage_final = isinstance(event.get("usage"), dict) and (
                                        "output_tokens" in event["usage"])
                            elif kind == "message_stop":
                                message_complete = True
                    # 1 要求ごとの使用量と所要時間を残す（費用の記録と上限は ai_spend）
                    # （図面の中身・指示文・キーは書かない）。途中で切れた要求も課金されるので、判定の前に書く。
                    logger.info(
                        "AI usage: model=%s stop_reason=%s complete=%s elapsed=%.1fs image_bytes=%d usage=%s",
                        model, stop_reason, message_complete, time.monotonic() - started, len(image_data or b""),
                        json.dumps(usage, sort_keys=True))
                    if spent is not None and usage_final:
                        await spent.settle(usage)
                    if stop_reason == "max_tokens":
                        return failure("E_AI_TRUNCATED")
                    if not message_complete or stop_reason != "end_turn":
                        return failure("E_AI_BLOCKED")
                    text = "".join(chunks).strip()
                    if text.startswith("```"):
                        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
                    parsed = json.loads(text)
                    if not isinstance(parsed, (dict, list)):
                        return failure("E_AI_PARSE")
                    if normalized_schema and not validate_response(parsed, normalized_schema):
                        return failure("E_AI_PARSE", "AI応答が図面データの形式に一致しません。再試行してください")
                    # モデル出力に成功状態・使用モデルを上書きさせない。
                    result = dict(parsed) if isinstance(parsed, dict) else {"members": parsed}
                    result.update(success=True, raw_response=text, model_used=model, model_fallback=False)
                    trace("ai_accepted")
                    await self._notify(None)
                    return result
        except CostLimitReached as exc:
            return failure(exc.info["code"], str(exc), reason="budget_guard")
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if spent is not None:
                await spent.release()  # つながらなかった要求は送っていない
            return failure("E_AI_PARSE", "AIへの接続または応答の読み取りに失敗しました。再試行してください", reason="connection_failed")
        except (httpx.HTTPError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            return failure("E_AI_PARSE", "AIへの接続または応答の読み取りに失敗しました。再試行してください",
                           reason="transport_error" if isinstance(exc, httpx.HTTPError) else "invalid_response")
        finally:
            if spent is not None:
                # 使用量が分からないまま終わった要求（途中で切れた・中止）は、最大の額のまま数える
                await spent.unknown()
        return failure("E_AI_PARSE")
