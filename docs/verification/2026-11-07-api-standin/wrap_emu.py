# Anthropic API の通信先だけを差し替える。製品のコードは変えない（system が組み立てる指示文・画像・解析はそのまま）。
# 要求を /emu/req に書き、/emu/res に答えが置かれるまで待ち、API と同じ形式の応答を返す。
import asyncio, base64, hashlib, json, pathlib, sys
sys.path.insert(0, "/app")
import httpx
REQ, RES = pathlib.Path("/emu/req"), pathlib.Path("/emu/res")
_Real = httpx.AsyncClient
class EmuTransport(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request):
        assert request.url.host == "api.anthropic.com"
        body = json.loads(await request.aread())
        content = body["messages"][0]["content"]
        media = content[0]["source"]
        data = base64.b64decode(media["data"])
        text = content[-1]["text"]
        key = hashlib.sha256(data + text.encode()).hexdigest()[:12]
        ext = {"image/png": "png", "image/jpeg": "jpg", "application/pdf": "pdf"}.get(media["media_type"], "bin")
        (REQ / f"{key}.{ext}").write_bytes(data)
        (REQ / f"{key}.txt").write_text(f"[model] {body['model']} [effort] {body['output_config'].get('effort')}\n[system]\n{body['system']}\n[user]\n{text}\n[format] {json.dumps(body['output_config'].get('format'), ensure_ascii=False)}\n")
        path = RES / f"{key}.json"
        while not path.exists():
            await asyncio.sleep(1)
        answer = path.read_text()
        (REQ / f"{key}.done").write_text("")
        events = [{"type": "content_block_delta", "delta": {"type": "text_delta", "text": answer}},
                  {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}, {"type": "message_stop"}]
        sse = "".join(f"data: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())
class Patched(_Real):
    def __init__(self, *a, **k):
        k["transport"] = EmuTransport()
        super().__init__(*a, **k)
httpx.AsyncClient = Patched
if sys.argv[1] == "api":
    import uvicorn
    uvicorn.run("src.main:app", host="0.0.0.0", port=8000)
else:
    from src.celery_app import celery_app
    celery_app.worker_main(["worker", "--concurrency=2", "--loglevel=warning"])
