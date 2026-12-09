"""登録前後に原図を手元だけで確認し、この読取で使える資料と頁の行き先を示す。"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.drawing_text_reading import _lines, _tokens, page_title
from src.services.reading.figures import figure_kind
from src.services.watches.drawing_words import document_words

# 資料単位の扱い。見積・数量表の値を図面で得た部材数量にしない。
WORKFLOWS = {
    "structural": ("structural", "member", True),
    "architectural": ("architectural", "member", True),
    "mechanical": ("mechanical", "member", True),
    "specification": ("specification", "verbatim", False),
    "finish_schedule": ("finish", "verbatim", False),
    "clarification": ("clarification", "conflict", False),
    "estimate": (None, "comparison_only", False),
    "quantity_schedule": (None, "comparison_only", False),
    "photograph": (None, "local_text", False),
    "other": (None, "local_text", False),
    "unknown": (None, "local_text", False),
}
KIND_LABELS = {
    "structural": "構造図", "architectural": "意匠図", "mechanical": "設備図", "specification": "仕様書",
    "finish_schedule": "仕上表", "clarification": "質疑回答", "estimate": "内訳書・見積", "quantity_schedule": "数量表",
    "photograph": "写真", "other": "その他", "unknown": "不明",
}
_NAMES = (
    ("clarification", r"質疑(?:応答|回答)(?:書|表)?"),
    ("quantity_schedule", r"数量(?:集計)?表"),
    ("estimate", r"内訳書|見積(?:書|明細)"),
    ("finish_schedule", r"仕上げ?表"),
    ("specification", r"仕様書|特記事項"),
    ("mechanical", r"設備図|(?:空調|給排水|衛生|電気)設備|配管(?:図|経路)"),
    ("architectural", r"意匠(?:図|平面図|立面図|断面図)|建具表|矩計図"),
    ("structural", r"構造図|構造(?:平面|断面|詳細)図|部材符号表|基礎(?:伏図|詳細図)"),
    ("photograph", r"写真"),
)
# 頁の役割・日本語名と、対応する行き先。
_DESTINATIONS = {
    "plan": ("伏図", "member_layout", "部材配置"), "section": ("断面図", "section_reader", "断面の読取"),
    "detail": ("詳細図", "detail_reader", "詳細の読取"), "elevation": ("軸組・立面図", "elevation_reader", "軸組・立面の読取"),
    "schedule": ("符号表", "member_schedule", "部材表"), "column_key": ("柱符号図", "column_key", "柱符号"),
    "specification": ("仕様書", "verbatim", "原文確認"), "legend": ("凡例", "legend", "凡例の確認"),
    "architectural": ("意匠図", "architectural_review", "意匠の確認"), "mechanical": ("設備図", "mechanical_review", "設備の確認"),
    "finish_schedule": ("仕上表", "verbatim", "原文確認"), "clarification": ("質疑回答", "conflict_review", "相違点の確認"),
    "estimate": ("内訳書・見積", "comparison", "数量の比較"), "quantity_schedule": ("数量表", "comparison", "数量の比較"),
    "other": ("その他", "human_review", "人が確認"),
}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def _material(text: str) -> str | None:
    for kind, pattern in _NAMES:
        if re.search(pattern, text):
            return kind
    return "structural" if figure_kind(text) in {"plan", "column_key", "schedule"} else None


def _role(title: str) -> str:
    material = _material(title)
    if material in {"architectural", "mechanical", "specification", "finish_schedule", "clarification", "estimate", "quantity_schedule"}:
        return material
    if title.endswith("符号表"):
        return "schedule"
    kind = figure_kind(title)
    return kind if kind in _DESTINATIONS else "other"


def _title(words: list[dict[str, Any]]) -> str:
    framed = page_title(words)
    if framed:
        return _normalize(framed)
    # 図名欄のない頁は単独の見出し、または認識できる上部の見出しを使う。
    # 複数の図の題が並ぶ頁では先頭の図を頁全体の種類だと決めない。
    tokens = _tokens(words)
    lines = [_normalize(line) for line in _lines(tokens)]
    if len(lines) == 1 and len(lines[0]) <= 100:
        return lines[0]
    headers = [_normalize(line) for line in _lines([token for token in tokens if token[2] <= .25])]
    headings = {line for line in headers if len(line) <= 60 and (_material(line) or _role(line) != "other")}
    return headings.pop() if len(headings) == 1 else ""


def plan_from_words(filename: str, words: dict[int, list[dict]], page_count: int, *,
                    material_kind: str | None = None, allow_ai: bool | None = None) -> dict:
    if material_kind is not None and material_kind not in WORKFLOWS:
        raise ValueError("資料の種類を選び直してください")
    pages = []
    suggestions = {}
    for page in range(1, page_count + 1):
        title = _title(words.get(page) or [])
        role = _role(title)
        reason = (f"図名「{title}」" if role != "other" else
                  f"図名「{title}」から頁の役割を特定できません" if title else "確認できる図名がありません")
        role_label, destination, destination_label = _DESTINATIONS[role]
        pages.append({"page": page, "title": title or None, "role": role,
                      "role_label": role_label, "destination": destination, "destination_label": destination_label, "reason": reason})
        suggestion = _material(title)
        if suggestion:
            suggestions[page] = suggestion
    named = _material(_normalize(Path(filename).stem))
    kinds = set(suggestions.values())
    recommended = named or (next(iter(kinds)) if len(kinds) == 1 else "unknown")
    selected = material_kind or recommended
    questions = [{"page": page, "suggested_kind": kind, "reason": f"選んだ資料種別と{page}頁の図名が一致しません"}
                 for page, kind in suggestions.items() if kind != selected]
    question_set, evidence, figures = WORKFLOWS[selected]
    send = question_set is not None and allow_ai is not False
    return {"recommended_kind": recommended, "recommended_kind_label": KIND_LABELS[recommended], "material_kind": selected, "allow_ai": send,
            "available_kinds": list(WORKFLOWS), "pages": pages, "questions": questions,
            "workflow": {"send_to_ai": send, "classify_pages": figures, "detect_figures": figures,
                         "question_set": question_set, "evidence_use": evidence}}


def prepare_registration(filename: str, content: bytes, *, material_kind: str | None = None, allow_ai: bool | None = None) -> dict:
    """原本から実際の頁数を検証し、文字層のない頁も台帳に残す。"""
    page_count = DrawingPreprocessService.page_count(content)
    words = document_words(content, page_count)
    return plan_from_words(filename, words, page_count, material_kind=material_kind, allow_ai=allow_ai)
