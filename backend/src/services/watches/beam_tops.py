"""梁の天端の見張り（2026-11-13・括弧つきの梁）。

伏図の注記の天端の決まり（「基礎梁天端は、SGL-250とする」「【 】付き符号の梁天端は、SGL-500とする」
「梁天端は cb150a:2SL-450」「1FL = SGL+150」）と、頁の括弧つきの梁の符号の位置（図面の文字の手がかり drawing_words の
版 2）から、頁ごとに梁の部材の天端を確かめる。部材は、取込が残した符号の文字の位置で、括弧つきの符号と 1 本ずつ
突き合わせる（同じ符号が括弧つきと括弧なしの両方で使われる図面がある）。

- 決まりで天端が決まる梁（括弧つき・名指しの符号・括弧の無い既定）は、部材の天端と比べ、違う部材を「直す」の候補にして
  聞く。直すのは人の答え（見張りの「直す」→ 部材の更新の決まった道。取り消せる。watches/fixes.py と api/watch.py）
- 決まらない梁は聞く: 括弧の決まりが数値でない（水勾配による）・注記に無い・基準が図面から解けない・スラブ基準・
  部材に符号の文字の位置が無い。読めなかった天端の注記があり、その頁に既定の高さのままの梁がある時も聞く
- 黙って既定の高さにしない（2026-11-13 壁打ちの合格の条件）。人が高さを入れ直した部材は、決まらない側では聞かない
見張りは数量の列を書き換えない。AI を使わない。図面の文字を読んでいない図面・文字の無い頁は確かめた項目に出す。
2026-11-13 岐阜薬科大学: 基礎伏図の括弧つきの梁 57 か所（【 】SGL-500・＜ ＞SGL-10・≪ ≫SGL-200）と、2 階伏図の
【 】2FL-500 の梁が、既定（基礎の床・2FL-10）の高さで入っていた。
"""
from __future__ import annotations

import math
import unicodedata
from typing import Any

from .core import Option, Suspicion, fingerprint_of
from .drawing_set import normalize_floor

KIND = "beam_tops"
CONVENTION = 17   # 描き方の知識の番号（括弧が別の語に入る・天端の注記の基準が FL 以外）
LABEL = "梁の天端"
BEAM_TYPES = ("GIR", "BEM", "FGB")
TYPE_LABELS = {"GIR": "大梁", "BEM": "小梁", "FGB": "基礎梁"}
MATCH_DISTANCE = 0.003     # 部材の符号の文字の位置と、括弧つきの符号の位置の差の上限（頁に対する割合）
TOP_TOLERANCE_M = 0.001    # 天端が注記どおりとみなす差（m）
MAX_LISTED = 8


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(float(value)) else None


def _mm(value_m: float) -> str:
    """0.25 → 「+250」・-0.5 → 「-500」（注記と同じ書き方）"""
    mm = round(value_m * 1000)
    return f"{'+' if mm > 0 else '-' if mm < 0 else '±'}{abs(mm):,}"


def _datum_text(datum: str, offset_m: float) -> str:
    return f"{datum}{_mm(offset_m)}"


def _symbols_text(counts: dict[str, int]) -> str:
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    text = "・".join(f"{symbol} {count} 本" for symbol, count in items[:MAX_LISTED])
    return text + (f" ほか {len(items) - MAX_LISTED} 種類" if len(items) > MAX_LISTED else "")


def _reading(member: dict) -> dict:
    raw = member.get("beam_reading")
    return raw if isinstance(raw, dict) else {}


def _text_kind(member: dict) -> str | None:
    """取込が括弧つきとして読んだ符号（1 語の「<b80>」・つないだ「【FG4B】」）の括弧の種類。頁の記録に無くても使う"""
    from src.services.drawing_text_reading import label_brackets

    label = _reading(member).get("label")
    text = label.get("text") if isinstance(label, dict) else None
    return label_brackets(str(text), (0.0, 0.0, 0.0, 0.0), []) if text else None


def _text_value(member: dict) -> str | None:
    """取込が残した符号の文字の、符号の後ろの丸括弧の数（「B1(-100)」の "-100"・描き方の知識 39）。無ければ None"""
    from src.services.drawing_text_reading import split_top_value

    label = _reading(member).get("label")
    text = label.get("text") if isinstance(label, dict) else None
    return split_top_value(str(text))[1] if text else None


def _value_rule(value: str, notes: dict) -> tuple[str, dict | None, str | None]:
    """符号の後ろの数の梁の天端の決まり（注記「( )内の値は、2FLからの梁天端を示す」の基準＋数）。
    基準の注記が無ければ決めない（括弧の無い既定を当てない・聞く）"""
    from src.services.drawing_text_reading import top_value_m

    group = f"( )内の値 {value} 付き"
    rule = notes.get("value")
    if not isinstance(rule, dict) or not rule.get("datum"):
        return group, None, "( )内の値の基準が注記に無い"
    return group, {"datum": rule["datum"], "offset_m": top_value_m(value),
                   "text": f"{rule.get('text')}（{value}）"}, None


def _label_at(member: dict) -> tuple[float, float] | None:
    label = _reading(member).get("label")
    if not isinstance(label, dict):
        return None
    x, y = _number(label.get("x")), _number(label.get("y"))
    return (x, y) if x is not None and y is not None else None


def _top_rel(member: dict) -> float | None:
    """階の床からの天端（m）。中心の高さ＋高さの半分"""
    pos_z, height = _number(member.get("pos_z")), _number(member.get("height"))
    if pos_z is None or height is None or height <= 0:
        return None
    return round(pos_z + height / 2, 4)


def _part(reading: dict, key: str) -> dict:
    value = reading.get(key)
    return value if isinstance(value, dict) else {}


def _at_default(member: dict, top_rel: float) -> bool:
    """取込が既定の高さ（level.assumed）を入れ、天端がその既定のまま（人が高さを変えていない）"""
    reading = _reading(member)
    unresolved = reading.get("unresolved")
    if not isinstance(unresolved, list) or "level.assumed" not in unresolved:
        return False
    level = _part(reading, "level")
    value = _number(level.get("value_m"))
    return level.get("reference", "top") == "top" and value is not None and abs(top_rel - value) <= TOP_TOLERANCE_M


def _human_set(member: dict) -> bool:
    """人が読取確認で、取込の読んだ高さと違う天端を入れた（決まらない側では聞かない）"""
    reading = _reading(member)
    chosen = _number(_part(reading, "review").get("level_value_m"))
    read = _number(_part(reading, "level").get("value_m"))
    return chosen is not None and (read is None or abs(chosen - read) > TOP_TOLERANCE_M)


def _relations(record: dict, page_entry: dict) -> list[dict]:
    """その頁の注記の関係（「1FL = SGL+150」）の後に、同じ図面のほかの頁の関係を足す（頁の物を先に使う）"""
    own = list((page_entry.get("top_notes") or {}).get("relations") or [])
    others = [relation for entry in (record.get("pages") or {}).values() if entry is not page_entry
              for relation in ((entry.get("top_notes") or {}).get("relations") or [])]
    return own + others


def _rule_for(member_type: str, symbol: str, kind: str | None, notes: dict) -> tuple[str, dict | None, str | None]:
    """部材の天端の決まり → (どの決まりか, 数値の決まり, 決まらない理由)。

    名指しの符号の決まりがいちばん強い。括弧つきの梁は括弧の決まりだけを使う（括弧の無い既定を当てない）。
    """
    for rule in notes.get("symbols") or []:
        if rule.get("symbol") == symbol:
            return f"名指し {symbol}", rule, None
    if kind is not None:
        rule = (notes.get("brackets") or {}).get(kind)
        if rule:
            return f"{kind}付き", rule, None
        for slab in notes.get("slab") or []:
            if slab.get("bracket") == kind:
                return f"{kind}付き", {"slab_ref": slab.get("ref"), "text": slab.get("text")}, None
        text = (notes.get("bracket_texts") or {}).get(kind)
        if text:
            return f"{kind}付き", None, f"数値で書かれていない（{text}）"
        return f"{kind}付き", None, "括弧の天端の決まりが注記に無い"
    from src.services.drawing_text_reading import SUBJECT_TYPES

    matches = [rule for rule in notes.get("default") or [] if member_type in SUBJECT_TYPES.get(rule.get("subject"), ())]
    values = {(rule.get("datum"), rule.get("offset_m")) for rule in matches}
    if len(values) == 1:
        return "既定", matches[0], None
    if len(values) > 1:
        return "既定", None, "同じ種類の梁に天端の決まりが 2 通り以上ある（" + "／".join(r.get("text", "") for r in matches[:2]) + "）"
    for slab in notes.get("slab") or []:
        if slab.get("bracket") is None and member_type in SUBJECT_TYPES.get(slab.get("subject"), ()):
            return "既定", {"slab_ref": slab.get("ref"), "text": slab.get("text")}, None
    return "既定", None, None


SLAB_TYPES = ("SLB", "SLA", "DOM")


class _SlabIndex:
    """部材の番号 → 外形と、階ごとの床板の升目（梁ごとに全部の部材をなめない）"""

    def __init__(self, boxes: list):
        from .slab_tops import _cells

        self.cells = _cells
        self.by_id = {b.id: b for b in boxes}
        self.grid: dict[tuple[str, tuple[int, int]], list] = {}
        for box in boxes:
            if box.type in SLAB_TYPES:
                for cell in _cells(box):
                    self.grid.setdefault((box.floor_id, cell), []).append(box)

    def near(self, beam) -> list:
        seen: dict[str, Any] = {}
        for cell in self.cells(beam):
            for slab in self.grid.get((beam.floor_id, cell), ()):
                seen.setdefault(slab.id, slab)
        return list(seen.values())


def _slab_level(member: dict, ref: str | None, index: _SlabIndex | None) -> tuple[float | None, str | None]:
    """「小梁天端 = スラブ下端」のスラブ基準の決まり（2026-11-13・1 階の床の段）: 梁の上に重なるか、梁の面で接する
    同じ階の床板の下端（ref が「下端」）か天端の絶対の高さ。1 通りに決まらない時は (None, 聞く理由)。
    接し方は「梁と床板の上下」・凡例と同じ（梁の長い向きに 0.1m 以上・平面で 2mm の中）"""
    from .slab_legend import _plan_near

    if index is None:
        return None, f"スラブの{ref}による（床板の高さと比べられない）"
    beam = index.by_id.get(str(member.get("id")))
    if beam is None:
        return None, f"スラブの{ref}による（梁の外形が無い）"
    values = set()
    for slab in index.near(beam):
        if _plan_near(slab, beam):
            values.add(round(slab.z0 if ref == "下端" else slab.z1, 3))
    if not values:
        return None, f"スラブの{ref}による（上に床板が無い。床板を足すと決まる）"
    if len(values) > 1:
        return None, f"スラブの{ref}による（まわりの床板の{ref}が {len(values)} 通り）"
    return next(iter(values)), None


def beam_tops(drawings: list[dict], records: dict[str, dict], members: list[dict], floors: list[dict],
              unread: list[dict] | None = None, boxes: list | None = None) -> tuple[list[Suspicion], list[dict]]:
    """梁の天端の疑い（直す・聞く）と、確かめた項目の一覧。

    boxes（部材の外接の箱）を渡すと、「直す」で床板を受けなくなる梁があるかを見て、その数を出し推奨を外す
    （床板も下がる図面では、梁だけを直すと床板の底と梁の側面を数えすぎる。反省の台帳 12・壁打ちの決め 2026-11-13）
    """
    from src.services.drawing_text_reading import datum_elevation

    suspicions: list[Suspicion] = []
    checks: list[dict] = []
    floor_by_id = {str(f["id"]): f for f in floors}
    elevations = {normalize_floor(f.get("name")): float(f.get("elevation") or 0.0) for f in floors}
    names = {str(d["id"]): str(d.get("filename") or "図面") for d in drawings}

    by_page: dict[tuple[str, int], list[dict]] = {}
    for member in members:
        if member.get("type") in BEAM_TYPES and member.get("source_drawing_id") and isinstance(member.get("source_page"), int):
            by_page.setdefault((str(member["source_drawing_id"]), int(member["source_page"])), []).append(member)
    if not by_page:
        checks.append(dict(watch=KIND, label=LABEL, target="梁", result="skipped",
                           detail="図面の頁の記録がある梁が無い（手で入れた梁は注記と比べない）"))
        return suspicions, checks

    slab_index: _SlabIndex | None = None   # スラブ基準の決まりがある時だけ作る
    unread_ids = {str(d["id"]) for d in unread or []}
    unchecked_pages = sorted({key for key in by_page if key[0] in unread_ids or key[0] not in records})
    for drawing_id in sorted({key[0] for key in unchecked_pages}):
        pages = [page for d, page in unchecked_pages if d == drawing_id]
        count = sum(len(by_page[(drawing_id, page)]) for page in pages)
        checks.append(dict(watch=KIND, label=LABEL, target=f"{names.get(drawing_id, '図面')} の {len(pages)} 頁",
                           result="skipped",
                           detail=f"図面の文字をまだ読んでいない（梁 {count} 本の天端を注記と比べていない。"
                                  "「図面の文字を読む」で読めます）"))

    for (drawing_id, page), page_members in sorted(by_page.items()):
        record = records.get(drawing_id)
        if record is None:
            continue
        target = f"{names.get(drawing_id, '図面')} の {page} 頁"
        if page in (record.get("unreadable") or []):
            checks.append(dict(watch=KIND, label=LABEL, target=target, result="skipped",
                               detail=f"文字の無い頁（画像の図面）。梁 {len(page_members)} 本の天端の注記と括弧を読めない（取れない範囲）"))
            continue
        entry = (record.get("pages") or {}).get(str(page)) or {}
        if entry.get("title"):
            target += f"（{entry['title']}）"
        notes = entry.get("top_notes") or {}
        labels = [item for item in entry.get("brackets") or [] if isinstance(item, list) and len(item) == 4]
        relations = _relations(record, entry)
        used = [False] * len(labels)
        fixes: list[dict] = []
        asks: list[dict] = []
        kept = 0                      # 人が入れた天端が注記と違う梁（直す候補にしない）
        omitted = int(entry.get("brackets_omitted") or 0)
        bracketed = {label_symbol for _k, label_symbol, _x, _y in labels}
        named = {str(rule.get("symbol")) for rule in notes.get("symbols") or []}
        for member in sorted(page_members, key=lambda m: str(m.get("id"))):
            top_rel = _top_rel(member)
            floor = floor_by_id.get(str(member.get("floor_id")))
            if top_rel is None or floor is None:
                continue
            symbol = _norm(member.get("name"))
            own = float(floor.get("elevation") or 0.0)
            at = _label_at(member)
            kind = _text_kind(member)
            if at is not None:
                best = None
                for index, (label_kind, label_symbol, x, y) in enumerate(labels):
                    if label_symbol != symbol:
                        continue
                    distance = math.hypot(float(x) - at[0], float(y) - at[1])
                    if distance <= MATCH_DISTANCE and (best is None or distance < best[0]):
                        best = (distance, index, label_kind)
                if best is not None:
                    kind = best[2]
                    used[best[1]] = True
            value = _text_value(member)
            if value is None and kind is None and symbol not in named:
                # 括弧つきかを決められない梁は、括弧の無い既定の決まりで直さない（聞く）
                unknown = None
                if at is None and symbol in bracketed:
                    unknown = ("位置の無い部材", "部材に符号の文字の位置が無い（従来の読み方）ので、括弧つきかを決められない")
                elif omitted:
                    unknown = ("記録の上限", "括弧つきの符号が多く、頁の記録に入りきらなかった")
                if unknown is not None:
                    if not _human_set(member):
                        asks.append({"member": member, "group": unknown[0], "reason": unknown[1], "top_rel": top_rel})
                    continue
            if value is not None:
                group, rule, reason = _value_rule(value, notes)
            else:
                group, rule, reason = _rule_for(str(member.get("type")), symbol, kind, notes)
            # 括弧つき・数つき・名指しの梁は、注記と符号がその梁だけの天端を決めている（決まらなければ聞く）
            explicit = kind is not None or value is not None or group.startswith("名指し")
            if rule is not None and "slab_ref" in rule:
                if slab_index is None and boxes is not None:
                    slab_index = _SlabIndex(boxes)
                expected_abs, reason = _slab_level(member, rule.get("slab_ref"), slab_index)
                rule = None
                if expected_abs is not None:
                    if abs(round(own + top_rel, 4) - expected_abs) > TOP_TOLERANCE_M:
                        if _human_set(member):
                            kept += 1
                        else:
                            fixes.append({"member": member, "group": group, "datum_abs": None, "floor": floor,
                                          "rule": {"text": _slab_rule_text(notes, kind, str(member.get("type"))),
                                                   "slab_ref": True},
                                          "from_rel": top_rel, "to_rel": round(expected_abs - own, 4)})
                    continue
            if rule is not None:
                datum_abs = datum_elevation(str(rule.get("datum")), relations, elevations, own)
                if datum_abs is not None:
                    expected_abs = round(datum_abs + float(rule.get("offset_m") or 0.0), 4)
                    if abs(round(own + top_rel, 4) - expected_abs) > TOP_TOLERANCE_M:
                        if _human_set(member):
                            kept += 1     # 人が読取確認で入れた天端は、直す候補にしない（確かめた項目に数を出す）
                        else:
                            fixes.append({"member": member, "group": group, "rule": rule, "datum_abs": datum_abs,
                                          "from_rel": top_rel, "to_rel": round(expected_abs - own, 4), "floor": floor})
                    continue
                reason = f"基準 {rule.get('datum')} の高さが図面の注記から決まらない（{rule.get('text')}）"
            if reason is None:
                # 決まりの無い梁。読めなかった天端の注記があり、既定の高さのままなら聞く（黙って既定にしない）
                unparsed = notes.get("unparsed") or []
                if not (unparsed and _at_default(member, top_rel)):
                    continue
                reason = f"読めなかった天端の注記がある（{unparsed[0]}）"
            if not explicit and not _at_default(member, top_rel):
                continue    # 括弧の無い梁で、既定の高さでない（人や注記の値が入っている）なら聞かない
            if _human_set(member):
                continue    # 人が読取確認で高さを入れ直した
            asks.append({"member": member, "group": group, "reason": reason, "top_rel": top_rel})

        loose = [labels[i] for i, flag in enumerate(used) if not flag]
        detail_tail = []
        if labels:
            detail_tail.append(f"括弧つきの符号 {len(labels)} か所のうち部材と結び付いた {sum(used)} か所")
        if loose:
            counts: dict[str, int] = {}
            for kind_, symbol_, _x, _y in loose:
                name = f"{kind_[0]}{symbol_}{kind_[1]}"
                counts[name] = counts.get(name, 0) + 1
            detail_tail.append(f"部材の無い括弧つきの符号 {len(loose)} か所（{_symbols_text(counts)}。"
                               "部材になっていない符号の側で扱う）")
        if omitted:
            detail_tail.append(f"記録しきれなかった括弧つきの符号 {omitted} か所（括弧の決まらない梁は聞く）")
        if kept:
            detail_tail.append(f"人が入れた天端が注記と違う梁 {kept} 本（直す候補にしない）")

        if fixes:
            effect = None
            if boxes is not None:
                from .slab_tops import after_moves

                moves = {str(item["member"]["id"]): round(round(float(item["floor"].get("elevation") or 0.0), 3)
                                                          + item["to_rel"], 4) for item in fixes}
                effect = after_moves(boxes, moves)
            suspicions.append(_fix_suspicion(drawing_id, page, target, fixes, effect))
        if asks:
            suspicions.append(_ask_suspicion(drawing_id, page, target, asks))
        if notes.get("unparsed"):
            detail_tail.append(f"読めなかった天端の注記 {len(notes['unparsed'])} 件（{notes['unparsed'][0]}）")
        checks.append(dict(
            watch=KIND, label=LABEL, target=target, result="suspect" if fixes or asks else "ok",
            detail="、".join([f"梁 {len(page_members)} 本"
                              + (f"・注記と違う天端 {len(fixes)} 本" if fixes else "")
                              + (f"・天端が決まらない {len(asks)} 本" if asks else "")
                              + ("" if fixes or asks else "・注記の決まりどおり（または決まりの無い梁）")] + detail_tail)))
    return suspicions, checks


def _slab_rule_text(notes: dict, kind: str | None, member_type: str) -> str:
    from src.services.drawing_text_reading import SUBJECT_TYPES

    for slab in notes.get("slab") or []:
        if (kind is not None and slab.get("bracket") == kind) or (
                kind is None and slab.get("bracket") is None and member_type in SUBJECT_TYPES.get(slab.get("subject"), ())):
            return str(slab.get("text") or "")
    return ""


def _group_lines(items: list[dict], describe) -> list[str]:
    groups: dict[str, dict[str, int]] = {}
    for item in items:
        key = describe(item)
        bucket = groups.setdefault(key, {})
        symbol = _norm(item["member"].get("name")) or TYPE_LABELS.get(item["member"].get("type"), "梁")
        bucket[symbol] = bucket.get(symbol, 0) + 1
    return [f"{key}: {_symbols_text(counts)}" for key, counts in sorted(groups.items())]


def _fix_suspicion(drawing_id: str, page: int, target: str, fixes: list[dict], effect: dict | None = None) -> Suspicion:
    def describe(item: dict) -> str:
        rule, datum_abs = item["rule"], item["datum_abs"]
        floor_name = item["floor"].get("name") or "階"
        if rule.get("slab_ref"):
            return (f"{item['group']}（注記「{rule.get('text')}」）: 天端を上の床板の高さに合わせる"
                    f"（{floor_name}の床から {item['from_rel']:+.3f} → {item['to_rel']:+.3f}m）")
        before = _datum_text(rule["datum"], round(item["floor"]["elevation"] + item["from_rel"] - datum_abs, 4)) \
            if datum_abs is not None else f"{item['from_rel']:+.3f}m"
        return (f"{item['group']}（注記「{rule.get('text')}」）: 天端 {before} → {_datum_text(rule['datum'], rule['offset_m'])}"
                f"（{floor_name}の床から {item['from_rel']:+.3f} → {item['to_rel']:+.3f}m）")

    details = tuple(_group_lines(fixes, describe))
    plan = [{"id": str(item["member"]["id"]), "name": _norm(item["member"].get("name")),
             "floor_id": str(item["member"].get("floor_id")), "from_m": item["from_rel"], "to_m": item["to_rel"],
             "rule": str(item["rule"].get("text") or ""), "group": item["group"]}
            for item in sorted(fixes, key=lambda it: str(it["member"]["id"]))]
    question = ("注記の天端に直しますか。直すと部材の高さが変わり、要再計算になります（読取確認で確かめ直す印が付きます。"
                "直した記録から取り消せます）")
    recommended: str | None = "fix"
    separated = int((effect or {}).get("separated_beams") or 0)
    if separated:
        # 梁だけを直すと床板と上下に離れる。床板も下がる図面では数えすぎるので、推奨を外し、続く質問を知らせる
        details = details + (f"直すと床板と上下に離れる梁 {separated} 本（床板 {int((effect or {}).get('touched_slabs') or 0)} 枚・"
                             f"うち梁がすべて下 {int((effect or {}).get('floating_slabs') or 0)} 枚）。直した後に"
                             "「梁と床板が上下に離れた区画」の質問が続きます（床板も下がるかを、図面の床板の天端の凡例で"
                             "確かめてください）",)
        question += "。直すと床板と上下に離れる梁があります。床板の天端も図面で確かめてから答えてください"
        recommended = None
    return Suspicion(
        key=f"{KIND}:fix:{drawing_id}:{page}", kind=KIND, title=f"注記と違う梁の天端 {len(fixes)} 本（{target}）",
        location={"drawing_id": drawing_id, "page": page},
        evidence=f"伏図の注記の天端の決まりと、部材の天端が違う梁 {len(fixes)} 本。" + " ／ ".join(details[:3])
                 + (" ほか" if len(details) > 3 else ""),
        low_m2=None, high_m2=None, handling="ask",
        question=question,
        options=(Option("fix", "直す（注記の天端にする）", resolves=False),
                 Option("as_is", "このまま（今の天端で数える）", resolves=True),
                 Option("review", "読取確認で 1 本ずつ確かめる", resolves=False)),
        recommended=recommended, details=details, convention=CONVENTION,
        fix={"count": len(plan), "members": plan},
        fingerprint=fingerprint_of([KIND, "fix", [(p["id"], p["from_m"], p["to_m"]) for p in plan]]))


def _ask_suspicion(drawing_id: str, page: int, target: str, asks: list[dict]) -> Suspicion:
    details = tuple(_group_lines(asks, lambda item: f"{item['group']}（{item['reason']}）"))
    ids = sorted(str(item["member"]["id"]) for item in asks)
    return Suspicion(
        key=f"{KIND}:ask:{drawing_id}:{page}", kind=KIND, title=f"天端が決まらない梁 {len(asks)} 本（{target}）",
        location={"drawing_id": drawing_id, "page": page},
        evidence=f"注記から天端を決められない梁 {len(asks)} 本（今は既定・頁の一般の高さのまま）。" + " ／ ".join(details[:3])
                 + (" ほか" if len(details) > 3 else ""),
        low_m2=None, high_m2=None, handling="ask",
        question="読取確認で天端を入れてください。今の高さでよければ「このまま」を選んでください",
        options=(Option("review", "読取確認で天端を入れる", resolves=False),
                 Option("as_is", "このまま（今の天端で数える）", resolves=True)),
        recommended="review", details=details, convention=CONVENTION,
        fingerprint=fingerprint_of([KIND, "ask", ids, [item["reason"] for item in asks],
                                    [item["top_rel"] for item in sorted(asks, key=lambda it: str(it["member"]["id"]))]]))
