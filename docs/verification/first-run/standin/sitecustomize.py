"""AI の代役（隔離環境の API と処理担当だけ・PYTHONPATH に足した時だけ読まれる）。

製品のコードは変えず、外へ出る httpx の口だけを差し替える。AI の提供元への要求には、合成の基礎伏図
（make_pdf.py）の答えを返し、それ以外の外向きの要求は断る。返した要求の種類を 1 行ずつ /standin-log/ へ残す
（キー・画像・指示文は書かない）。知らない種類の要求は「unknown」と記録し、通しの試験を落とす。
"""
import json
import os
import time


# 数字は必ず小数で書く（整数が混じると、製品の根拠の突き合わせが別の値とみなす）
def _evidence(width, depth, height, reference, value, **placement):
    return {"version": 1, "level": {"reference": reference, "value_m": value, "datum": "floor"}, "placement": placement,
            "dimension_candidates": [{"basis": "design", "width": width, "depth": depth, "height": height}],
            "unresolved_fields": []}


def _layout():
    # 通り芯 X1 左・X2 右（7.0m）、Y1 下・Y2 上（6.0m）。基点は右下の基礎（X2-Y1）
    members = []

    def add(**member):
        members.append({"is_anchor": False, "pickup_order": len(members) + 1, "confidence": 0.95, **member})

    for grid_x, grid_y, x, y, box in (("X2", "Y1", 0.0, 0.0, [0.69, 0.62, 0.75, 0.70]),
                                      ("X1", "Y1", -7.0, 0.0, [0.25, 0.62, 0.31, 0.70]),
                                      ("X2", "Y2", 0.0, 6.0, [0.69, 0.22, 0.75, 0.30]),
                                      ("X1", "Y2", -7.0, 6.0, [0.25, 0.22, 0.31, 0.30])):
        add(type="FND", name="F1", width=1.5, depth=1.5, height=0.6, relative_x=x, relative_y=y, is_anchor=not members,
            grid_x=grid_x, grid_y=grid_y, grid_location=f"{grid_x}-{grid_y}", bbox_2d=box,
            input_evidence=_evidence(1.5, 1.5, 0.6, "top", -0.6, grid_x=grid_x, grid_y=grid_y))
    for direction, frm, to, x, y, at, box in (("X", "X1", "X2", -3.5, 0.0, {"grid_y": "Y1"}, [0.31, 0.64, 0.69, 0.68]),
                                              ("X", "X1", "X2", -3.5, 6.0, {"grid_y": "Y2"}, [0.31, 0.24, 0.69, 0.28]),
                                              ("Y", "Y1", "Y2", -7.0, 3.0, {"grid_x": "X1"}, [0.26, 0.30, 0.30, 0.62]),
                                              ("Y", "Y1", "Y2", 0.0, 3.0, {"grid_x": "X2"}, [0.70, 0.30, 0.74, 0.62])):
        add(type="FGB", name="FG1", width=0.4, depth=0.8, height=0.8, from_grid=frm, to_grid=to, direction=direction,
            relative_x=x, relative_y=y, bbox_2d=box, **at,
            input_evidence=_evidence(0.4, None, 0.8, "top", -0.1, from_grid=frm, to_grid=to, direction=direction, **at))
    # 最後の基礎梁は、同じ区分の寸法の候補を 2 つ書く（実際の AI で出た形・W1-e）。まとめての確認では片付かない
    members[-1]["input_evidence"]["dimension_candidates"][0]["top_m"] = -0.1
    members[-1]["input_evidence"]["dimension_candidates"].append(
        {"basis": "design", "width": 0.4, "depth": None, "height": 0.75, "top_m": -0.1, "source_text": "断面図 750"})
    # 図面に厚さの書かれていない基礎（読めない値は null）。積算では数量に入らず、読取確認で人が入れる
    add(type="FND", name="F2", width=1.0, depth=1.0, height=None, relative_x=-3.5, relative_y=3.0,
        bbox_2d=[0.48, 0.42, 0.52, 0.50], input_evidence=_evidence(1.0, 1.0, None, "top", -0.6))
    return {"members": members, "page_type": "FLOOR_PLAN", "page_type_reason": "基礎伏図",
            "building_dimensions": {"width": 7.0, "depth": 6.0, "grid_spacings_x": [7.0], "grid_spacings_y": [6.0],
                                    "grid_labels_x": [{"label": "X1", "position": 0.0}, {"label": "X2", "position": 7.0}],
                                    "grid_labels_y": [{"label": "Y1", "position": 0.0}, {"label": "Y2", "position": 6.0}]},
            "scale_info": {"unit": "mm", "scale": "1/100"}}


def _answer(body):
    system = body.get("system") or ""
    if "どの種類のページか" in system:
        return "classify_page", {"page_type": "FLOOR_PLAN", "title": "基礎伏図", "floor_label": "基礎", "confidence": 0.9}
    if "アンカー基準方式" in system:
        return "extract_anchor_layout", _layout()
    return "unknown", {}


def _stream(model, answer):
    text = json.dumps(answer, ensure_ascii=False)
    events = [
        {"type": "message_start", "message": {"model": model, "role": "assistant", "content": [],
                                              "usage": {"input_tokens": 1, "output_tokens": 1}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 1}},
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events).encode()


def _install():
    import httpx

    def log(record):
        try:
            with open("/standin-log/requests.jsonl", "a") as handle:
                handle.write(json.dumps({"at": time.time(), **record}, ensure_ascii=False) + "\n")
        except OSError:
            pass

    async def handle(self, request):
        if request.url.host != "api.anthropic.com" or request.url.path != "/v1/messages":
            log({"kind": "refused", "host": request.url.host})
            raise httpx.ConnectError("外へ出る要求は断る（通しの試験の隔離環境）", request=request)
        body = json.loads(await request.aread())
        kind, answer = _answer(body)
        fail = os.path.exists("/standin-log/fail")   # 試験が置く印: 読み取りの失敗を作る
        log({"kind": kind, "failed": fail, "model": body.get("model"), "pid": os.getpid()})
        if fail and kind != "classify_page":
            return httpx.Response(503, content=b"{}", request=request)
        # 進み具合の表示を見るため、本読みは数秒かける
        if kind == "extract_anchor_layout":
            import asyncio
            await asyncio.sleep(6)
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              content=_stream(body.get("model"), answer), request=request)

    def refuse(self, request):
        log({"kind": "refused-sync", "host": request.url.host})
        raise httpx.ConnectError("外へ出る要求は断る（通しの試験の隔離環境）", request=request)

    httpx.AsyncHTTPTransport.handle_async_request = handle
    httpx.HTTPTransport.handle_request = refuse


try:
    _install()
except ImportError:
    pass
