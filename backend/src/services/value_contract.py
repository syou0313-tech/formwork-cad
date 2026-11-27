"""値の契約: 計算に要る値を、裸の数でなく「値・状態・出どころ・候補・元・内訳」の組で持つ型と検査（2026-11-25・読取のハーネス 段 1 の (1)）。

状態は 5 つ（計画 第 3 節）
  stated  記載 … 図面・資料に書かれた値（資料・頁・文字・枠）
  derived 導出 … ほかの値から決まりで出した値（元の値への参照）
  answer  答え … 人の答え（誰が・いつ）
  default 既定 … 製品が置いた値。既定の名前が無ければ既定ではない（無言の既定を作らない）
  unknown 不明 … 値を持たない。理由を必ず持つ。0 は値であり、不明の代わりに使わない

AI の出力の型には頼らず、型・単位・範囲・枠・和の内訳をここで検査する。通らない答えは例外にも 0 にもせず、
「不明」＋候補（読んだ値は捨てない）にする。AI の自己申告の確信度は持たない（計画 第 4 節）。
`accept` の strict は新しい読みの入口（根拠の欠けた値は不明）、strict=False は契約より前の記録（値のまま、欠けを gaps に残す）。
"""
from __future__ import annotations

import math
from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

CONTRACT_VERSION = 1
# 取込の時に部材の properties へ置く鍵（services/import_value_contract.py が書く。画面からは書けない・消せない）
VALUE_CONTRACT_KEY = "value_contract"
STATES: tuple[tuple[str, str], ...] = (
    ("stated", "記載"), ("derived", "導出"), ("answer", "答え"), ("default", "既定"), ("unknown", "不明"),
)
STATE_LABELS = dict(STATES)
SUM_TOLERANCE = 0.0006       # 0.6mm。value_sources と同じ（取込の丸めより大きく、図面の寸法の刻みより小さい）
MAX_FIELD_NAME = 64
MAX_ITEMS = 128              # 候補・内訳・元の数の上限（field_readings と同じ）。超えた候補は dropped_candidates に数える

# 項目ごとの単位と、あり得る値の幅（m）。下限は含まない（寸法の 0 は「入っていない」）。
# 上限は部材の入力の上限の既定（api/members.py の "*"）と同じ。部材の種類ごとの上限は取込と入力の検査が別に見る
_LENGTHS = {"width": (0.0, 200.0), "depth": (0.0, 200.0), "length": (0.0, 200.0), "height": (0.0, 100.0)}
_LEVEL_LIMIT = 1000.0
FIELD_UNITS = {**{field: "m" for field in _LENGTHS}, "level": "m",
               "type": "text", "mark": "text", "grid_x": "text", "grid_y": "text", "from_grid": "text", "to_grid": "text"}


def _finite(value: Any) -> bool:
    """数（真偽値・文字・NaN・無限・float に入らない整数は数ではない）"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, validate_assignment=True)


class PageBox(_Strict):
    """位置の枠。切り出す前の頁の絶対の画素（page_px）。契約より前の記録は頁に対する割合（page_ratio）のまま受ける"""
    space: Literal["page_px", "page_ratio"] = "page_px"
    left: float
    top: float
    right: float
    bottom: float
    page_width: float | None = None
    page_height: float | None = None
    rotation: Literal[0, 90, 180, 270] = 0        # 読ませる時に回した角度（枠は回す前の頁の向き）

    @field_validator("left", "top", "right", "bottom", "page_width", "page_height", mode="before")
    @classmethod
    def _numbers(cls, value: Any) -> Any:
        if value is not None and not _finite(value):
            raise ValueError("枠の位置が数ではない")
        return value

    @model_validator(mode="after")
    def _inside(self) -> "PageBox":
        if self.space == "page_px":
            if not self.page_width or not self.page_height or self.page_width <= 0 or self.page_height <= 0:
                raise ValueError("枠の頁の大きさがありません")
            width, height = self.page_width, self.page_height
        else:
            if self.page_width is not None or self.page_height is not None:
                raise ValueError("割合の枠は頁の大きさを持たない")
            width = height = 1.0
        if not (0 <= self.left < self.right <= width and 0 <= self.top < self.bottom <= height):
            raise ValueError("枠が頁の外か、向きが逆です")
        return self


class ValueSource(_Strict):
    """値の出どころ 1 つ（資料・頁・図・枠・読んだ文字そのまま）"""
    drawing_id: str | None = None
    page: int | None = Field(default=None, ge=1, strict=True)
    figure_id: str | None = None
    box: PageBox | None = None
    text: str | None = Field(default=None, max_length=1024)

    @property
    def missing(self) -> list[str]:
        have = {"drawing_id": (self.drawing_id or "").strip(), "page": self.page, "box": self.box,
                "text": (self.text or "").strip()}
        return [key for key in ("drawing_id", "page", "box", "text") if not have[key]]


class Candidate(_Strict):
    """ほかの読みの候補（採用しなかった値も全部残す）"""
    value: Any
    source: ValueSource | None = None
    note: str | None = Field(default=None, max_length=1024)

    @field_validator("value")
    @classmethod
    def _kept(cls, value: Any) -> Any:
        if not (_finite(value) or isinstance(value, bool) or (isinstance(value, str) and value.strip())):
            raise ValueError("候補の値が数でも文字でもない")
        return value


class Part(_Strict):
    """和で書かれた値の内訳 1 つ（「150+600」の 150 と 600）"""
    value: float
    text: str | None = Field(default=None, max_length=1024)
    source: ValueSource | None = None

    @field_validator("value", mode="before")
    @classmethod
    def _number(cls, value: Any) -> Any:
        if not _finite(value):
            raise ValueError("内訳の値が数ではない")
        return value


class DerivedInput(_Strict):
    """導いた値の元 1 つ（名前と、値・文字・出どころのどれか）"""
    name: str = Field(min_length=1, max_length=256)
    value: Any = None
    text: str | None = Field(default=None, max_length=1024)
    source: ValueSource | None = None

    @field_validator("value")
    @classmethod
    def _value(cls, value: Any) -> Any:
        if value is not None and not (_finite(value) or isinstance(value, (bool, str))):
            raise ValueError("元の値が数でも文字でもない")
        return value


class ContractValue(_Strict):
    version: Literal[1] = CONTRACT_VERSION
    field: str = Field(min_length=1, max_length=MAX_FIELD_NAME)
    unit: Literal["m", "mm", "count", "boolean", "text"]
    state: Literal["stated", "derived", "answer", "default", "unknown"]
    value: Any = None
    source: ValueSource | None = None
    candidates: list[Candidate] = Field(default_factory=list, max_length=MAX_ITEMS)
    dropped_candidates: int = Field(default=0, ge=0)          # 形が違って残せなかった候補の数（黙って捨てない）
    derived_from: list[DerivedInput] = Field(default_factory=list, max_length=MAX_ITEMS)
    parts: list[Part] = Field(default_factory=list, max_length=MAX_ITEMS)
    reference: Literal["top", "bottom", "center"] | None = None     # 高さの時: 上端・下端・中心
    datum: str | None = None                                        # 高さの時: どの線から（階の床など）
    rule: str | None = None
    default_name: str | None = None
    answered_by: str | None = None
    answered_at: str | None = None
    reasons: list[str] = Field(default_factory=list)                # 不明の理由

    @model_validator(mode="after")
    def _consistent(self) -> "ContractValue":
        if FIELD_UNITS.get(self.field, self.unit) != self.unit:
            raise ValueError("項目と単位が合わない")
        if self.state == "unknown":
            if self.value is not None:
                raise ValueError("不明の値は持てない")
            if not any(reason.strip() for reason in self.reasons):
                raise ValueError("不明の理由がありません")
            return self
        if self.value is None:
            raise ValueError("値がありません")
        problem = value_problem(self.field, self.unit, self.value)
        if problem:
            raise ValueError(problem)
        if self.state == "default" and not (self.default_name or "").strip():
            raise ValueError("既定の名前がありません")
        if self.parts:
            try:
                apart = abs(math.fsum(part.value for part in self.parts) - self.value)
            except (OverflowError, TypeError):        # 和が数の幅を超える・値が文字
                apart = math.inf
            if not apart < SUM_TOLERANCE:
                raise ValueError("内訳の和が合わない")
        return self

    @property
    def known(self) -> bool:
        return self.state != "unknown"

    @property
    def gaps(self) -> list[str]:
        """状態に要る根拠のうち、欠けている物"""
        found: list[str] = []
        if self.state == "stated":
            found = (self.source or ValueSource()).missing
        elif self.state == "derived":
            found = [] if self.derived_from else ["derived_from"]
        elif self.state == "answer":
            found = [key for key in ("answered_by", "answered_at") if not (getattr(self, key) or "").strip()]
        if self.field == "level" and self.known:
            found = found + [key for key in ("reference", "datum") if not (getattr(self, key) or "").strip()]
        return found


def value_problem(field: str, unit: str, value: Any) -> str | None:
    """値の型と範囲（通れば None）"""
    if unit == "text":
        return None if isinstance(value, str) and value.strip() else "値が文字ではない"
    if unit == "boolean":
        return None if isinstance(value, bool) else "値が真偽ではない"
    if not _finite(value):
        return "値が数ではない"
    if unit == "count" and (value < 0 or value != int(value)):
        return "数が 0 以上の整数ではない"
    if field in _LENGTHS:
        low, high = _LENGTHS[field]
        if not low < value <= high:
            return f"値が {low:g} より大きく {high:g} 以下ではない（m）"
    if field == "level" and abs(value) > _LEVEL_LIMIT:
        return f"高さが ±{_LEVEL_LIMIT:g} の外（m）"
    return None


def unknown(field: str, *reasons: str, unit: str | None = None, **more: Any) -> ContractValue:
    """不明の値（理由は必須）"""
    return ContractValue(field=field, unit=unit or FIELD_UNITS.get(field, "m"), state="unknown", reasons=list(reasons), **more)


def _messages(error: ValidationError) -> list[str]:
    found = []
    for item in error.errors(include_url=False, include_input=False):
        place = ".".join(str(part) for part in item["loc"])
        if item["type"] == "value_error":
            found.append(str(item["ctx"]["error"]))
        else:
            found.append(f"形の違う答え: {place or '全体'}")
    return list(dict.fromkeys(found))


def _each(kind: type[BaseModel], items: Any) -> tuple[list[BaseModel], int]:
    """1 つずつ検査して、通った物と、通らなかった数"""
    if items is None:
        return [], 0
    if not isinstance(items, (list, tuple)):
        return [], 1
    kept, dropped = [], max(0, len(items) - MAX_ITEMS)
    for item in items[:MAX_ITEMS]:
        try:
            kept.append(kind.model_validate(item))
        except ValidationError:
            dropped += 1
    return kept, dropped


def readable_source(raw: Any) -> ValueSource | None:
    """読める所だけの出どころ（枠が壊れていても、読んだ文字と頁は残す）"""
    if isinstance(raw, ValueSource):
        return raw
    if not isinstance(raw, Mapping):
        return None
    kept: dict[str, Any] = {}
    for key in ValueSource.model_fields:
        try:
            ValueSource.model_validate({key: raw.get(key)})
        except ValidationError:
            continue
        kept[key] = raw.get(key)
    return ValueSource.model_validate(kept)


def accept(payload: Mapping[str, Any], *, strict: bool = True) -> ContractValue:
    """値 1 つを契約として受ける。通らない答え・根拠の欠けた答え（strict）は、捨てずに「不明」＋候補にする。

    呼び出し側の誤り（項目の名前が無い・長すぎる）だけは例外にする。
    """
    field = payload.get("field")
    if not isinstance(field, str) or not field.strip() or len(field) > MAX_FIELD_NAME:
        raise ValueError("項目の名前がないか、長すぎます")
    candidates, dropped = _each(Candidate, payload.get("candidates"))
    before = payload.get("dropped_candidates")
    dropped += before if isinstance(before, int) and not isinstance(before, bool) and before > 0 else 0
    try:
        found = ContractValue.model_validate({**payload, "candidates": candidates, "dropped_candidates": dropped})
    except ValidationError as error:
        reasons = _messages(error)
    else:
        if not found.known or not strict or not found.gaps:
            return found
        reasons = ["根拠が欠けている: " + "・".join(found.gaps)]

    given = payload.get("reasons")
    stated = [item for item in given if isinstance(item, str) and item.strip()] if isinstance(given, (list, tuple)) else []
    reasons = list(dict.fromkeys([*stated, *reasons]))
    source = readable_source(payload.get("source"))
    parts, broken_parts = _each(Part, payload.get("parts"))
    inputs, broken_inputs = _each(DerivedInput, payload.get("derived_from"))
    if broken_parts or broken_inputs:
        reasons.append(f"形の違う内訳・元 {broken_parts + broken_inputs} 件")
    try:
        first = Candidate(value=payload.get("value"), source=source, note="採用しなかった答え: " + " ／ ".join(reasons)[:900])
    except ValidationError:
        pass                     # 値が無い・数でも文字でもない（理由には出ている）
    else:
        room = MAX_ITEMS - 1     # 候補が上限いっぱいの時に落ちる分も数える
        dropped += max(0, len(candidates) - room)
        candidates = [first, *candidates[:room]]
    units = ("m", "mm", "count", "boolean", "text")
    unit = FIELD_UNITS.get(field) or (payload.get("unit") if payload.get("unit") in units else "m")
    return ContractValue(field=field, unit=unit, state="unknown", reasons=reasons, source=source,
                         candidates=candidates, dropped_candidates=dropped, parts=parts, derived_from=inputs)
