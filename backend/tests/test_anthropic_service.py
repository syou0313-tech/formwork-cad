"""Claude応答の境界・安全停止・提供元隔離を検証（外部API不使用）。"""
import json
import io

import httpx
import pytest
from PIL import Image

from src.config import settings
from src.services.anthropic_service import AnthropicService, normalize_schema, validate_response
from src.services.settings_service import SettingsService

buf = io.BytesIO()
Image.new("RGB", (20, 20), "white").save(buf, format="PNG")
IMAGE = buf.getvalue()


def stream_response(text='{"members": []}', reason="end_turn", complete=True):
    events = [
        {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "not output"}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}},
        {"type": "message_delta", "delta": {"stop_reason": reason}},
    ]
    if complete:
        events.append({"type": "message_stop"})
    return httpx.Response(200, text="".join("data: " + json.dumps(e) + "\n\n" for e in events))


@pytest.fixture
def transport(monkeypatch):
    original = httpx.AsyncClient
    requests = []
    responses = []

    def handle(request):
        requests.append(request)
        return responses.pop(0)

    monkeypatch.setattr("src.services.anthropic_service.httpx.AsyncClient",
                        lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    return requests, responses


def test_output_limit_is_the_model_maximum():
    # 2026-11-12: 使っていたモデル（claude-fable-5-1）の出力の最大は 128,000（提供元の Models API で確かめた）。
    # 65,536 では、伏図 1 枚（70 部材前後）の読取が答えの長さによって上限に達して失敗した。
    # 2026-12-01（板 T-M1・翔さんの決定）: 読む AI を claude-fable-5-2 に替えた。5.2 の出力の最大も 128K（公式の文書）
    assert settings.ANTHROPIC_MODEL_PRO == "claude-fable-5-2"
    assert settings.ANTHROPIC_MAX_OUTPUT_TOKENS == 128000


@pytest.mark.asyncio
async def test_request_asks_for_the_configured_output_limit(transport):
    requests, responses = transport
    responses.append(stream_response())
    svc = AnthropicService(api_key="test-secret", model_pro="claude-fable-5-1", model_flash="claude-sonnet-5-5")
    await svc.analyze_with_prompt(IMAGE, "system", "user", use_pro=True)
    assert json.loads(requests[0].content)["max_tokens"] == settings.ANTHROPIC_MAX_OUTPUT_TOKENS == 128000


@pytest.mark.asyncio
@pytest.mark.parametrize("use_pro", [True, False])
async def test_model_routing_and_schema(transport, use_pro):
    requests, responses = transport
    responses.append(stream_response())
    svc = AnthropicService(api_key="test-secret", model_pro="claude-fable-5-1", model_flash="claude-sonnet-5-5")
    result = await svc.analyze_with_prompt(IMAGE, "system", "user", use_pro=use_pro,
        response_schema={"type": "OBJECT", "properties": {"members": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"width": {"type": "NUMBER", "nullable": True}}}}}})
    body = json.loads(requests[0].content)
    expected = "claude-fable-5-1" if use_pro else "claude-sonnet-5-5"
    assert result["success"] is True and result["model_used"] == expected
    assert body["model"] == expected and body["stream"] is True
    assert body["output_config"]["effort"] == ("high" if use_pro else "medium")
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    import base64
    assert body["messages"][0]["content"][0]["source"]["data"] == base64.b64encode(IMAGE).decode()


@pytest.mark.asyncio
@pytest.mark.parametrize("response,code", [
    (stream_response(reason="max_tokens"), "E_AI_TRUNCATED"),
    (stream_response(complete=False), "E_AI_BLOCKED"),
    (stream_response(reason="refusal"), "E_AI_BLOCKED"),
    (stream_response("invalid"), "E_AI_PARSE"),
    (stream_response("42"), "E_AI_PARSE"),
    (httpx.Response(401, text="test-secret"), "E_AI_AUTH"),
    (httpx.Response(404, text="test-secret"), "E_AI_PARSE"),
])
async def test_fail_closed_without_secret(transport, response, code):
    requests, responses = transport
    responses.append(response)
    result = await AnthropicService(api_key="test-secret").analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is False and result["error_code"] == code
    assert result["members"] == [] and "test-secret" not in json.dumps(result)
    assert len(requests) == 1  # 利用不可でも別モデルへ勝手に精度を下げない。


@pytest.mark.asyncio
async def test_retry_and_notify(transport, monkeypatch):
    requests, responses = transport
    responses.extend([httpx.Response(429), stream_response()])
    notes = []
    async def notify(message):
        notes.append(message)
    async def sleep(seconds):
        assert seconds == 15
    monkeypatch.setattr("src.services.anthropic_service.asyncio.sleep", sleep)
    result = await AnthropicService(api_key="test-secret", on_status=notify).analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is True and len(requests) == 2
    assert notes[-1] is None


def _stream(events):
    return httpx.Response(200, text="".join("data: " + json.dumps(e) + "\n\n" for e in events))


@pytest.mark.asyncio
async def test_usage_is_logged_even_when_truncated_and_without_content(transport, caplog):
    """途中で切れた要求も課金される。使用量と所要時間は切れた場合も残し、図面・指示文・キーは書かない。"""
    _, responses = transport
    responses.append(_stream([
        {"type": "message_start", "message": {"usage": {"input_tokens": 1200, "output_tokens": 1,
                                                         "cache_read_input_tokens": 0, "unknown": "x"}}},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": '{"members": ['}},
        {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}, "usage": {"output_tokens": 65536}},
        {"type": "message_stop"},
    ]))
    with caplog.at_level("INFO", logger="src.services.anthropic_service"):
        result = await AnthropicService(api_key="test-secret").analyze_with_prompt(
            IMAGE, "system-prompt-marker", "user-prompt-marker")
    assert result["success"] is False and result["error_code"] == "E_AI_TRUNCATED"
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("AI usage:")]
    assert len(lines) == 1
    assert "stop_reason=max_tokens" in lines[0] and f"image_bytes={len(IMAGE)}" in lines[0]
    assert json.loads(lines[0].split("usage=", 1)[1]) == {
        "cache_read_input_tokens": 0, "input_tokens": 1200, "output_tokens": 65536}
    for secret in ("test-secret", "system-prompt-marker", "user-prompt-marker", '{"members"'):
        assert secret not in lines[0]


@pytest.mark.asyncio
async def test_usage_log_ignores_malformed_usage(transport, caplog):
    _, responses = transport
    responses.append(_stream([
        {"type": "message_start", "message": "not-a-dict"},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": '{"members": []}'}},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"},
         "usage": {"output_tokens": True, "input_tokens": -5}},
        {"type": "message_stop"},
    ]))
    with caplog.at_level("INFO", logger="src.services.anthropic_service"):
        result = await AnthropicService(api_key="test-secret").analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is True
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("AI usage:"))
    assert line.endswith("usage={}")


@pytest.mark.asyncio
@pytest.mark.parametrize("interval, expect_notes", [(30, True), (0, False)])
async def test_progress_note_while_the_response_is_streaming(transport, monkeypatch, interval, expect_notes):
    """応答を受け取っている間は経過を進捗へ書く（画面が 5 分変化なしで「詰まった可能性」と出すのを防ぐ）。"""
    _, responses = transport
    responses.append(stream_response())
    clock = {"now": 0.0}

    def monotonic():
        clock["now"] += 20.0  # 呼ばれるたびに 20 秒進む時計
        return clock["now"]

    monkeypatch.setattr("src.services.anthropic_service.time.monotonic", monotonic)
    monkeypatch.setattr(settings, "AI_PROGRESS_NOTE_INTERVAL_SECONDS", interval)
    notes = []

    async def notify(message):
        notes.append(message)

    result = await AnthropicService(api_key="test-secret", on_status=notify).analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is True
    waiting = [n for n in notes if n is not None]
    if expect_notes:
        assert waiting and all(n.startswith("AIが図面を読んでいます（") and "経過）" in n for n in waiting)
        assert "分" in waiting[-1] or "秒" in waiting[-1]
    else:
        assert waiting == []
    assert notes[-1] is None  # 終わったら実況を消す


def test_waiting_note_formats_elapsed_time():
    from src.services.anthropic_service import _waiting_note

    assert "（45秒経過）" in _waiting_note(45.9)
    assert "（1分05秒経過）" in _waiting_note(65)
    assert "（12分00秒経過）" in _waiting_note(720)


@pytest.mark.asyncio
async def test_expired_environment_key(transport, monkeypatch):
    requests, _ = transport
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "test-secret")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY_EXPIRES_AT", "2020-01-01T00:00:00+09:00")
    result = await AnthropicService().analyze_with_prompt(IMAGE, "s", "u")
    assert result["error_code"] == "E_AI_AUTH" and requests == []


def test_provider_isolation(monkeypatch):
    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")
    assert SettingsService.ai_setting_keys() == ("anthropic_api_key", "anthropic_model_pro", "anthropic_model_flash")
    from src.services.ai_vision_service import AIVisionService
    assert isinstance(AIVisionService().gemini, AnthropicService)


def test_nullable_nested_schema():
    converted = normalize_schema({"type": "ARRAY", "items": {"type": "NUMBER", "nullable": True}})
    assert converted == {"type": "array", "items": {"type": ["number", "null"]}}


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, 11])
def test_invalid_numbers_rejected(value):
    assert not validate_response(value, {"type": "number", "minimum": 0, "maximum": 10})


@pytest.mark.asyncio
async def test_complex_schema_uses_prompt_and_validates_locally(transport):
    requests, responses = transport
    responses.extend([stream_response('{"value": 4}'), stream_response('{"value": "wrong"}')])
    properties = {f"optional_{i}": {"type": "NUMBER", "nullable": True} for i in range(25)}
    properties["value"] = {"type": "NUMBER"}
    schema = {"type": "OBJECT", "properties": properties, "required": ["value"]}
    svc = AnthropicService(api_key="test-secret")
    valid = await svc.analyze_with_prompt(IMAGE, "s", "u", response_schema=schema)
    invalid = await svc.analyze_with_prompt(IMAGE, "s", "u", response_schema=schema)
    assert valid["success"] is True and invalid["success"] is False
    assert "format" not in json.loads(requests[0].content)["output_config"]
    assert "JSON Schema" in json.loads(requests[0].content)["messages"][0]["content"][-1]["text"]


@pytest.mark.asyncio
async def test_large_image_resized_with_same_aspect(transport):
    import base64
    requests, responses = transport
    responses.append(stream_response())
    buf = io.BytesIO()
    Image.new("RGB", (8192, 4096), "white").save(buf, format="PNG")
    result = await AnthropicService(api_key="test-secret").analyze_with_prompt(buf.getvalue(), "s", "u")
    source = json.loads(requests[0].content)["messages"][0]["content"][0]["source"]
    with Image.open(io.BytesIO(base64.b64decode(source["data"]))) as image:
        assert image.size == (8000, 4000)
    assert result["success"] is True


@pytest.mark.asyncio
async def test_model_metadata_cannot_be_overridden(transport):
    _, responses = transport
    responses.append(stream_response('{"model_used": "fake", "success": false}'))
    result = await AnthropicService(api_key="test-secret", model_pro="claude-fable-5-1").analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is True and result["model_used"] == "claude-fable-5-1"


@pytest.mark.asyncio
@pytest.mark.parametrize("event", [
    [], None, {"type": "content_block_delta", "delta": []},
    {"type": "message_delta", "delta": None},
    {"type": "content_block_delta", "delta": {"type": "text_delta", "text": 123}},
])
async def test_malformed_stream_event_fails_closed(transport, event):
    _, responses = transport
    responses.append(httpx.Response(200, text="data: " + json.dumps(event) + "\n\n"))
    result = await AnthropicService(api_key="test-secret").analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is False and result["error_code"] == "E_AI_PARSE"
    assert result["members"] == [] and "test-secret" not in json.dumps(result)


@pytest.mark.asyncio
async def test_connection_interruption_does_not_accept_partial_result(transport):
    _, responses = transport
    responses.append(httpx.Response(200, text='data: {"type": "content_block_delta", '
        '"delta": {"type": "text_delta", "text": "{\\"members\\": []}"}}\n\n'))
    result = await AnthropicService(api_key="test-secret").analyze_with_prompt(IMAGE, "s", "u")
    assert result["success"] is False and result["error_code"] == "E_AI_BLOCKED"
    assert result["members"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key,status,events",
    [
        ("", None, ["ai_preflight", "ai_failed"]),
        ("never-log-secret", 401, ["ai_preflight", "ai_dispatch", "ai_http_response", "ai_failed"]),
        ("never-log-secret", 200, ["ai_preflight", "ai_dispatch", "ai_http_response", "ai_accepted"]),
    ],
)
async def test_drawing_trace_tracks_request_without_secrets(transport, caplog, monkeypatch, key, status, events):
    import logging
    from uuid import uuid4

    from src.core.reading_trace import reading_trace

    requests, responses = transport
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    caplog.set_level(logging.INFO, logger="src.core.reading_trace")
    if status:
        responses.append(stream_response() if status == 200 else httpx.Response(status, text="never-log-body"))
    task_id = str(uuid4())
    svc = AnthropicService(api_key=key)
    with reading_trace(task_id):
        result = await svc.analyze_with_prompt(IMAGE, "never-log-system", "never-log-prompt")
    rows = [json.loads(r.message.removeprefix("drawing_read ")) for r in caplog.records
            if r.name == "src.core.reading_trace"]
    assert [row["event"] for row in rows] == events
    assert all(row["task_id"] == task_id for row in rows)
    assert len({row["request_id"] for row in rows}) == 1
    assert rows[0]["credential_source"] == ("organization" if key else "missing")
    assert len(requests) == int(status is not None)
    if status:
        assert rows[2]["http_status"] == status
    else:
        assert rows[-1]["reason"] == "key_missing"
    assert result["success"] == (status == 200)
    assert "never-log-" not in caplog.text

    count = len(rows)
    await AnthropicService(api_key="").analyze_with_prompt(IMAGE, "system", "user")
    assert sum(r.name == "src.core.reading_trace" for r in caplog.records) == count


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,kind,message,expected",
    [
        (400, "invalid_request_error", "Your credit balance is too low to access the Anthropic API.", "E_AI_CREDIT_BALANCE"),
        (400, "invalid_request_error", "Missing input_schema.", "E_AI_PARSE"),
        (401, "authentication_error", "Invalid API key.", "E_AI_AUTH"),
    ],
)
async def test_provider_credit_balance_is_not_parse_error(transport, caplog, status, kind, message, expected):
    import logging
    from uuid import uuid4
    from src.core.reading_trace import reading_trace

    requests, responses = transport
    responses.append(httpx.Response(status, json={"error": {
        "type": kind, "message": message + " never-print-provider-body",
    }}))
    caplog.set_level(logging.INFO, logger="src.core.reading_trace")
    with reading_trace(str(uuid4())):
        result = await AnthropicService(api_key="not-a-real-key").analyze_with_prompt(IMAGE, "system", "user")
    assert result["error_code"] == expected
    assert len(requests) == 1
    assert "never-print-provider-body" not in caplog.text + result["error"]
    if expected == "E_AI_CREDIT_BALANCE":
        assert "残高" in result["error"]
        assert "provider_credit_balance" in caplog.text
