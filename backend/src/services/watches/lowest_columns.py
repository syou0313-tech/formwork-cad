"""見張り「最下階の柱・基礎柱」（2026-11-14・翔さんの承認・壁打ちの決め 15:1x〜16:5x）。

柱の置かれ方の決め（services/lowest_column.py）で、決まらない柱・人に確かめたい柱を「階 × 種類」ごとに 1 つの問いにまとめる。
- 天端が 2 通り（mixed_tops）・基礎の天端が柱の下端より上（foundation_above）・基礎が入力に無い（no_foundation）・
  下に離れた基礎（far_foundation・間に柱のある階が挟まる基礎。推奨は付けない）は、
  答えが数量を変える（答えはその階のその種類の柱すべてに効く）。答えの保存は見張りの答えの入口（監査つき・外せる）で、
  変えた時に要再計算の印を立てる（api/watch.py）。計算は answered_choices で答えを柱ごとの答えに直して読む。
- 未回答の底盤の候補（base_candidate）・一番低い階で梁の上や下（beam_below）・何も接しない／上の階で床板だけの上（peers）は、答えで数量は
  変わらない（底盤の候補に答える・梁の種類を直す・部材を足すと、決め方に当たって延びる）。
見張りは数量の列を書き換えない。問いの鍵と指紋は、答えを当てる前の決め（choices なし）から作る（答えで鍵が動かない）。
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from src.services.lowest_column import (
    CHOICE_FAR,
    CHOICE_FLOOR,
    CHOICE_HIGHEST,
    CHOICE_LOWEST,
    CHOICE_NO_FOUNDATION_COLUMN,
    CHOICE_SHORTEN,
    ColumnDecision,
    PlacementMember,
)

from .core import SETTING_ANSWERS, Option, Suspicion, fingerprint_of

KIND = "lowest_columns"
KEY_PREFIX = "lowest_column:"
MAX_LISTED = 8

# 種類 → 柱の決めの取り出し方（問いの元の量・柱ごとの文）
_SOURCES = ("mixed_tops", "foundation_above", "no_foundation", "far_foundation", "base_candidate", "beam_below",
            "peers")
# 答え → 柱ごとの答え（計算が読む）。ここに無い答えは数量を変えない
_ANSWER_CHOICES = {
    "mixed_tops": {"highest": CHOICE_HIGHEST, "lowest": CHOICE_LOWEST, "floor": CHOICE_FLOOR},
    "foundation_above": {"keep": None, "shorten": CHOICE_SHORTEN},
    "no_foundation": {"keep": None, "no_foundation_column": CHOICE_NO_FOUNDATION_COLUMN},
    "far_foundation": {"keep": None, "extend": CHOICE_FAR},
}
QUANTITY_KINDS = frozenset(_ANSWER_CHOICES)
# 答えで数量が変わる問いの文の終わり（見落としの疑いの欄の冒頭の「答えは面積を変えません」の例外を問いの中で言う）
_RECALC = "この問いの答えは数量を変えます（答えると要再計算になり、答えを外すと元に戻ります）"


def _source_of(question: dict) -> str | None:
    kind = question.get("kind")
    return kind if kind in _SOURCES else None


def group_columns(decisions: Mapping[str, ColumnDecision], members: Iterable[PlacementMember]
                  ) -> dict[str, dict[str, Any]]:
    """問いの鍵 → {"source", "floor", "items": [(柱, 決め, 問い)], "fingerprint"}（答えを当てる前の決めから作る）"""
    by_id = {m.id: m for m in members}
    groups: dict[str, dict[str, Any]] = {}
    for member_id, decision in sorted(decisions.items()):
        column = by_id.get(member_id)
        if column is None:
            continue
        questions = []
        if decision.question and _source_of(decision.question):
            questions.append(decision.question)
        foundation = decision.foundation_column
        if foundation is not None and foundation.question and _source_of(foundation.question):
            questions.append(foundation.question)
        for question in questions:
            source = _source_of(question)
            key = f"{KEY_PREFIX}{source}:{column.floor_name}"
            group = groups.setdefault(key, {"source": source, "floor": column.floor_name, "items": []})
            group["items"].append((column, decision, question))
    for key, group in groups.items():
        group["fingerprint"] = fingerprint_of([key, [
            (column.id, round(decision.original_bottom, 4), round(decision.bottom, 4),
             None if decision.foundation_column is None else round(decision.foundation_column.bottom, 4),
             question.get("tops"), question.get("top"))
            for column, decision, question in group["items"]]])
    return groups


def answered_choices(groups: Mapping[str, dict[str, Any]], settings: dict | None) -> dict[str, set[str]]:
    """見張りの答え（今の指紋と同じ物だけ）を、柱ごとの答え（組み合わせ）に直す。古い答え（部材が変わった後）は当てない。
    1 本の柱が 2 つの問いに入る時（天端が 2 通りで基礎も無い）は、両方の答えを持つ"""
    answers = (settings or {}).get(SETTING_ANSWERS) or {}
    if not isinstance(answers, dict):
        return {}
    choices: dict[str, set[str]] = {}
    for key, group in groups.items():
        mapping = _ANSWER_CHOICES.get(group["source"])
        saved = answers.get(key)
        if not mapping or not isinstance(saved, dict) or saved.get("fingerprint") != group["fingerprint"]:
            continue
        choice = mapping.get(saved.get("answer"))
        if choice is None:
            continue
        for column, _decision, _question in group["items"]:
            choices.setdefault(column.id, set()).add(choice)
    return choices


def _sum(items, field: str) -> float:
    return round(sum(float(question.get(field) or 0.0) for _c, _d, question in items), 2)


def _lines(items, describe) -> tuple[str, ...]:
    lines = [describe(column, decision, question) for column, decision, question in items]
    return tuple(lines[:MAX_LISTED] + ([f"ほか {len(lines) - MAX_LISTED} 本"] if len(lines) > MAX_LISTED else []))


def _level(value: float) -> str:
    return f"{value:+.3f}m"


def lowest_column_suspicions(groups: Mapping[str, dict[str, Any]]) -> list[Suspicion]:
    """問いの一覧（階 × 種類ごとに 1 つ）"""
    found = []
    for key, group in sorted(groups.items()):
        source, floor, items = group["source"], group["floor"], group["items"]
        count = len(items)
        location = {"floors": [floor]}
        if source == "mixed_tops":
            high = _sum(items, "area_m2")
            extra = _sum(items, "lowest_extra_m2")
            extra_m3 = round(sum(float(q.get("lowest_extra_m3") or 0) for _c, _d, q in items), 3)
            less = _sum(items, "floor_less_m2")
            change = (f"「一番低い天端まで」と答えると +{extra}㎡・+{extra_m3}m³" if extra > 0 else
                      "「一番低い天端まで」と答えても型枠の合計は変わりません（基礎柱が基礎梁の下端まであるので、"
                      "最下階の柱と基礎柱の分け方だけが変わる）")
            details = _lines(items, lambda c, d, q: f"{c.name}: 基礎梁の天端 " + "・".join(_level(t) for t in q["tops"])
                             + f"（既定 {_level(q['tops'][-1])} まで延ばす・一番低い天端なら "
                             + (f"+{q.get('lowest_extra_m2')}㎡）" if float(q.get("lowest_extra_m2") or 0) > 0
                                else "合計は同じ）"))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"柱のまわりの基礎梁の天端が 2 通り以上の柱 {count} 本（{floor}）",
                location=location,
                evidence=(f"最下階の柱（一番下の階の柱）は基礎梁上面から数えます（基準 第4編第1章第2節(2)）。柱のまわりの"
                          f"基礎梁の天端が違うので、既定は一番高い天端まで延ばしています（延ばした分 計 {high}㎡）。"
                          f"{change}。「延ばさない」と答えると −{less}㎡。{_RECALC}"),
                low_m2=0.0, high_m2=extra, handling="ask",
                question="どの天端まで柱を数えますか（この階の、天端が 2 通り以上の柱すべてに当てます）",
                options=(Option("highest", "一番高い天端まで（既定・基準の文に一番近い）", resolves=True),
                         Option("lowest", "一番低い天端まで延ばす", resolves=True),
                         Option("floor", "延ばさない（階の床から）", resolves=True)),
                recommended="highest", details=details, fingerprint=group["fingerprint"]))
        elif source == "foundation_above":
            details = _lines(items, lambda c, d, q: f"{c.name}: 柱の下端 {_level(d.original_bottom)}")
            found.append(Suspicion(
                key=key, kind=KIND, title=f"基礎の天端が柱の下端より上の柱 {count} 本（{floor}）",
                location=location,
                evidence=f"基礎梁・独立基礎の天端が柱の下端より上にあります。柱は短くしないで、今の高さで数えています。{_RECALC}",
                low_m2=None, high_m2=None, handling="ask",
                question="基礎梁の上面まで柱を短くしますか",
                options=(Option("keep", "短くしない（今の高さで数える）", resolves=True),
                         Option("shorten", "基礎梁の上面まで短くする", resolves=True)),
                recommended="keep", details=details, fingerprint=group["fingerprint"],
                over_low_m2=0.0, over_high_m2=None, over_note="柱が基礎の高さに入り込んでいる分"))
        elif source == "no_foundation":
            area, volume = _sum(items, "area_m2"), round(sum(float(q.get("volume_m3") or 0) for _c, _d, q in items), 3)
            details = _lines(items, lambda c, d, q: f"{c.name}: 基礎柱 {_level(d.foundation_column.bottom)}〜"
                                                     f"{_level(d.foundation_column.top)}（側面 {q.get('area_m2')}㎡）")
            found.append(Suspicion(
                key=key, kind=KIND, title=f"基礎（独立基礎・杭の頭の基礎）が入力に無い柱 {count} 本（{floor}）",
                location=location,
                evidence=(f"基礎柱（基準「独立基礎上面から基礎梁上面まで」）を、基礎の部材が無いので柱に接する基礎梁の"
                          f"一番低い下端まで数えています（側面の総量 計 {area}㎡・{volume}m³）。基礎があれば、"
                          f"基礎柱の下端は基礎の上面になります（量は基礎の高さで変わる）。{_RECALC}"),
                low_m2=None, high_m2=None, handling="ask",
                question="この柱の下に基礎（独立基礎・杭の頭の基礎）はありますか",
                options=(Option("keep", "基礎は無い（基礎梁の下端まで数える）", resolves=True),
                         Option("add_footing", "基礎がある（独立基礎の部材を足す）", resolves=False),
                         Option("no_foundation_column", "基礎柱は数えない", resolves=True)),
                recommended="keep", details=details, fingerprint=group["fingerprint"],
                over_low_m2=0.0, over_high_m2=area, over_note="基礎柱の側面（基礎の上面が高ければ減る）"))
        elif source == "far_foundation":
            area = _sum(items, "area_m2")
            volume = round(sum(float(q.get("volume_m3") or 0) for _c, _d, q in items), 3)
            floors_between = sorted({name for _c, _d, q in items for name in q.get("floors") or []})
            longer = [c.name for c, _d, q in items
                      if q.get("story_m") is None or float(q.get("length_m") or 0) > float(q["story_m"])]
            details = _lines(items, lambda c, d, q: (
                f"{c.name}: 下の基礎 {'・'.join(q.get('foundations') or [])}（天端 {_level(q['top'])}）・"
                f"挟まる階 {'・'.join(q.get('floors') or []) or '—'}・延ばす長さ {q.get('length_m')}m"
                + (f"（柱の高さ {q['story_m']}m）" if q.get("story_m") else "")
                + f"・延ばすと +{q.get('area_m2')}㎡・+{q.get('volume_m3')}m³"))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"下に離れた基礎がある柱 {count} 本（{floor}）",
                location=location,
                evidence=(f"柱の下に基礎（基礎梁・独立基礎・底盤）がありますが、間に柱のある階（{'・'.join(floors_between)}）が"
                          f"挟まるので延ばしていません。間の階に柱が無い所（一部だけの地下など）なら、基礎まで延ばすのが基準"
                          f"どおりです（延ばすと 計 +{area}㎡・+{volume}m³）。"
                          + (f"延ばす長さが柱の高さ（ほぼ階高）を超える柱があります（{'・'.join(longer[:4])}）。"
                             if longer else "")
                          + f"推奨は付けません（答えた時だけ延ばします）。{_RECALC}"),
                low_m2=0.0, high_m2=area or None, handling="ask",
                question="下の基礎まで柱を延ばしますか（この階の、下に離れた基礎がある柱すべてに当てます）",
                options=(Option("keep", "延ばさない（今のまま・間の階に支える柱や梁がある）", resolves=True),
                         Option("extend", "下の基礎まで延ばす（間の階に柱が無い所）", resolves=True),
                         Option("add_members", "下の階の柱・梁を足す（読み落とし）", resolves=False)),
                recommended=None, details=details, fingerprint=group["fingerprint"],
                concrete_under_m3=volume or None))
        elif source == "base_candidate":
            area = _sum(items, "area_m2")
            volume = round(sum(float(q.get("volume_m3") or 0) for _c, _d, q in items), 3)
            slabs = sorted({name for _c, _d, q in items for name in q.get("slabs") or []})
            details = _lines(items, lambda c, d, q: f"{c.name}: 下の底盤の候補 {'・'.join(q.get('slabs') or [])}"
                                                     f"（底盤と答えると +{q.get('area_m2')}㎡）")
            found.append(Suspicion(
                key=key, kind=KIND, title=f"未回答の底盤の候補の上の柱 {count} 本（{floor}）",
                location=location,
                evidence=(f"柱の下に、底盤かどうか答えていない床板（{'・'.join(slabs[:4])}）があります。柱は延ばしていません。"
                          f"底盤と答えると、柱は底盤の天端から数えます"),
                low_m2=0.0, high_m2=area, handling="ask",
                question="柱の下の床板は底盤ですか（積算準備の「底盤の可能性がある床板」で答えます）",
                options=(Option("answer_slab", "底盤の候補に答える（積算準備）", resolves=False),
                         Option("keep", "底盤ではない（柱はこのまま）", resolves=True)),
                recommended="answer_slab", details=details, fingerprint=group["fingerprint"],
                concrete_under_m3=volume))
        elif source == "beam_below":
            area = _sum(items, "area_m2")
            volume = round(sum(float(q.get("volume_m3") or 0) for _c, _d, q in items), 3)
            beams = sorted({name for _c, _d, q in items for name in q.get("beams") or []})
            details = _lines(items, lambda c, d, q: f"{c.name}: 下の梁 {'・'.join(q.get('beams') or [])}"
                                                     + (f"（基礎梁なら +{q.get('area_m2')}㎡）" if q.get("area_m2") else
                                                        "（柱の量は変わらない）"))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"一番低い階で、下が大梁・小梁の柱 {count} 本（{floor}）",
                location=location,
                evidence=(f"一番低い階の柱の下に、基礎梁ではない梁（{'・'.join(beams[:4])}）だけがあります。"
                          f"基礎梁が大梁・小梁として読まれている恐れがあります。柱は延ばしていません"),
                low_m2=0.0, high_m2=area or None, handling="ask",
                question="この柱の下の梁は基礎梁ですか（基礎梁なら、部材の種類を基礎梁に直します）",
                options=(Option("fix_type", "基礎梁に直す（部材の種類を直す）", resolves=False),
                         Option("keep", "基礎梁ではない（このまま）", resolves=True)),
                recommended="keep" if not area else "fix_type", details=details, fingerprint=group["fingerprint"],
                concrete_under_m3=volume or None))
        else:   # peers（何も接しない・床板だけの上）
            known = [q for _c, _d, q in items if q.get("area_high_m2") is not None]
            low = round(sum(q["area_low_m2"] for q in known), 2) if known else None
            high = round(sum(q["area_high_m2"] for q in known), 2) if known else None
            details = _lines(items, lambda c, d, q: f"{c.name}: {q.get('text')}")
            found.append(Suspicion(
                key=key, kind=KIND, title=f"下に基礎梁・基礎が接していない柱 {count} 本（{floor}）",
                location=location,
                evidence=("柱の下に、柱・基礎梁・独立基礎・底盤・梁のどれも接していません（床板だけの上の柱を含む）。"
                          "柱は延ばしていません。"
                          + ("量は同じ階のほかの柱の延びた高さの幅から見込んでいます" if known else
                             "同じ階に延ばした柱が無いので、量は分かりません")),
                low_m2=low, high_m2=high, handling="ask",
                question="この柱の下の基礎・基礎梁は入力にありますか",
                options=(Option("add_members", "基礎梁・基礎の部材を足す", resolves=False),
                         Option("keep", "このまま（柱は階の床から）", resolves=True)),
                recommended="add_members", details=details, fingerprint=group["fingerprint"]))
    return found


def lowest_column_check(groups: Mapping[str, dict[str, Any]], column_count: int) -> dict:
    """確かめた項目（柱の数と問いの数）"""
    base = dict(watch=KIND, label="最下階の柱・基礎柱", target="柱の置かれ方")
    if not column_count:
        return dict(base, result="skipped", detail="柱が無い")
    if not groups:
        return dict(base, result="ok", detail=f"柱 {column_count} 本の置かれ方が決まった（聞く柱は無い）")
    asked = sum(len(group["items"]) for group in groups.values())
    return dict(base, result="suspect", detail=f"柱 {column_count} 本のうち {asked} 本を {len(groups)} 件の問いで聞く")
