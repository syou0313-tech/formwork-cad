"""D14 の質問票から、送る画像と文字、答えの形を作る。"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from PIL import Image, ImageDraw

from . import ai_roles, q7_view, q8_view

TEXT_ONLY = {"Q12", "Q16"}
MARKED = {"Q7", "Q8", "Q9", "Q10", "Q15"}
IMAGE_COUNT = {"Q2": (1, 2), "Q14": (2, 2)}
MAX_NOTE_CHOICES = 2
LIST_ANSWERS = {"Q6": "既定", "Q12": "ありえない"}
Q2_THUMB = ai_roles.THUMB_LONG_SIDE
BOX = tuple[float, float, float, float]


@dataclass(frozen=True)
class Crop:
    page: int
    box_pt: BOX | None
    marks: tuple[BOX, ...] = ()


@dataclass(frozen=True)
class Question:
    qid: str
    number: str
    target: str
    drawing: str
    crops: tuple[Crop, ...] = ()
    reread_crops: tuple[Crop, ...] = ()
    shown: dict[str, Any] = field(default_factory=dict)
    checks: dict[str, Any] = field(default_factory=dict)
    reread_shown: dict[str, Any] | None = None
    literal: dict[str, str] = field(default_factory=dict)
    depends: tuple[str, ...] = ()
    origin: str | None = None
    previous: dict[str, Any] | None = None
    stage: str | None = None
    step: str | None = None
    mm_per_pt: float | None = None

    @property
    def base(self) -> str:
        if self.qid != "Q11":
            return self.qid
        if self.origin not in QUESTION_IDS - {"Q11"}:
            raise ValueError("読み直しには元の質問の型が必要です")
        return self.origin

    def for_reread(self, previous: dict[str, Any]) -> Question:
        changed = self.reread_crops
        if self.qid == "Q8" and self.checks.get("読み直しの範囲_紙pt"):
            changed = tuple(replace(c, box_pt=tuple(self.checks["読み直しの範囲_紙pt"])) for c in self.crops)
        return replace(
            self,
            qid="Q11",
            origin=self.qid,
            number=f"{self.number}-Q11",
            previous=previous,
            reread_crops=changed or tuple(wider(crop) for crop in self.crops),
        )


def wider(crop: Crop) -> Crop:
    if crop.box_pt is None:
        return crop
    x0, y0, x1, y1 = crop.box_pt
    margin = ai_roles.REREAD_CROP_MARGIN
    mx, my = (x1 - x0) * margin, (y1 - y0) * margin
    return replace(crop, box_pt=(x0 - mx, y0 - my, x1 + mx, y1 + my))


QUESTION_IDS = {f"Q{number}" for number in range(2, 17)}


def _schema_of(description, choices):
    if isinstance(description, dict):
        properties = {key: _schema_of(value, choices) for key, value in description.items()}
        return {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        }
    if isinstance(description, list):
        result = {"type": "array", "items": _schema_of(description[0], choices)}
        if len(description) == 2:
            result.update(minItems=2, maxItems=2)
        return result
    if description == "choice":
        return {"type": "string", "enum": choices}
    kind = (
        "integer"
        if description.startswith("int")
        else "boolean"
        if description.startswith("bool")
        else "string"
    )
    return {"type": [kind, "null"] if description.endswith("|null") else kind}


def answer_schema(qid: str, choices=None) -> dict[str, Any]:
    spec = ai_roles.spec(qid)
    shape = _schema_of(spec["answer"], spec["choices"])
    props = shape["properties"]
    if qid == "Q7":
        allowed = spec["choices"] if choices is None else choices
        props["答え"]["enum"] = allowed
        props["梁である候補"]["items"]["enum"] = [c for c in allowed if c in q7_view.LABELS]
    if qid == "Q9" and choices is not None:
        props["端"]["enum"] = choices
    if qid == "Q4":
        props["境"] = {
            "anyOf": [props["境"], {"type": "string", "enum": ["書かれていない", "不明"]}]
        }
    if qid == "Q13":
        props["決まり"]["minItems"] = 1
        props["決まり"]["items"]["properties"]["読み方の候補"]["maxItems"] = MAX_NOTE_CHOICES
    if qid == "Q14":
        props["読み方の候補"]["maxItems"] = MAX_NOTE_CHOICES
    return shape


def fits(value, shape):
    """送信先の構造化出力を使えない型も、同じ制約でローカル検査する。"""
    from ..anthropic_service import validate_response

    if "anyOf" in shape:
        return any(fits(value, choice) for choice in shape["anyOf"])
    if not validate_response(value, shape):
        return False
    if isinstance(value, list):
        return shape.get("minItems", 0) <= len(value) <= shape.get("maxItems", len(value)) and all(
            fits(item, shape["items"]) for item in value
        )
    if isinstance(value, dict):
        return all(fits(item, shape["properties"][key]) for key, item in value.items())
    return True


def _within_text(value, text):
    return isinstance(value, str) and bool(value) and isinstance(text, str) and value in text


def normalize_list_answer(qid, answer):
    """旧形式の空一覧を受け取る。旧形式の原文は試行の記録に残す。"""
    field = LIST_ANSWERS.get(qid)
    if field and answer == {field: [], "状態": "不明"}:
        return {field: []}
    return answer


def is_unknown(qid, answer):
    if qid == "Q5":
        return answer["幅"] is None and answer["せい"] is None
    if qid == "Q10":
        return all(answer[key] is None for key in ("天端", "下端", "せい"))
    if qid == "Q13":
        return all(row["種類"] == "不明" for row in answer["決まり"])
    keys = {
        "Q2": "役目",
        "Q3": "名前",
        "Q4": "境",
        "Q7": "答え",
        "Q8": "種類",
        "Q9": "端",
        "Q14": "種類",
        "Q15": "意味",
        "Q16": "階",
    }
    return answer.get(keys.get(qid)) == "不明"


def shape_problem(question: Question, answer, shape):
    if not fits(answer, shape):
        return "答えの欄または選択肢が型と違う"
    qid = question.base
    if qid in {"Q5", "Q10"} and any(
        answer[key] is not None and answer[key] <= 0 for key in ("幅", "せい") if key in answer
    ):
        return "寸法が正の整数でない"
    if qid == "Q7":
        return q7_view.answer_problem(answer)
    if qid == "Q8":
        return q8_view.answer_problem(answer, question.shown.get("周辺の文字", ()))
    unknown = is_unknown(qid, answer)
    for key, text in question.literal.items():
        value = answer.get(key)
        if unknown and value in ("", None) and qid != "Q14":
            continue
        if value is None and qid == "Q10" and answer["せい"] is not None:
            continue
        if value != text:
            return f"「{key}」が切り出しの文字と一字一句合わない"
    if qid == "Q16":
        if unknown and answer["言い回し"]:
            return "階が不明の時は言い回しを空にする"
        if not unknown and not _within_text(answer["言い回し"], question.shown.get("図名")):
            return "言い回しが図名の原文に無い"
    if qid in {"Q6", "Q13"}:
        for row in answer["既定" if qid == "Q6" else "決まり"]:
            if not _within_text(row["原文"], question.shown.get("原文")):
                return "原文が切り出しの文字と一字一句合わない"
            if row["範囲"] and not _within_text(row["範囲"], row["原文"]):
                return "範囲の字面が原文に無い"
    return None


def _crop(image: Image.Image, page_size, crop: Crop, qid, index, *, reread=False, floor_step=False):
    if crop.box_pt is None and crop.marks:
        raise ValueError("印を付ける切り出しには枠が必要です")
    sx, sy = image.width / page_size[0], image.height / page_size[1]

    def pixels(box):
        x0, y0, x1, y1 = box
        if not all(math.isfinite(value) for value in box) or x0 >= x1 or y0 >= y1:
            raise ValueError("切り出しまたは印の位置が不正です")
        return math.floor(x0 * sx), math.floor(y0 * sy), math.ceil(x1 * sx), math.ceil(y1 * sy)

    if crop.box_pt is None:
        part = image.convert("RGB")
    else:
        x0, y0, x1, y1 = pixels(crop.box_pt)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(image.width, x1), min(image.height, y1)
        if x1 <= x0 or y1 <= y0:
            raise ValueError("切り出しが頁の外です")
        part = image.crop((x0, y0, x1, y1)).convert("RGB")
        draw = ImageDraw.Draw(part)
        colors = ("red", "blue") if qid == "Q7" or floor_step else ("red",)
        for i, mark in enumerate(crop.marks):
            a, b, c, d = pixels(mark)
            box = (
                max(0, a - x0),
                max(0, b - y0),
                min(part.width - 1, c - x0),
                min(part.height - 1, d - y0),
            )
            if box[0] >= box[2] or box[1] >= box[3]:
                raise ValueError("候補の印が切り出しの外です")
            color = colors[i % len(colors)]
            draw.rectangle(box, outline=color, width=max(1, min(part.size) // 150))
            if qid == "Q9":
                draw.text(box[:2], str(i + 1), fill="white", stroke_width=2, stroke_fill=color)
    if reread and crop.box_pt is None and qid in {"Q2", "Q4"}:
        side = ai_roles.REREAD_THUMB_LONG_SIDE
    else:
        side = Q2_THUMB if qid == "Q2" and index == 0 else ai_roles.CROP_LONG_SIDE
    part.thumbnail((side, side), Image.Resampling.LANCZOS)
    return part


def make_image(question: Question, render: Callable | None, sizes: dict[int, tuple[float, float]]):
    qid = question.base
    floor_step = qid == "Q10" and question.step == "7-4"
    if qid in TEXT_ONLY:
        return None
    crops = question.reread_crops if question.qid == "Q11" else question.crops
    low, high = IMAGE_COUNT.get(qid, (1, 1))
    if not low <= len(crops) <= high or render is None:
        raise ValueError("この型で見せる図がそろわない")
    if qid in MARKED:
        count = len(crops[0].marks)
        if count == 0 or (floor_step and count != 2) or (qid == "Q7" and count > len(q7_view.LABELS)) or (qid == "Q9" and count > 3):
            raise ValueError("色または番号で示す箇所がそろわない")
    if qid not in {"Q2", "Q4"} and any(crop.box_pt is None for crop in crops):
        raise ValueError("問いに必要な箇所だけ切り出す範囲がそろわない")
    if qid == "Q7":
        layers = question.checks.get("線の対", ())
        letters = list(q7_view.LABELS[:len(layers)])
        if (list(question.shown.get("候補") or {}) != letters or
                question.checks.get("選択肢") != [*letters, *q7_view.OTHER] or
                [r.get("答え") for r in layers] != letters):
            raise ValueError("示す候補と線の印・選択肢が一致しない")
        crop = crops[0]
        return ai_roles._png(q7_view.marked_image(render, crop.page, crop.box_pt,
                                                  question.checks.get("対象_紙pt"), layers))
    if qid == "Q8":
        if not all(field in question.shown for field in q8_view.SHOWN_FIELDS):
            raise ValueError("支えの候補の実寸・リスト寸法・周辺の文字がそろわない")
        crop = crops[0]
        image = q8_view.framed_image(
            render, crop.page, sizes[crop.page], crop.box_pt, crop.marks, reread=question.qid == "Q11"
        )
        return ai_roles._png(image)
    parts = [
        _crop(render(crop.page), sizes[crop.page], crop, qid, i,
              reread=question.qid == "Q11", floor_step=floor_step)
        for i, crop in enumerate(crops)
    ]
    if len(parts) == 1:
        return ai_roles._png(parts[0])
    gap = 16
    sheet = Image.new(
        "RGB",
        (sum(part.width for part in parts) + gap, max(part.height for part in parts)),
        "white",
    )
    sheet.paste(parts[0], (0, 0))
    sheet.paste(parts[1], (parts[0].width + gap, 0))
    return ai_roles._png(sheet)


def prompts(question: Question) -> tuple[str, str]:
    qid = question.base
    spec = ai_roles.spec(qid)
    role = spec["role"]
    system = (
        ai_roles.system_prompt(role)
        if role != "読む役"
        else "\n\n".join(
            ai_roles._read(name) if name != "role_read.md" else ai_roles._role_head(name)
            for name in ("role_read.md", "common.md", "knowledge.md")
        )
    )
    shown = question.shown
    if question.qid == "Q11" and qid in TEXT_ONLY:
        shown = question.reread_shown or {}
    if qid == "Q10" and question.step == "7-4":
        user = ai_roles._read("Q10-floor.md")
    else:
        user = question.checks.get("書き写し") or spec["prompt"].format_map(shown)
    if question.checks.get("書き写し"):
        user += "\n" + ai_roles._read("Q5-transcription.md")
    if qid == "Q12":
        user = user.removeprefix("あなたは型枠の積算士です。")
    user += "\n見せる文字・線の情報\n" + json.dumps(shown, ensure_ascii=False, allow_nan=False)
    if question.literal:
        user += "\n切り出しの文字データ：" + json.dumps(
            question.literal, ensure_ascii=False, allow_nan=False
        )
    choices = question.checks.get("選択肢", spec["choices"])
    if isinstance(choices, list):
        user += "\n選択肢：" + "／".join(choices)
    if qid == "Q4":
        user += "\n「書かれていない」または「不明」の場合は「境」の欄にその文字を返します。"
    return system, user
