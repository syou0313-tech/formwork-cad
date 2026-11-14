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

from dataclasses import replace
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
# 問いの本文は 3 行（何が起きているか／今どう数えているか・量／答えると何が起きるか）で、最後に基準の条文を添える。
# 言葉の説明（「最下階の柱（一番下の階の柱）」「基礎柱（基礎梁の高さの中の柱）」）は 1 つの問いの中で 1 回だけ
# （2026-11-14 壁打ち: 画面の文の直し）。行の区切りは改行の文字。画面は行を分けて出し、帳票の 1 行の文は続けて書く
_CITE = "（基準 第4編第1章第2節(2)）"
_RECALC = "答えると要再計算になり、答えを外すと元に戻ります"
# 選択肢の量は柱の分。その高さの基礎梁は、柱に当たる面と柱の位置の体積が逆に増減する（答えで基礎柱を外すと、基礎梁の
# 柱に当たる小口が戻るなど）ので、合計の変わりは柱の量より小さいか同じ（合成の案件: 「基礎柱は数えない」で柱 −7.0㎡・
# 基礎梁の小口 +3.0㎡）。量を合計の変わりと読まれないように、問いの中で 1 回言う
_COLUMN_ONLY = "選択肢の量は柱の分で、その高さの基礎梁は柱に当たる面が逆に増減するので、合計の変わりはこれ以下です。"


def _area(value: float) -> str:
    """本文と選択肢の面積（小数 1 桁。見出しの「約」の範囲より細かく書く）。0 でない小さな量を「0.0」にしない"""
    return f"{value:,.2f}" if 0 < abs(value) < 0.05 else f"{value:,.1f}"


def _volume(value: float) -> str:
    return f"{value:,.3f}" if 0 < abs(value) < 0.005 else f"{value:,.2f}"


def answer_changes_quantities(key: str) -> bool:
    """答えが柱の下端（数量）を変える問いか（鍵は lowest_column:<種類>:<階>）。答えの入口（要再計算の印）と画面の知らせが
    同じ決まりを使う（2026-11-14 レビュー: 2 か所に書くとずれる）"""
    return key.startswith(KEY_PREFIX) and key[len(KEY_PREFIX):].split(":", 1)[0] in QUANTITY_KINDS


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


# 高さ 0 の柱（未計算の候補）。load_placement は高さ 1.5mm 以下の柱の上端を下端にそろえる。立体を作らない（幅・奥行き・
# 高さが 0 より大きい部材だけ）ので、今はどこにも数えていない。問いは出すが、「今は…数えています」の量と選択肢の量には
# 入れない（2026-11-14: 写しの 3e5a24a9 で、数えていない柱を「計 11.1㎡ 数えています」と書いていた）
ZERO_HEIGHT_M = 0.0015
IDLE_NOTE = "柱の高さが 0 なので、今は数量に入っていません（未計算の候補）"


def _has_height(column: PlacementMember) -> bool:
    return column.z1 - column.z0 > ZERO_HEIGHT_M


def _idle_sentence(idle: int, all_idle: bool, then: str) -> str:
    """高さ 0 の柱の文（今どう数えているかの行に足す）。then は高さを入れた後に何が起きるか"""
    if not idle:
        return ""
    if all_idle:
        return f"柱の高さが 0（未計算の候補）なので、今はどこにも数えていません。高さを入れると、{then}。"
    return f"うち高さが 0 の柱 {idle} 本（未計算の候補）は、今はどこにも数えていません（上の量に入れていない）。"


def _lines(items, describe) -> tuple[str, ...]:
    lines = [describe(column, decision, question) + ("（高さ 0・未計算の候補）" if not _has_height(column) else "")
             for column, decision, question in items]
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
        # 量は高さのある柱だけで数える（高さ 0 の柱は今どこにも数えていない・答えても再計算で変わらない）
        counted = [item for item in items if _has_height(item[0])]
        idle = count - len(counted)
        all_idle = not counted
        if source == "mixed_tops":
            high = _sum(counted, "area_m2")
            extra = _sum(counted, "lowest_extra_m2")
            extra_m3 = round(sum(float(q.get("lowest_extra_m3") or 0) for _c, _d, q in counted), 3)
            less = _sum(counted, "floor_less_m2")
            # 基準どおりの設定では、基礎柱が基礎まで続くので、どの天端を選んでも柱の立体が同じ（分け方だけ変わる）
            same = extra < 0.005
            details = _lines(items, lambda c, d, q: f"{c.name}: 基礎梁の天端 " + "・".join(_level(t) for t in q["tops"])
                             + f"（既定 {_level(q['tops'][-1])} まで延ばす・一番低い天端なら "
                             + (f"+{q.get('lowest_extra_m2')}㎡）" if float(q.get("lowest_extra_m2") or 0) > 0
                                else "合計は同じ）"))
            evidence = "\n".join((
                "最下階の柱（一番下の階の柱）は基礎梁の上面から数えますが、この柱のまわりの基礎梁は天端が 2 通り以上あります。",
                _idle_sentence(idle, True, "一番高い天端まで延ばして数えます（既定）") if all_idle else
                f"今は一番高い天端まで延ばしています（延ばした分 柱 計 {_area(high)}㎡）。"
                + ("その下の基礎柱（基礎梁の高さの中の柱）が基礎まで続くので、どの天端を選んでも柱の立体は同じで、"
                   "型枠の合計は変わりません。" if same else
                   f"一番低い天端まで延ばすと、柱が +{_area(extra)}㎡・+{_volume(extra_m3)}m³ 増えます。")
                + _idle_sentence(idle, False, ""),
                f"答えはこの階の、天端が 2 通り以上の柱すべてに当てます。{_RECALC}。"
                + ("" if all_idle else f"「階の床から」は柱 −{_area(less)}㎡ です。{_COLUMN_ONLY}") + _CITE))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"柱のまわりの基礎梁の天端が 2 通り以上の柱 {count} 本（{floor}）",
                location=location, evidence=evidence,
                low_m2=0.0, high_m2=extra, handling="ask",
                question="どの天端まで柱を数えますか（この階の、天端が 2 通り以上の柱すべてに当てます）",
                options=(Option("highest", "一番高い天端まで（既定・基準の文に一番近い）", resolves=True),
                         Option("lowest", "一番低い天端まで延ばす" if all_idle else
                                "一番低い天端まで延ばす（合計は同じ）" if same else
                                f"一番低い天端まで延ばす（柱 +{_area(extra)}㎡）", resolves=True),
                         Option("floor", "延ばさない・階の床から" if all_idle else
                                f"延ばさない・階の床から（柱 −{_area(less)}㎡）", resolves=True)),
                recommended="highest", details=details, fingerprint=group["fingerprint"],
                # 見込みの欄: 合計が同じなら文。見込みの範囲が 0 と書かれる小さな増え（0.05㎡ 未満）も、「不足は無し」と
                # 本文の「+0.03㎡」が食い違わないように文にする（2026-11-14 レビュー）
                amount_note=(IDLE_NOTE if all_idle else
                             f"どの天端を選んでも型枠の合計は変わりません（階の床からにすると柱 −{_area(less)}㎡）"
                             if same else
                             f"一番低い天端まで延ばすと柱 +{_area(extra)}㎡（階の床からにすると柱 −{_area(less)}㎡）"
                             if extra < 0.05 else None)))
        elif source == "foundation_above":
            shorten = _sum(counted, "shorten_m2")
            shorten_m3 = round(sum(float(q.get("shorten_m3") or 0) for _c, _d, q in counted), 3)
            details = _lines(items, lambda c, d, q: f"{c.name}: 柱の下端 {_level(d.original_bottom)}"
                             + (f"・基礎の天端 {_level(q['shorten_to'])}（短くすると 柱 −{q.get('shorten_m2')}㎡）"
                                if q.get("shorten_to") is not None else ""))
            evidence = "\n".join((
                "最下階の柱（一番下の階の柱）は基礎梁の上面から数えますが、この柱は下端が基礎梁・独立基礎の天端より下にあり、"
                "基礎の高さに入り込んでいます。",
                _idle_sentence(idle, True, "今の高さのまま（短くしないで）数えます") if all_idle else
                f"今は柱を短くしないで、今の高さで数えています（短くすると外れる分 柱 計 {_area(shorten)}㎡・"
                f"{_volume(shorten_m3)}m³）。" + _idle_sentence(idle, False, ""),
                f"答えはこの階の、この種類の柱すべてに当てます。{_RECALC}。" + ("" if all_idle else _COLUMN_ONLY) + _CITE))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"基礎の天端が柱の下端より上の柱 {count} 本（{floor}）",
                location=location, evidence=evidence,
                low_m2=None, high_m2=None, handling="ask",
                question="基礎梁の上面まで柱を短くしますか",
                options=(Option("keep", "短くしない（今のまま・今の高さで数える）", resolves=True),
                         Option("shorten", "基礎梁の上面まで短くする" if all_idle else
                                f"基礎梁の上面まで短くする（柱 −{_area(shorten)}㎡）", resolves=True)),
                recommended="keep", details=details, fingerprint=group["fingerprint"],
                # 数えすぎの側（決め 2）: 短くすると外れる柱の側面（基礎梁は柱の位置の分が戻るので、合計の減りはこれ以下）
                over_low_m2=0.0, over_high_m2=shorten or None,
                over_note="柱が基礎の高さに入り込んでいる分（短くすると外れる柱の側面）",
                amount_note=IDLE_NOTE if all_idle else None))
        elif source == "no_foundation":
            area = _sum(counted, "area_m2")
            volume = round(sum(float(q.get("volume_m3") or 0) for _c, _d, q in counted), 3)
            details = _lines(items, lambda c, d, q: f"{c.name}: 基礎柱 {_level(d.foundation_column.bottom)}〜"
                                                     f"{_level(d.foundation_column.top)}（側面 {q.get('area_m2')}㎡）")
            evidence = "\n".join((
                "基礎柱（基礎梁の高さの中の柱）は、基準では独立基礎の上面から基礎梁の上面までですが、この柱の下の基礎"
                "（独立基礎・杭の頭の基礎）が入力にありません。",
                _idle_sentence(idle, True, "基礎柱は柱に接する基礎梁の一番低い下端まで数えます（基礎があれば基礎の上面まで）")
                if all_idle else
                f"今は柱に接する基礎梁の一番低い下端まで数えています（基礎柱 計 {_area(area)}㎡・{_volume(volume)}m³）。"
                "基礎があれば、基礎柱は基礎の上面までになり、この量は減ります。" + _idle_sentence(idle, False, ""),
                f"答えはこの階の、基礎が入力に無い柱すべてに当てます。{_RECALC}（数量が変わるのは「基礎柱は数えない」だけ）。"
                + ("" if all_idle else _COLUMN_ONLY) + _CITE))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"基礎（独立基礎・杭の頭の基礎）が入力に無い柱 {count} 本（{floor}）",
                location=location, evidence=evidence,
                low_m2=None, high_m2=None, handling="ask",
                question="この柱の下に基礎（独立基礎・杭の頭の基礎）はありますか",
                options=(Option("keep", "基礎は無い（今のまま・基礎梁の下端まで数える）", resolves=True),
                         Option("add_footing", "基礎がある（独立基礎の部材を足す → 基礎柱は基礎の上面までになります）",
                                resolves=False),
                         Option("no_foundation_column", "基礎柱は数えない" if all_idle else
                                f"基礎柱は数えない（柱 −{_area(area)}㎡・−{_volume(volume)}m³）", resolves=True)),
                recommended="keep", details=details, fingerprint=group["fingerprint"],
                over_low_m2=0.0, over_high_m2=area or None, over_note="基礎柱の側面（基礎の上面が高ければ減る）",
                amount_note=IDLE_NOTE if all_idle else None))
        elif source == "far_foundation":
            area = _sum(counted, "area_m2")
            volume = round(sum(float(q.get("volume_m3") or 0) for _c, _d, q in counted), 3)
            floors_between = sorted({name for _c, _d, q in items for name in q.get("floors") or []})
            longer = [c.name for c, _d, q in items
                      if q.get("story_m") is None or float(q.get("length_m") or 0) > float(q["story_m"])]
            details = _lines(items, lambda c, d, q: (
                f"{c.name}: 下の基礎 {'・'.join(q.get('foundations') or [])}（天端 {_level(q['top'])}）・"
                f"挟まる階 {'・'.join(q.get('floors') or []) or '—'}・延ばす長さ {q.get('length_m')}m"
                + (f"（柱の高さ {q['story_m']}m）" if q.get("story_m") else "")
                + f"・延ばすと +{q.get('area_m2')}㎡・+{q.get('volume_m3')}m³"))
            evidence = "\n".join((
                f"柱の下に基礎（基礎梁・独立基礎・底盤）がありますが、間に柱のある階（{'・'.join(floors_between)}）が"
                "挟まるので延ばしていません。",
                (_idle_sentence(idle, True, "答えるまで延ばさずに数えます") if all_idle else
                 "今は延ばさずに数えています。間の階に柱が無い所（一部だけの地下など）なら、基礎まで延ばすのが基準どおりです"
                 f"（延ばすと 柱 計 +{_area(area)}㎡・+{_volume(volume)}m³）。" + _idle_sentence(idle, False, ""))
                + (f"延ばす長さが柱の高さ（ほぼ階高）を超える柱があります（{'・'.join(longer[:4])}）。" if longer else ""),
                "推奨は付けません（答えた時だけ延ばします）。答えはこの階の、下に離れた基礎がある柱すべてに当てます。"
                f"{_RECALC}。" + ("" if all_idle else _COLUMN_ONLY) + _CITE))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"下に離れた基礎がある柱 {count} 本（{floor}）",
                location=location, evidence=evidence,
                low_m2=0.0, high_m2=area or None, handling="ask",
                question="下の基礎まで柱を延ばしますか（この階の、下に離れた基礎がある柱すべてに当てます）",
                options=(Option("keep", "延ばさない（今のまま・間の階に支える柱や梁がある）", resolves=True),
                         Option("extend", "下の基礎まで延ばす（間の階に柱が無い所）" if all_idle else
                                f"下の基礎まで延ばす（間の階に柱が無い所・柱 +{_area(area)}㎡）", resolves=True),
                         Option("add_members", "下の階の柱・梁を足す（読み落とし）", resolves=False)),
                recommended=None, details=details, fingerprint=group["fingerprint"],
                concrete_under_m3=volume or None, amount_note=IDLE_NOTE if all_idle else None))
        elif source == "base_candidate":
            area = _sum(counted, "area_m2")
            volume = round(sum(float(q.get("volume_m3") or 0) for _c, _d, q in counted), 3)
            slabs = sorted({name for _c, _d, q in items for name in q.get("slabs") or []})
            details = _lines(items, lambda c, d, q: f"{c.name}: 下の底盤の候補 {'・'.join(q.get('slabs') or [])}"
                                                     f"（底盤と答えると +{q.get('area_m2')}㎡）")
            evidence = "\n".join((
                f"柱の下に、底盤（基礎の床・耐圧スラブ）かどうか答えていない床板（{'・'.join(slabs[:4])}）があります。",
                "今は柱を延ばしていません（底盤でなければ、このままで合っています）。" + _idle_sentence(idle, False, "")
                if not all_idle else _idle_sentence(idle, True, "底盤と答えた後なら底盤の天端から数えます"),
                "積算準備の「底盤の可能性がある床板」で底盤と答えると、柱は底盤の天端から数えます"
                + (f"（柱 +{_area(area)}㎡・+{_volume(volume)}m³）。" if area > 0 else "。" if all_idle else
                   "（柱の下端が床板の天端と同じなので、柱の量は変わりません）。")
                + f"この問いへの答えは数量を変えません。{_CITE}"))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"未回答の底盤の候補の上の柱 {count} 本（{floor}）",
                location=location, evidence=evidence,
                low_m2=0.0, high_m2=area, handling="ask",
                question="柱の下の床板は底盤ですか（積算準備の「底盤の可能性がある床板」で答えます）",
                options=(Option("answer_slab", "底盤の候補に答える（積算準備" + (f"・底盤なら柱 +{_area(area)}㎡）"
                                                                         if area > 0 else "）"), resolves=False),
                         Option("keep", "底盤ではない（今のまま・柱はこのまま）", resolves=True)),
                recommended="answer_slab", details=details, fingerprint=group["fingerprint"],
                concrete_under_m3=volume,
                amount_note=(IDLE_NOTE if all_idle else None if area > 0 else
                             "底盤と答えても柱の量は変わりません（柱の下端が床板の天端と同じ）")))
        elif source == "beam_below":
            area = _sum(counted, "area_m2")
            volume = round(sum(float(q.get("volume_m3") or 0) for _c, _d, q in counted), 3)
            beams = sorted({name for _c, _d, q in items for name in q.get("beams") or []})
            details = _lines(items, lambda c, d, q: f"{c.name}: 下の梁 {'・'.join(q.get('beams') or [])}"
                                                     + (f"（基礎梁なら +{q.get('area_m2')}㎡）" if q.get("area_m2") else
                                                        "（柱の量は変わらない）"))
            evidence = "\n".join((
                f"一番低い階の柱の下に、基礎梁ではない梁（{'・'.join(beams[:4])}）だけがあります。基礎梁が大梁・小梁として"
                "読まれている恐れがあります。",
                "今は柱を延ばしていません。" + _idle_sentence(idle, False, "") if not all_idle else
                _idle_sentence(idle, True, "基礎梁に直した後なら基礎梁の上面から数えます"),
                "梁の種類を基礎梁に直すと、最下階の柱（一番下の階の柱）として基礎梁の上面から数え、その下の基礎柱"
                "（基礎梁の高さの中の柱）も数えます"
                + (f"（延びる分 柱 +{_area(area)}㎡。基礎柱の量は直した後の計算で決まります）。" if area > 0 else
                   "（基礎柱の量は直した後の計算で決まります）。")
                + f"この問いへの答えは数量を変えません。{_CITE}"))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"一番低い階で、下が大梁・小梁の柱 {count} 本（{floor}）",
                location=location, evidence=evidence,
                low_m2=0.0, high_m2=area or None, handling="ask",
                question="この柱の下の梁は基礎梁ですか（基礎梁なら、部材の種類を基礎梁に直します）",
                options=(Option("fix_type", "基礎梁に直す（部材の種類を直す → 基礎柱も数えます）", resolves=False),
                         Option("keep", "基礎梁ではない（今のまま）", resolves=True)),
                recommended="keep" if not area else "fix_type", details=details, fingerprint=group["fingerprint"],
                concrete_under_m3=volume or None, amount_note=IDLE_NOTE if all_idle else None))
        else:   # peers（何も接しない・床板だけの上）
            known = [q for _c, _d, q in counted if q.get("area_high_m2") is not None]
            low = round(sum(q["area_low_m2"] for q in known), 2) if known else None
            high = round(sum(q["area_high_m2"] for q in known), 2) if known else None
            details = _lines(items, lambda c, d, q: f"{c.name}: {q.get('text')}")
            evidence = "\n".join((
                "柱の下に、柱・基礎梁・独立基礎・底盤・梁のどれも接していません（床板だけの上の柱を含む）。",
                _idle_sentence(idle, True, "柱は階の床から数えます") if all_idle else
                "今は柱を延ばさずに、階の床から数えています。"
                + ("量は、同じ階のほかの柱の延びた高さの幅から見込んでいます。" if known else
                   "同じ階に延ばした柱が無いので、量は分かりません。") + _idle_sentence(idle, False, ""),
                f"基礎梁・基礎の部材を足すと、柱はその上面まで延びます。この問いへの答えは数量を変えません。{_CITE}"))
            found.append(Suspicion(
                key=key, kind=KIND, title=f"下に基礎梁・基礎が接していない柱 {count} 本（{floor}）",
                location=location, evidence=evidence,
                low_m2=low, high_m2=high, handling="ask",
                question="この柱の下の基礎・基礎梁は入力にありますか",
                options=(Option("add_members", "基礎梁・基礎の部材を足す（柱が延びます）", resolves=False),
                         Option("keep", "このまま（今のまま・柱は階の床から）", resolves=True)),
                recommended="add_members", details=details, fingerprint=group["fingerprint"],
                amount_note=IDLE_NOTE if all_idle else None))
    # 答えると数量が変わる問いの印は、答えの入口と同じ決まり（answer_changes_quantities）から付ける
    return [replace(item, changes_quantities=answer_changes_quantities(item.key)) for item in found]


def lowest_column_check(groups: Mapping[str, dict[str, Any]], column_count: int) -> dict:
    """確かめた項目（柱の数と問いの数）"""
    base = dict(watch=KIND, label="最下階の柱・基礎柱", target="柱の置かれ方")
    if not column_count:
        return dict(base, result="skipped", detail="柱が無い")
    if not groups:
        return dict(base, result="ok", detail=f"柱 {column_count} 本の置かれ方が決まった（聞く柱は無い）")
    asked = sum(len(group["items"]) for group in groups.values())
    return dict(base, result="suspect", detail=f"柱 {column_count} 本のうち {asked} 本を {len(groups)} 件の問いで聞く")
