"""読取のハーネス v2 の AI の口（決定 30・2026-12-01・板 T-V2-S1 の 1-6・1-7）。

S1 の `run_pages` に渡す judge（判断する役・Q2）と reviewer（審査役・Q12）を作る。
- 指示文は設計書 `harness_v2/prompts/` の写し（この置き場の `prompts/`・版 v2.51）だけを使う（D14）。
  頭の文は 役の頭（判断する役は role_judge.md の「頭に付ける指示文」・審査役は Q12 の問いの 1 行目）→ COMMON → 積算の考え方（D44）。
- 判断する役に見せる物は「表題欄の切り出しと頁全体の縮小図」（Q2.json の show）。1 枚の画像に横に並べて送る
  （左＝頁全体の縮小図・右＝表題欄の切り出し）。表題欄の範囲が分からない頁は縮小図だけを送り、その旨を問いに書く（推測で切らない）。
- 審査役には図面の画像を見せない（role_review.md）。表と門の数を文字だけで送る。
- 費用: 1 回ごとの使用量と実額（`ai_spend.rate_for` の公式の単価）を `AiLedger` に残す。続けて 2 回失敗したら、
  以後は呼ばずに「不明」を返す（current-decisions.md の 8 節）。実額の合計が上限（既定 5 米ドル）に達したら送らない。
- 失敗・止めた問いは捨てない: 判断する役は「不明」（＝人への問い）、審査役は {"ありえない": [], "失敗": 理由} を返し、
  S1 の要約に残る。
"""
from __future__ import annotations

import asyncio
import io
import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from src.services.ai_spend import CostLimitReached, rate_for
from src.services.ai_usage_budget import Usage, rated_cost

PROMPTS = Path(__file__).with_name("prompts")
THUMB_LONG_SIDE = 1600        # 頁全体の縮小図の長い辺（px）
CROP_LONG_SIDE = 1600         # 表題欄の切り出しの長い辺の上限（px）
CROP_MARGIN = 0.15            # 表題欄の範囲の外に足す余白（範囲の大きさに対する割合）
RENDER_MAX_SIDE = 7000        # 切り出し用に描く頁の長い辺の上限（px）
COST_CAP_USD = Decimal("5")   # 1 回の流しの実額の上限（米ドル）
MAX_FAILURES = 2              # 続けての失敗でやめる回数（current-decisions.md 8 節）


def _read(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8").strip()


def _role_head(name: str) -> str:
    text = _read(name)
    return text.split("## 頭に付ける指示文（COMMON の前）", 1)[1].strip()


def spec(qid: str) -> dict[str, Any]:
    return json.loads(_read(f"{qid}.json"))


_Q12_HEAD = "あなたは型枠の積算士です。"


def system_prompt(role: str) -> str:
    """役の頭 → COMMON → 積算の考え方（D44）"""
    if role == "判断する役":
        head = _role_head("role_judge.md")
    elif role == "審査役":
        head = _Q12_HEAD   # Q12.json の note: 問いの文の頭の役の文（あなたは型枠の積算士です）を役の頭にする
    else:
        raise ValueError(f"この口が受け持たない役: {role}")
    return "\n\n".join([head, _read("common.md"), _read("knowledge.md")])


def _schema(qid: str) -> dict[str, Any]:
    q = spec(qid)
    if qid == "Q2":
        return {"type": "object", "properties": {
            "役目": {"type": "string", "enum": list(q["choices"])},
            "図名の文字": {"type": "string"}, "根拠": {"type": "string"}},
            "required": ["役目", "図名の文字", "根拠"]}
    if qid == "Q12":
        item = {"type": "object", "properties": {k: {"type": "string"} for k in ("行", "数字", "合わない相手", "理由")},
                "required": ["行", "数字", "合わない相手", "理由"]}
        return {"type": "object", "properties": {"ありえない": {"type": "array", "items": item}}, "required": ["ありえない"]}
    raise ValueError(qid)


class _Attempt:
    """送った 1 要求。AnthropicService は終わりに必ず unknown() を呼ぶので、先に閉じた物は上書きしない（ai_spend と同じ）"""

    def __init__(self, ledger: "AiLedger", model: str):
        self.ledger, self.model = ledger, model
        self.closed = False

    async def settle(self, usage: dict) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            parsed = Usage(**usage)
        except (TypeError, ValueError):
            self.ledger.last_usage = {"使用量": dict(usage), "米ドル": None, "モデル": self.model}
            return
        amount = rated_cost(parsed, rate_for(self.model))
        self.ledger.spent += amount
        self.ledger.last_usage = {"使用量": dict(usage), "米ドル": str(amount), "モデル": self.model}

    async def release(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.ledger.last_usage = {"使用量": {}, "米ドル": "0", "モデル": self.model}

    async def unknown(self) -> None:  # 使用量が分からないまま終わった要求（記録は「分からない」のまま）
        if self.closed:
            return
        self.closed = True
        self.ledger.last_usage = {"使用量": None, "米ドル": None, "モデル": self.model}


class AiLedger:
    """1 回の流しの AI の台帳（AnthropicService.spend に差す）。呼んだ全部を calls に残す"""

    def __init__(self, cap_usd: Decimal = COST_CAP_USD, max_failures: int = MAX_FAILURES):
        self.cap = Decimal(cap_usd)
        self.max_failures = max_failures
        self.spent = Decimal(0)
        self.failures_in_row = 0
        self.stopped: str | None = None
        self.calls: list[dict[str, Any]] = []
        self.last_usage: dict[str, Any] | None = None

    async def reserve(self, model: str, bound: Decimal) -> _Attempt:
        if self.spent >= self.cap:
            raise CostLimitReached({"code": "E_AI_COST_LIMIT", "message": f"実額 {self.spent} 米ドルが上限 {self.cap} に達した"})
        return _Attempt(self, model)

    def start_page(self, page: int | None) -> None:  # AnthropicService から呼ばれる事がある口（使わない）
        return None

    def summary(self) -> dict[str, Any]:
        return {"呼んだ回数": len(self.calls), "成功": sum(1 for c in self.calls if c["成功"]),
                "失敗": sum(1 for c in self.calls if not c["成功"]), "実額の米ドル": str(self.spent),
                "上限の米ドル": str(self.cap), "止めた理由": self.stopped,
                "呼ばなかった問い": sum(1 for c in self.calls if c.get("呼ばなかった"))}

    async def ask(self, service: Any, qid: str, page: int | None, image: bytes | None, system: str, user: str,
                  use_pro: bool) -> dict[str, Any] | None:
        """1 問を送る。止めている時・失敗の時は None（理由は calls に残る）"""
        entry: dict[str, Any] = {"型": qid, "頁": page, "成功": False}
        if self.stopped:
            entry.update({"呼ばなかった": True, "理由": self.stopped})
            self.calls.append(entry)
            return None
        self.last_usage = None
        started = time.monotonic()
        result = await service.analyze_with_prompt(image, system, user, use_pro=use_pro, response_schema=_schema(qid),
                                                   mime_type="image/png")
        entry.update({"秒": round(time.monotonic() - started, 1), **(self.last_usage or {"使用量": None, "米ドル": None}),
                      "モデル": (result or {}).get("model_used") or (self.last_usage or {}).get("モデル")})
        if not (result or {}).get("success"):
            self.failures_in_row += 1
            entry["理由"] = f"{(result or {}).get('error_code')}: {(result or {}).get('error')}"
            if (result or {}).get("error_code") == "E_AI_COST_LIMIT":
                self.stopped = f"実額の上限 {self.cap} 米ドルに達した"
            elif self.failures_in_row >= self.max_failures:
                self.stopped = f"続けて {self.failures_in_row} 回失敗した（最後: {entry['理由']}）"
            self.calls.append(entry)
            return None
        self.failures_in_row = 0
        entry["成功"] = True
        answer = {k: v for k, v in result.items() if k not in ("success", "raw_response", "model_used", "model_fallback")}
        entry["答え"] = answer
        self.calls.append(entry)
        return answer


def _png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()


def q2_image(page_image: Image.Image, size_pt: tuple[float, float], area_pt: list[float] | None) -> tuple[bytes, bool]:
    """左＝頁全体の縮小図・右＝表題欄の切り出し（範囲がある時だけ）。戻り値 (PNG, 切り出しを付けたか)"""
    thumb = page_image.copy()
    thumb.thumbnail((THUMB_LONG_SIDE, THUMB_LONG_SIDE), Image.Resampling.LANCZOS)
    if not area_pt:
        return _png(thumb), False
    sx, sy = page_image.width / size_pt[0], page_image.height / size_pt[1]
    x0, y0, x1, y1 = area_pt
    mx, my = (x1 - x0) * CROP_MARGIN, (y1 - y0) * CROP_MARGIN
    box = (max(0, int((x0 - mx) * sx)), max(0, int((y0 - my) * sy)),
           min(page_image.width, int((x1 + mx) * sx) + 1), min(page_image.height, int((y1 + my) * sy) + 1))
    if box[2] - box[0] < 2 or box[3] - box[1] < 2:
        return _png(thumb), False
    crop = page_image.crop(box)
    crop.thumbnail((CROP_LONG_SIDE, CROP_LONG_SIDE), Image.Resampling.LANCZOS)
    sheet = Image.new("RGB", (thumb.width + 16 + crop.width, max(thumb.height, crop.height)), "white")
    sheet.paste(thumb, (0, 0))
    sheet.paste(crop, (thumb.width + 16, 0))
    return _png(sheet), True


def render_pdf_page(pdf: bytes, size_pt: tuple[float, float]) -> Callable[[int], Image.Image]:
    """頁の画像を描く口（poppler）。長い辺が RENDER_MAX_SIDE を超えない解像度・最大 200 dpi"""
    from pdf2image import convert_from_bytes

    def render(page: int) -> Image.Image:
        dpi = int(min(200, RENDER_MAX_SIDE * 72 / max(size_pt)))
        return convert_from_bytes(pdf, dpi=dpi, first_page=page, last_page=page)[0]

    return render


def _run(coro):
    return asyncio.run(coro)


def make_judge(service: Any, ledger: AiLedger, render: Callable[[int], Image.Image],
               sizes: dict[int, tuple[float, float]], use_pro: bool = True) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """S1 の 1-6 の judge。request は run_pages が作る Q2 の依頼（型・問い・選択肢・頁・図名・表題欄の範囲）"""
    q = spec("Q2")
    system = system_prompt("判断する役")

    def judge(request: dict[str, Any]) -> dict[str, Any]:
        page = request["頁"]
        if ledger.stopped:
            ledger.calls.append({"型": "Q2", "頁": page, "成功": False, "呼ばなかった": True, "理由": ledger.stopped})
            return {"役目": "不明", "図名の文字": "", "根拠": f"AI を呼んでいない（{ledger.stopped}）"}
        image, cropped = q2_image(render(page), sizes[page], request.get("表題欄の範囲"))
        shown = ("画像の左が頁全体の縮小図、右が表題欄の切り出しです。" if cropped
                 else "画像は頁全体の縮小図です（表題欄の範囲をプログラムが見つけられなかったので、切り出しはありません）。")
        user = "\n".join([
            q["prompt"],
            shown,
            "選択肢: " + "／".join(q["choices"]),
            f"プログラムが読んだ図名: {request.get('図名') or '（見つからない）'}",
            "答えは JSON で {\"役目\": 選択肢の 1 つ, \"図名の文字\": 見えたとおりの図名, \"根拠\": 位置（px）を含む 1 文}。",
        ])
        answer = _run(ledger.ask(service, "Q2", page, image, system, user, use_pro))
        if answer is None:
            return {"役目": "不明", "図名の文字": "", "根拠": f"AI の答えが得られない（{ledger.calls[-1].get('理由')}）"}
        return answer

    return judge


def make_reviewer(service: Any, ledger: AiLedger, stage_name: str = "頁の役目",
                  use_pro: bool = True) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """S1 の 1-7 の reviewer（Q12）。表と門の数を文字だけで送る（画像は見せない）"""
    q = spec("Q12")
    system = system_prompt("審査役")
    prompt = q["prompt"].replace("{段の名前}", stage_name)
    if not prompt.startswith(_Q12_HEAD):
        raise ValueError("Q12 の問いの文の頭が役の文で始まらない（設計書の写しを確かめる）")
    body = prompt[len(_Q12_HEAD):]

    def reviewer(request: dict[str, Any]) -> dict[str, Any]:
        user = "\n".join([
            body,
            "表（1 行 1 頁）:",
            json.dumps(request.get("表") or [], ensure_ascii=False),
            "出口の門の数:",
            json.dumps(request.get("門の数") or {}, ensure_ascii=False),
            "プログラムの検算（数で確かめた、ありえない所）:",
            json.dumps(request.get("検算") or [], ensure_ascii=False),
            "答えは JSON で {\"ありえない\": [{\"行\", \"数字\", \"合わない相手\", \"理由\"}]}。",
        ])
        answer = _run(ledger.ask(service, "Q12", None, None, system, user, use_pro))
        if answer is None:
            return {"ありえない": [], "失敗": ledger.calls[-1].get("理由")}
        return answer

    return reviewer
