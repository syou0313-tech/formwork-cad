"""検算の問いで受けた人の答えと、元記録への採用を扱う。"""

import json
from datetime import datetime, timezone

from shapely.geometry import LineString, Point

from . import gates, s9_evidence, s9_reread
from .s9_checks import make_check


def answer_items(groups, answers, bundle_number):
    """束番号の「項目」と、以前から使う個別番号の両方を解く。"""
    for key, items in groups.items():
        bundle = answers.get(bundle_number(key)) if len(items) > 1 else None
        bundled = bundle.get("項目") if isinstance(bundle, dict) else None
        for question in items:
            individual = answers.get(question["番号"])
            answer = individual if individual is not None else (
                bundled.get(question["番号"]) if isinstance(bundled, dict) else None
            )
            if isinstance(answer, dict):
                yield question, answer


_MISSING = object()


def _plain(value):
    """tuple と list を同じに見るための形（辞書の中も）。"""
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    return value


def _typed(value):
    """型まで見る形（400 と 400.0、True と 1 を分ける）。tuple と list は同じに見る。"""
    if isinstance(value, (list, tuple)):
        return ["列", [_typed(item) for item in value]]
    if isinstance(value, dict):
        return ["辞書", {key: _typed(item) for key, item in value.items()}]
    return [type(value).__name__, value]


def _candidate(candidates, selected):
    """答えの「選んだ」に当たる段の候補。型まで一致する候補を先に、無い時だけ値の一致（_plain）で探す。"""
    typed = _typed(selected)
    found = next((c for c in candidates if _typed(c) == typed), _MISSING)
    if found is _MISSING:
        wanted = _plain(selected)
        found = next((c for c in candidates if _plain(c) == wanted), _MISSING)
    return found


def _shown(value):
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= 120 else text[:117] + "…"


def refusal(question, answer):
    """apply_answer が受けなかった答えの理由（問いの「受けなかった答え」に残す）。"""
    form = question.get("入力の型")
    previous = _shown(answer.get("選んだ")) if isinstance(answer, dict) else _shown(answer)
    if form == "I3":
        if _candidate(question.get("候補") or (), answer.get("選んだ")) is _MISSING:
            return (f"保存した答え（選んだ {previous}）が今の問いの候補にありません。"
                    "流し直しで候補が変わった可能性があります。候補から選び直してください")
        return "候補に無い時（どれでもない）は文字を入力してください"
    if form == "I2":
        return "指した点や線を、見せた図の中で一つに特定できません。図の上で指し直してください"
    if form == "I6":
        return "「直す／このままでよい」と理由を入力してください"
    return f"この問いの入力の型（{form}）の答えを受けられません"


def _inside(point, box):
    return all(low <= coordinate <= high for coordinate, low, high in zip(point, box[:2], box[2:]))


def _location(question, answer, drawings):
    selection = answer.get("指す物")
    if selection == "点":
        points = [answer.get("点_紙pt")]
    elif selection == "線":
        points = answer.get("線_紙pt")
    else:
        return None
    if not s9_evidence.points(points, 1 if selection == "点" else 2):
        return None
    page, figure = answer.get("頁"), answer.get("図")
    matches = {}
    for crop in question.get("見せる図", ()):
        box = crop.get("bbox_紙pt")
        key = (crop.get("図"), crop.get("頁"))
        if (key[0] and key[1] is not None and (figure is None or figure == key[0])
                and (page is None or page == key[1]) and s9_evidence.bounds(box)
                and all(_inside(point, box) for point in points)):
            matches[key] = crop
    if len(matches) != 1:
        return None
    (figure, page), crop = next(iter(matches.items()))
    if selection == "線":
        if tuple(points[0]) == tuple(points[1]) or not any(
            all(LineString(line).covers(Point(p)) for p in points) for line in crop.get("線の候補_紙pt", ())
        ):
            return None
    transform = s9_evidence.coordinates(drawings.get(figure, {}))
    if transform is None:
        return None
    actual = [list(transform[0](point)) for point in points]
    return {"図": figure, "頁": page, "指す物": selection, "点_mm": actual[0]} if selection == "点" else {
        "図": figure, "頁": page, "指す物": selection, "線_mm": actual,
    }


def native_floor_answer(question, answer):
    ends = answer.get("線_紙pt")
    if answer.get("指す物") != "線" or not s9_evidence.points(ends, 2):
        return None
    selected = frozenset(map(tuple, ends))
    candidates = [item for item in question.get("原線で閉じる候補", ())
                  if frozenset(map(tuple, item["辺_紙pt"])) == selected]
    if len(candidates) != 1:
        return None
    item = candidates[0]
    return item["問い"], {"辺_紙pt": [list(p) for p in ends], "原線": item["原線"]}, item["記録"]


def edge_options(question, book):
    """画面で選べる辺と、辺ごとに選べる接する部材。下の _edge_change が受ける物だけを残す。"""
    source = book.get(question.get("辺の元記録"))
    candidates = question.get("確かめる辺") or []
    if source is None:
        return []
    edges = source.get("辺ごとの接する物") or source["値"].get("辺ごとの接する物") or []
    options, seen = [], set()
    for item in candidates:
        segment = item.get("辺") if isinstance(item, dict) else None
        if not s9_evidence.points(segment, 2):
            continue
        key = frozenset(tuple(point) for point in segment)
        targets = [edge for edge in edges if isinstance(edge, dict) and s9_evidence.points(edge.get("辺"), 2)
                   and frozenset(tuple(point) for point in edge["辺"]) == key]
        if len(targets) != 1 or key in seen:
            continue
        seen.add(key)
        members = [n for n in targets[0].get("接する部材の候補", ())
                   if isinstance(n, str) and n in book and n != source["番号"]]
        options.append({"辺": [list(point) for point in segment], "接する物": targets[0].get("接する物"),
                        "接する部材の候補": members})
    return options


def _edge_change(question, answer, book):
    source = book.get(question.get("辺の元記録"))
    candidates = question.get("確かめる辺") or []
    if source is None or not candidates:
        return None
    choice = answer["選んだ"]
    edge = answer.get("辺", candidates[0]["辺"] if len(candidates) == 1 else None)
    if not s9_evidence.points(edge, 2):
        return None
    key = frozenset(tuple(point) for point in edge)

    def matches(item):
        segment = item.get("辺")
        return s9_evidence.points(segment, 2) and frozenset(tuple(point) for point in segment) == key

    edges = source.get("辺ごとの接する物") or source["値"].get("辺ごとの接する物") or []
    targets = [i for i, item in enumerate(edges) if matches(item)]
    if len(targets) != 1 or not any(matches(item) for item in candidates):
        return None
    if choice == "部材に接する":
        contact = answer.get("接する部材")
        if not isinstance(contact, str) or contact not in book or contact == source["番号"]:
            return None
        # 部材番号の候補を元の段が出している時だけ採用できる。
        if contact not in edges[targets[0]].get("接する部材の候補", ()):
            return None
    elif choice == "地盤に接する":
        contact = "地盤"
    elif choice == "小口":
        contact = "小口"
    else:
        return None
    updated = list(edges)
    updated[targets[0]] = {**edges[targets[0]], "接する物": contact}
    value = source["値"]
    if "辺ごとの接する物" in value:
        value = {**value, "辺ごとの接する物": updated}
    return source, {**source, "値": value, "辺ごとの接する物": updated}


def apply_answer(question, answer, book, drawings):
    form = question["入力の型"]
    state, change = "直す待ち", None
    if form == "I2":
        value = _location(question, answer, drawings)
        if value is None:
            return None, None
    elif form == "I3":
        # 画面や保存を通った答えは JSON を通るので、候補の tuple が list に変わる。同じ値として照合し、段の候補を使う。
        choice = _candidate(question["候補"], answer.get("選んだ"))
        if choice is _MISSING:
            return None, None
        if choice == "どれでもない":
            text = answer.get("文字")
            if not isinstance(text, str) or not text.strip():
                return None, None
            value = {"選んだ": choice, "文字": text.strip()}
        else:
            value = {"選んだ": choice}
            change = _edge_change(question, answer, book)
            if change is not None:
                value.update({key: answer[key] for key in ("辺", "接する部材") if key in answer})
            if change is None and (source := book.get(question.get("読み直した元記録"))):
                mapped = s9_reread.replacement_value(source, question["読み直した欄"], choice)
                if mapped is not None:
                    change = source, {**source, "値": mapped}
    elif form == "I6":
        if not isinstance(answer.get("理由"), str):
            return None, None
        gates.take_review_answer(question, {question["番号"]: answer})
        value, state = question.get("答え"), question["状態"]
        if value is None:
            return None, None
    else:
        return None, None

    record = make_check(f"{question['番号']}-answer", question["手"], question["対象"], value, "確定",
                        "人が答えた内容を保存した", source="人", refs=question["頼った値"], check="通った")
    updated = with_answer(*change, record) if change else None
    return {**question, "値": value, "答え": value, "状態": state, "答えの記録": record}, updated


def with_answer(source, updated, record):
    return {**updated, "出どころ": "人",
            "差し替え": {"前の値": source["値"], "前の辺": source.get("辺ごとの接する物"),
                      "時刻": datetime.now(timezone.utc).isoformat()},
            "頼った値": list(dict.fromkeys([*updated["頼った値"], record["番号"]]))}
