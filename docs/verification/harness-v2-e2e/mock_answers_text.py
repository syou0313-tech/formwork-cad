"""リストと注記の明記だけを型に移す、通し検証用の代役。"""

import json
import re
import unicodedata

from src.services.harness_v2 import ai_roles, s3_lists, s3_stage
from src.services.harness_v2.pipeline_ai import MockAnswers

_REASON = "開発用の代役が文字データを写した"
_INTEGER = r"(?:[0-9]{1,3}(?:\s*,\s*[0-9]{3})+|[0-9]+)"
_DIMENSION = re.compile(rf"({_INTEGER})(?:\s*[×X*]\s*({_INTEGER}))?\s*(?:MM)?")
_NOTE_KINDS = {
    label: kind for label, kind in s3_stage._NOTE_KIND.items()
    if kind in ai_roles.spec("Q6")["choices"]
}
_NOTE = re.compile(
    rf"(?:(?P<scope>[^、,。；;\n]+?)では[、,]\s*)?"
    rf"(?P<kind>{'|'.join(_NOTE_KINDS)})(?:の断面|の寸法|の厚さ)?は[、,]?\s*"
    rf"(?:{s3_stage._DEFAULT_LEAD})限り[、,]?\s*"
    r"(?P<value>[^、,。；;\n]+?)\s*(?:とする|による)[。]?"
)


def _cell_answer(shown):
    raw = shown.get("升目の文字") or ""
    text = unicodedata.normalize("NFKC", raw).strip().upper()
    match = _DIMENSION.fullmatch(text)
    if not match:
        return None
    heading = shown.get("列の見出し") or ""
    fields = [s3_lists._HEADINGS.get(s3_lists._norm(part)) for part in heading.split("／")]
    field = next((f for f in reversed(fields) if f in {"断面", "幅", "せい", "厚さ"}), None)
    dimensions = s3_lists._number(re.sub(r"\s*,\s*", "", text))
    if isinstance(dimensions, tuple) and field in {None, "断面"}:
        width, depth = dimensions
    elif type(dimensions) is int and field in {"幅", "せい", "厚さ"}:
        width = dimensions if field == "幅" else None
        depth = dimensions if field == "せい" else None
    else:
        return None
    return {"幅": width, "せい": depth, "見えた文字": raw, "根拠": _REASON}


def _note_answer(paragraph):
    defaults = []
    for sentence in re.findall(r"[^。\n]+。?", paragraph):
        sentence = sentence.strip()
        match = _NOTE.fullmatch(sentence)
        if not match:
            continue
        kind = _NOTE_KINDS[match["kind"]]
        value = match["value"].strip()
        dimensions = s3_stage._default_dimensions(value, kind)
        if not dimensions and s3_lists._symbol_tokens(value) != [s3_lists._norm(value)]:
            continue
        defaults.append({
            "部材": kind,
            "範囲": (match["scope"] or "").strip(),
            "符号": None if dimensions else value,
            "断面": value if dimensions else None,
            "原文": sentence,
        })
    return {"既定": defaults}


class DrawingTextAnswers:
    """リスト段の明記から返し、それ以外は従来の開発用の代役に任せる。"""

    def __init__(self, fallback: MockAnswers | None = None):
        self.fallback = MockAnswers() if fallback is None else fallback

    async def __call__(self, q, attempt, image, system, user, **kwargs):
        answer = None
        if q.stage == "S3":
            if q.base == "Q5":
                answer = _cell_answer(q.shown)
            elif q.base == "Q6":
                answer = _note_answer(q.shown.get("原文") or "")
        if answer is None:
            return await self.fallback(q, attempt, image, system, user, **kwargs)
        return {"success": True, "raw_response": json.dumps(answer, ensure_ascii=False), **answer}
