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
- 答えの後（after.json・D54・監査 T-V2-S1-A 9）: ① 形の検査（JSON・欄・選択肢）が通らない答えは ② 別の 1 本に同じ問いを
  1 回だけ投げ直す（`ask` の中・試行 2）。それも壊れたら「不明」。⑦ 確かめが通らない時の読み直し（Q11）は S1 の run_pages が
  決め、ここでは request の「型」が Q11 の時に切り出しを広げて（前の答えは見せず・問いの文は元の型のまま）送る。
  1 回ごとの台帳の行に問いの番号・試行・元の型を残す。頁の画像を描けない時は AI を呼ばずに「不明」（台帳に理由）。
"""
from __future__ import annotations

import asyncio
import io
import json
import time
from contextvars import ContextVar
from functools import partial
from threading import Lock
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw

from src.services.ai_spend import CostLimitReached, rate_for
from src.services.ai_usage_budget import Usage, rated_cost
from src.services.harness_v2.s1_page_roles import literal_match

from . import q8_view

PROMPTS = Path(__file__).with_name("prompts")
THUMB_LONG_SIDE = 1600        # 頁全体の縮小図の長い辺（px）
CROP_LONG_SIDE = 1600         # 表題欄の切り出しの長い辺の上限（px）
CROP_MARGIN = 0.15            # 表題欄の範囲の外に足す余白（範囲の大きさに対する割合）
REREAD_CROP_MARGIN = 0.6      # 読み直し（Q11）の切り出しの余白（Q11.json の show: 切り出しを広げる）
REREAD_THUMB_LONG_SIDE = 2400  # 表題欄の範囲が無い頁の読み直しで送る縮小図の長い辺（切り出しが無いので解像度を上げて見せ方を変える）
SHAPE_ERRORS = ("E_AI_PARSE", "E_AI_TRUNCATED")   # 形が壊れた答え（after.json ②の問い直しの対象。網・鍵・上限の失敗は問い直さない）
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
    elif role == "読む役":
        head = _role_head("role_read.md")
    elif role == "審査役":
        head = _Q12_HEAD   # Q12.json の note: 問いの文の頭の役の文（あなたは型枠の積算士です）を役の頭にする
    else:
        raise ValueError(f"この口が受け持たない役: {role}")
    return "\n\n".join([head, _read("common.md"), _read("knowledge.md")])


def _schema(qid: str, choices=None) -> dict[str, Any]:
    if qid == "Q11":   # 読み直しの答えは元の型のまま（Q11.json の answer）。S1 の元の型は Q2 だけ
        qid = "Q2"
    q = spec(qid)
    if qid == "Q2":
        return {"type": "object", "properties": {
            "役目": {"type": "string", "enum": list(q["choices"])},
            "図名の文字": {"type": "string"}, "根拠": {"type": "string"}},
            "required": ["役目", "図名の文字", "根拠"]}
    if qid == "Q3":   # 通り芯の名前（S2 の 2-3）。名前は文字か「不明」
        return {"type": "object", "properties": {"名前": {"type": "string"}, "根拠": {"type": "string"}},
                "required": list(q["answer"])}
    if qid == "Q4":   # 工区の候補（S2 の 2-6）。境は通り芯と両側の工区の名前 2 つ。書かれていなければ境は空の並び
        item = {"type": "object", "properties": {
            "通り芯": {"type": "string"},
            "両側": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 2}},
            "required": ["通り芯", "両側"]}
        return {"type": "object", "properties": {"境": {"type": "array", "items": item}, "根拠": {"type": "string"}},
                "required": list(q["answer"])}
    if qid == "Q5":
        return _object_schema({key: {"type": (["integer", "null"] if kind == "int|null" else "string")}
                               for key, kind in q["answer"].items()})
    if qid == "Q8":
        return _object_schema({key: {"type": "string", **({"enum": q["choices"]} if kind == "choice" else {})}
                               for key, kind in q["answer"].items()})
    if qid == "Q7":
        from .question_payload import answer_schema
        return answer_schema(qid, choices)
    if qid == "Q9":
        return _object_schema({"端": {"type": "string", "enum": q["choices"]},
                               "根拠": {"type": "string"}})
    if qid == "Q14":
        text = {"type": "string"}
        return _object_schema({
            "種類": {**text, "enum": q["choices"]}, "床まで届く": {"type": ["boolean", "null"]},
            "幅": text, "高さ": text, "記号の頭の字": text, "根拠": text,
            "読み方の候補": {"type": "array", "items": text, "maxItems": 2},
        })
    if qid == "Q6":
        text = {"type": "string"}
        optional = {"type": ["string", "null"]}
        row = _object_schema({"部材": {**text, "enum": q["choices"]}, "範囲": text,
                              "符号": optional, "断面": optional, "原文": text})
        return _object_schema({"既定": {"type": "array", "items": row}})
    if qid == "Q13":
        text = {"type": "string"}
        content = {"対象": text, "値": text, "単位": {"type": ["string", "null"]}}
        row = {"種類": {**text, "enum": q["choices"]}, "中身": _object_schema(content),
               "範囲": text, "原文": text, "読み方の候補": {"type": "array", "items": text, "maxItems": 2}}
        return _object_schema({"決まり": {"type": "array", "items": _object_schema(row), "minItems": 1}})
    if qid == "Q15":
        return _object_schema({"意味": {"type": "string", "enum": q["choices"]}, "2本線": {"type": "boolean"},
                               "近くの符号": {"type": ["string", "null"]}, "根拠": {"type": "string"}})
    if qid == "Q16":
        return _object_schema({key: {"type": "string"} for key in q["answer"]})
    if qid == "Q12":
        item ={"type": "object", "properties": {k: {"type": "string"} for k in ("行", "数字", "合わない相手", "理由")},
                "required": ["行", "数字", "合わない相手", "理由"]}
        return {"type": "object", "properties": {"ありえない": {"type": "array", "items": item}}, "required": ["ありえない"]}
    raise ValueError(qid)


def _object_schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(properties)}


def _fits_schema(value: Any, schema: dict[str, Any]) -> bool:
    kind = schema["type"]
    if kind == "object":
        return isinstance(value, dict) and all(key in value and _fits_schema(value[key], schema["properties"][key])
                                               for key in schema["required"])
    if kind == "array":
        return (isinstance(value, list) and schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", len(value))
                and all(_fits_schema(item, schema["items"]) for item in value))
    if kind == "boolean":
        return type(value) is bool
    if isinstance(kind, list):
        return any(
            value is None if k == "null" else _fits_schema(value, {**schema, "type": k})
            for k in kind
        )
    return isinstance(value, str) and ("enum" not in schema or value in schema["enum"])


LITERAL_FIELDS = {"Q2": "図名の文字", "Q11": "図名の文字"}   # 「見えたとおり」の欄（Q11 は元の型 Q2 の欄）


def shape_problem(qid: str, answer: Any, literal: dict[str, Any] | None = None) -> str | None:
    """after.json ① 形の検査（JSON の形・欄が全部あるか・choice は選択肢の中か・「見えたとおり」の欄は切り出しの文字データ
    〈literal＝S1 の literal_target。あれば〉と一字一句合うか）。通れば None、通らなければ理由（監査 T-V2-S0c-A 6）。
    判断する役が「不明」で図名を書かない答えは字面を照らさない（読めないと答えた事を形の壊れとしない）"""
    schema = _schema(qid, (literal or {}).get("選択肢"))
    if qid == "Q7":
        from . import q7_view
        if not _fits_schema(answer, schema):
            return "答えの欄または選択肢が型と違う"
        return q7_view.answer_problem(answer)
    if qid in ("Q6", "Q13", "Q14", "Q15"):
        return None if _fits_schema(answer, schema) else "答えの欄または選択肢が型と違う"
    if not isinstance(answer, dict):
        return "答えが JSON の物（辞書）でない"
    for key in schema["required"]:
        if key not in answer:
            return f"欄「{key}」が無い"
    for key, rule in schema["properties"].items():
        value = answer[key]
        if rule["type"] == ["integer", "null"] and value is not None and type(value) is not int:
            return f"欄「{key}」が整数でない"
        if rule["type"] == "string" and not isinstance(value, str):
            return f"欄「{key}」が文字でない"
        if "enum" in rule and value not in rule["enum"]:
            return f"欄「{key}」の「{value}」が選択肢に無い"
        if rule["type"] == "array":
            if not isinstance(value, list):
                return f"欄「{key}」が並びでない"
            for item in value:
                if not isinstance(item, dict):
                    return f"欄「{key}」の 1 件に欄が欠ける"
                for k in rule["items"]["required"]:
                    sub, got = rule["items"]["properties"][k], item.get(k)
                    if sub["type"] == "string" and not isinstance(got, str):
                        return f"欄「{key}」の 1 件に欄が欠ける"
                    if sub["type"] == "array" and not (isinstance(got, list) and all(isinstance(v, str) for v in got)
                                                       and sub.get("minItems", 0) <= len(got) <= sub.get("maxItems", len(got))):
                        return f"欄「{key}」の 1 件の欄「{k}」の並びの形が違う"
    if qid == "Q8" and literal is not None:
        return q8_view.answer_problem(answer, literal.get("周辺の文字", ()))
    if qid == "Q16":
        phrase = answer["言い回し"]
        if literal and (phrase or answer["階"] != "不明") and (not phrase.strip() or phrase not in literal["文字"]):
            return "言い回しが図名の原文に無い"
    field = LITERAL_FIELDS.get(qid)
    said = str(answer.get(field) or "").strip() if field else ""
    if literal and field and not (answer.get("役目") == "不明" and not said) and not literal_match(said, literal):
        how = "一字一句" if literal.get("一字一句") else "整形しても"
        return f"欄「{field}」の「{said}」が{literal.get('相手') or '文字データ'}「{literal['文字']}」と{how}合わない"
    return None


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
        with self.ledger.lock:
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
        self._usage = ContextVar("request_usage", default=None)
        self.lock = Lock()

    @property
    def last_usage(self):
        return self._usage.get()

    @last_usage.setter
    def last_usage(self, value):
        self._usage.set(value)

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
                  use_pro: bool, number: str | None = None, origin: str | None = None,
                  literal: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """1 問を送る。形の壊れた答え（字面が切り出しの文字と合わない答えを含む・literal）は別の 1 本に同じ問いを
        1 回だけ投げ直す（after.json ①②・同じ問いに通算 1 回）。止めている時・失敗の時・2 本とも壊れた時は None
        （理由は試行ごとに calls に残る）"""
        for attempt in (1, 2):
            answer, retry = await self._ask_once(service, qid, page, image, system, user, use_pro,
                                                 {"番号": number, "試行": attempt, "元の型": origin}, literal)
            if answer is not None or not retry:
                return answer
        return None

    async def _ask_once(self, service: Any, qid: str, page: int | None, image: bytes | None, system: str, user: str,
                        use_pro: bool, tags: dict[str, Any],
                        literal: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, bool]:
        """戻り値 (答え, 形が壊れたので問い直すか)"""
        entry: dict[str, Any] = {"型": qid, "頁": page, **{k: v for k, v in tags.items() if v is not None}, "成功": False}
        if self.stopped:
            entry.update({"呼ばなかった": True, "理由": self.stopped})
            self.calls.append(entry)
            return None, False
        self.last_usage = None
        started = time.monotonic()
        answer_type = (tags.get("元の型") or "Q2") if qid == "Q11" else qid
        result = await service.analyze_with_prompt(image, system, user, use_pro=use_pro, response_schema=_schema(answer_type, (literal or {}).get("選択肢")),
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
            return None, (result or {}).get("error_code") in SHAPE_ERRORS
        answer = {k: v for k, v in result.items() if k not in ("success", "raw_response", "model_used", "model_fallback")}
        problem = shape_problem(answer_type, answer, literal)
        if problem:   # 送れたが形が壊れた答え（失敗に数える・答えは捨てずに台帳へ）
            self.failures_in_row += 1
            entry.update({"理由": f"形の検査が通らない: {problem}", "壊れた答え": answer})
            if self.failures_in_row >= self.max_failures:
                self.stopped = f"続けて {self.failures_in_row} 回失敗した（最後: {entry['理由']}）"
            self.calls.append(entry)
            return None, True
        self.failures_in_row = 0
        entry["成功"] = True
        entry["答え"] = answer
        self.calls.append(entry)
        return answer, False


def _png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()


def q2_image(page_image: Image.Image, size_pt: tuple[float, float], area_pt: list[float] | None,
             reread: bool = False) -> tuple[bytes, bool]:
    """左＝頁全体の縮小図・右＝表題欄の切り出し（範囲がある時だけ）。戻り値 (PNG, 切り出しを付けたか)。
    reread（読み直し Q11）は切り出しの余白を広げ、範囲の無い頁は縮小図の解像度を上げる"""
    thumb = page_image.copy()
    side = REREAD_THUMB_LONG_SIDE if reread and not area_pt else THUMB_LONG_SIDE
    thumb.thumbnail((side, side), Image.Resampling.LANCZOS)
    if not area_pt:
        return _png(thumb), False
    sx, sy = page_image.width / size_pt[0], page_image.height / size_pt[1]
    x0, y0, x1, y1 = area_pt
    margin = REREAD_CROP_MARGIN if reread else CROP_MARGIN
    mx, my = (x1 - x0) * margin, (y1 - y0) * margin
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

    render.region = partial(q8_view.render_region, pdf)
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
        if request.get("型") == "Q16":
            floor_spec = spec("Q16")
            evidence = {"図名": request["図名"], "前後の図と高さの根拠": request["前後の図と高さの根拠"]}
            user = floor_spec["prompt"] + "\n" + json.dumps(evidence, ensure_ascii=False)
            answer = _run(ledger.ask(service, "Q16", page, None, system, user, use_pro,
                                     number=request.get("番号"), literal={"文字": request["図名"]}))
            return answer or {"言い回し": "", "階": "不明", "根拠": "答えが得られない"}
        qid = "Q11" if request.get("型") == "Q11" else "Q2"
        tags = {"番号": request.get("番号"), **({"元の型": "Q2"} if qid == "Q11" else {})}
        if ledger.stopped:
            ledger.calls.append({"型": qid, "頁": page, **tags, "成功": False, "呼ばなかった": True, "理由": ledger.stopped})
            return {"役目": "不明", "図名の文字": "", "根拠": f"AI を呼んでいない（{ledger.stopped}）"}
        try:
            image, cropped = q2_image(render(page), sizes[page], request.get("表題欄の範囲"), reread=qid == "Q11")
        except Exception as exc:  # noqa: BLE001 — 描けない頁は止めずに「不明」（人への問い）にする（監査 T-V2-S1-A 9）
            why = f"頁の画像を描けない（{type(exc).__name__}: {exc}）"
            ledger.calls.append({"型": qid, "頁": page, **tags, "成功": False, "呼ばなかった": True, "理由": why})
            return {"役目": "不明", "図名の文字": "", "根拠": f"AI を呼んでいない（{why}）"}
        shown = ("画像の左が頁全体の縮小図、右が表題欄の切り出しです。" if cropped
                 else "画像は頁全体の縮小図です（表題欄の範囲をプログラムが見つけられなかったので、切り出しはありません）。")
        user = "\n".join([
            q["prompt"],
            shown,
            "選択肢: " + "／".join(q["choices"]),
            f"プログラムが読んだ図名: {request.get('図名') or '（見つからない）'}",
            "答えは JSON で {\"役目\": 選択肢の 1 つ, \"図名の文字\": 見えたとおりの図名, \"根拠\": 位置（px）を含む 1 文}。",
        ])
        answer = _run(ledger.ask(service, qid, page, image, system, user, use_pro, number=request.get("番号"),
                                 origin="Q2" if qid == "Q11" else None, literal=request.get("照らす文字")))
        if answer is None:
            return {"役目": "不明", "図名の文字": "", "根拠": f"AI の答えが得られない（{ledger.calls[-1].get('理由')}）"}
        return answer

    judge.checks_shape = True   # ① ② は台帳の中で済ませる（頁は形の問い直しを重ねない・監査 T-V2-S0c-A 6）
    judge.checks_floor_shape = True
    return judge


def make_reviewer(service: Any, ledger: AiLedger, stage_name: str = "頁の役目",
                  use_pro: bool = True, row_label: str = "1 行 1 頁") -> Callable[[dict[str, Any]], dict[str, Any]]:
    """S1 の 1-7 の reviewer（Q12）。表と門の数を文字だけで送る（画像は見せない）。S0 の 0-門 は
    stage_name="受付と実寸化"・row_label="1 行 1 図"（s0_intake.exit_gate が同じ型の request を渡す）"""
    q = spec("Q12")
    system = system_prompt("審査役")
    prompt = q["prompt"].replace("{段の名前}", stage_name)
    if not prompt.startswith(_Q12_HEAD):
        raise ValueError("Q12 の問いの文の頭が役の文で始まらない（設計書の写しを確かめる）")
    body = prompt[len(_Q12_HEAD):]

    def reviewer(request: dict[str, Any]) -> dict[str, Any]:
        user = "\n".join([
            body,
            f"表（{row_label}）:",
            json.dumps(request.get("表") or [], ensure_ascii=False),
            "出口の門の数:",
            json.dumps(request.get("門の数") or {}, ensure_ascii=False),
            "プログラムの検算（数で確かめた、ありえない所）:",
            json.dumps(request.get("検算") or [], ensure_ascii=False),
            "答えは JSON で {\"ありえない\": [{\"行\", \"数字\", \"合わない相手\", \"理由\"}]}。",
        ])
        answer = _run(ledger.ask(service, "Q12", None, None, system, user, use_pro, number=request.get("番号")))
        if answer is None:
            return {"ありえない": [], "失敗": ledger.calls[-1].get("理由")}
        return answer

    reviewer.checks_shape = True
    return reviewer



def q7_image(page_image, size_pt, bounds, overlays):
    """図の紙面から符号の周りを切り出し、二組を赤と青で重ねる。"""
    sx, sy = (px / pt for px, pt in zip(page_image.size, size_pt))
    x, y, u, v = bounds
    clip = (max(0, round(x * sx)), max(0, round(y * sy)),
            min(page_image.width, round(u * sx)), min(page_image.height, round(v * sy)))
    if clip[0] >= clip[2] or clip[1] >= clip[3]:
        raise ValueError("符号の切り出し範囲がありません")
    image = page_image.crop(clip).convert("RGB")
    draw = ImageDraw.Draw(image)
    colours = {"赤": "red", "青": "blue", "緑": "green"}
    for layer in overlays:
        for ends in layer["線_紙pt"]:
            points = [(px * sx - clip[0], py * sy - clip[1]) for px, py in ends]
            draw.line(points, fill=colours[layer["色"]], width=2)
            if layer.get("番号"):
                x, y = points[0]
                draw.text((x + 4, y + 4), layer["番号"], fill=colours[layer["色"]],
                          stroke_width=1, stroke_fill="white")
    image.thumbnail((CROP_LONG_SIDE, CROP_LONG_SIDE), Image.Resampling.LANCZOS)
    return _png(image)


def make_symbol_judge(service, ledger, render, sizes, use_pro=True):
    """符号を結ぶ判断役。図を描けない時は、問いを保留して続ける。"""
    system = system_prompt("判断する役")
    lock = Lock()

    def judge(request):
        page = request["頁"]
        qid = request["型"]
        try:
            from .pipeline_ai import stage_question
            from .question_payload import make_image, prompts
            question = stage_question("S4", request)
            image = make_image(question, render, sizes)
            _, prompt = prompts(question)
            request = {**request, "問い": prompt}
        except (KeyError, ValueError, OSError) as error:
            with lock:
                ledger.calls.append({"型": qid, "頁": page, "番号": request["番号"],
                                     "成功": False, "呼ばなかった": True, "理由": str(error)})
            return {"失敗": "切り出しを表示できない", "送信回数": 0}
        return recorded_request(ledger, service, qid, page, image, system, request, use_pro, "Q7",
                                literal={"選択肢": request["選択肢"]})

    judge.checks_shape = True
    return judge


def recorded_request(ledger, service, qid, page, image, system, request, use_pro, origin, literal=None):
    number = request["番号"]
    start = len(ledger.calls)
    answer = _run(ledger.ask(service, qid, page, image, system, request["問い"], use_pro,
                             number=number, origin=origin if qid == "Q11" else None, literal=literal))
    calls = [r for r in ledger.calls[start:] if r.get("番号") == number]
    return {**(answer if answer is not None else {"失敗": calls[-1]["理由"] if calls else "答えが得られない"}),
            "送信回数": sum(not r.get("呼ばなかった") for r in calls),
            "提供元の試行": [{k: r[k] for k in ("試行", "成功", "答え", "壊れた答え", "呼ばなかった", "理由") if k in r}
                            for r in calls]}


def attempt_count(attempts):
    return sum(r["答え"].get("送信回数", 1) if isinstance(r["答え"], dict) else 1 for r in attempts)


def make_crop_role(service, ledger, render, sizes, origin, use_pro=True):
    """既存の型に対して切り出しだけを送る。読み直しは元の型を使う。"""
    specification = spec(origin)
    system = system_prompt(specification["role"])

    def ask(request):
        material = request.get("資料") or {}
        section = request.get("見せる図") or {}
        page = request.get("頁") or request.get("頁番号") or section.get("頁") or material.get("頁")
        if isinstance(page, str) and page.startswith("p") and page[1:].isdigit():
            page = int(page[1:])
        box = (request.get("切り出し_紙pt") or section.get("bbox_pt")
               or material.get("範囲_紙pt"))
        try:
            if origin == "Q8":
                from .pipeline_ai import stage_question
                from .question_payload import make_image, prompts

                question = stage_question("S5", request)
                image = make_image(question, render, sizes)
                _, user = prompts(question)
                request = {**request, "問い": user}
            else:
                image = q7_image(render(page), sizes[page], box, ()) if box else None
        except (KeyError, ValueError, OSError, TypeError):
            image = None
        if image is None:
            return {"失敗": "切り出しを表示できない", "送信回数": 0}
        return recorded_request(ledger, service, request.get("型", origin), page, image,
                                system, request, use_pro, origin,
                                literal={"周辺の文字": request["周辺の文字"]} if origin == "Q8" else None)

    ask.checks_shape = True
    return ask


def make_shape_judge(service, ledger, render, sizes, use_pro=True):
    """梁端の番号付き図と、建具表・壁の二つの切り出しを元の型へ渡す。"""
    system = system_prompt("判断する役")

    def judge(request):
        origin = request.get("元の型", request["型"])
        page = request.get("頁番号") or (request.get("見せる図") or {}).get("頁")
        try:
            if origin == "Q9":
                overlays = [
                    {"番号": row["番号"], "色": colour, "線_紙pt": [row["線_紙pt"]]}
                    for row, colour in zip(request["端の候補"], ("赤", "青", "緑"))
                ]
                picture = q7_image(render(page), sizes[page], request["切り出し_紙pt"], overlays)
            elif origin == "Q14":
                clips = []
                for place in (request["見せる図"], request["壁の切り出し"]):
                    source = place["頁"]
                    clips.append(Image.open(io.BytesIO(q7_image(render(source), sizes[source], place["bbox_紙pt"], ()))))
                whole = Image.new("RGB", (sum(i.width for i in clips), max(i.height for i in clips)), "white")
                whole.paste(clips[0], (0, 0))
                whole.paste(clips[1], (clips[0].width, 0))
                picture = _png(whole)
            else:
                return {"失敗": "部材の形の問いの型が違う", "送信回数": 0}
        except (KeyError, TypeError, ValueError, OSError):
            return {"失敗": "切り出しを表示できない", "送信回数": 0}
        return recorded_request(ledger, service, request["型"], page, picture, system, request, use_pro, origin)

    judge.checks_shape = True
    return judge
