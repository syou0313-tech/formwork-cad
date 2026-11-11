"""図面の文字（PDF に入っている文字と位置）だけから決まることを読む（2026-11-11）。AI は使わない。

- 頁の役割と階: 図枠の「図名」の欄（「2階伏図」「柱リスト」「柱芯線図」など）から決める。
  それまでは 1 頁ずつ画像を AI へ送って判定していた（71 頁の構造図で 71 要求）。
- 階の高さの候補: 伏図の注記（「2FL=1FL+5,000」など）から、1FL を 0 とした高さを出す。
- 柱の符号: 柱の符号の図（柱芯線図）の文字から、通り芯の交点ごとの柱の符号を取り出す。
  伏図には柱の符号が書かれていないので、伏図の読取で柱の名前に使う。

- 伏図の注記の既定: 「スラブは、S15とする。」「壁は、W18とする。」「大梁および小梁天端は、2FL-10とする。」
  「】付き符号の梁天端は、2FL-500とする。」を読み、符号の無い床板・壁の符号と、梁の天端の高さの初期値にする。
  数値で書かれていない決まり（「水勾配による」「スラブ天端とする」）は値を入れない（推測しない）。

文字の層が無い図面（スキャン・画像）では何も返さない（呼び出し側は従来の AI の判定へ進む）。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from src.services.member_schedule_service import normalize_symbol

# 頁の役割（頁の判定の答えと同じ語。COLUMN_KEY は柱の符号の図）
ROLE_PLAN, ROLE_SCHEDULE, ROLE_COLUMN_KEY = "FLOOR_PLAN", "SCHEDULE", "COLUMN_KEY"
ROLE_SECTION, ROLE_DETAIL, ROLE_NOTES, ROLE_OTHER = "SECTION", "DETAIL", "COVER_OR_NOTES", "OTHER"

_TITLE_LABELS = {"図名", "図面名称", "図面名", "名称", "TITLE", "DRAWINGTITLE"}
# 図名の中の階。英数字に続く「2階」（M2階・PH2階の一部）を、ただの 2 階として拾わない
_FLOOR_IN_TITLE = re.compile(r"(?<![0-9A-Za-z])(基礎|ピット階|PHR?階|PH\d階|M\d{1,2}階|R階|屋上階|屋根|B\d{1,2}階|\d{1,2}階)")
# 図名に「リスト」があっても、部材の断面の表ではないもの（読むと、伏図の同じ符号へ別の表の寸法が引き当たる）
_NOT_SECTION_LIST = re.compile(r"杭|継手|ベースプレート|アンカー|建具|仕上|金物|溶接|ボルト|スリーブ")
# 「2FL=1FL+5,000」。数は 3 桁区切り（5,000）か、区切りなしの 3〜5 桁（4500）
_LEVEL_NOTE = re.compile(r"([0-9A-Z]{1,3})FL\s*=\s*([0-9A-Z]{1,3})FL\s*([+\-])\s*(\d{1,3}(?:,\d{3})+|\d{3,5})")
_COLUMN_SYMBOL = re.compile(r"^S?C\d{1,3}[A-Za-z]{0,2}$")
_GRID_LABEL = re.compile(r"^([^\d\s]{0,3}?)(\d{1,3})([A-Za-z]?)$")


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _tokens(words: list[dict[str, Any]]) -> list[tuple[str, float, float, float, float]]:
    """(文字, 中心 x, 中心 y, 幅, 高さ)。座標は頁に対する割合"""
    result = []
    for word in words or []:
        text, box = _norm(word.get("text")), word.get("bbox_2d")
        if text and isinstance(box, (list, tuple)) and len(box) == 4:
            x0, y0, x1, y1 = (float(v) for v in box)
            result.append((text, (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0))
    return result


# ---------------------------------------------------------------------------- 頁の役割と階
def page_title(words: list[dict[str, Any]]) -> str | None:
    """図枠の「図名」の欄の文字。見つからなければ None。

    図枠は頁の下か右の帯にある。「図名」（「図」「名」に分かれて入っていることが多い）の右隣で、
    同じ行にある文字を図名とする。
    """
    tokens = _tokens(words)
    anchors = []
    for text, x, y, _, _ in tokens:
        if y < 0.80 and x < 0.80:
            continue
        compact = text.replace(" ", "").upper()
        if compact in _TITLE_LABELS:
            anchors.append((x, y))
        elif compact == "名" and any(t == "図" and abs(ty - y) < 0.006 and 0 < x - tx < 0.03 for t, tx, ty, _, _ in tokens):
            anchors.append((x, y))
    for ax, ay in anchors:
        cell = sorted((x, text) for text, x, y, _, _ in tokens
                      if abs(y - ay) <= 0.012 and ax + 0.01 < x < ax + 0.20
                      and text.replace(" ", "") not in ("縮尺", "SCALE", "図", "名"))
        # 図名の欄の右には縮尺の欄が続く。縮尺の文字（A1:1/200 など）より左だけを図名にする
        parts = []
        for _, text in cell:
            if re.search(r"1\s*[/:：]\s*\d{2,4}|^A\d[:：]", text):
                break
            parts.append(text)
        title = "".join(parts).strip()
        if title:
            return title[:80]
    return None


def title_floors(title: str | None) -> list[str]:
    """図名に書かれた階（書かれた順・重複なし）。「R階伏図・PHR階伏図」→ ["RF", "PHRF"]、「2〜4階伏図」→ ["2F", "3F", "4F"]"""
    text = unicodedata.normalize("NFKC", title or "").replace(" ", "")
    # 「2〜4階」「2・3階」のように、階の字が最後の数にしか付かない書き方を、階ごとに開く
    def spread(match: re.Match) -> str:
        first, separator, last = int(match.group(1)), match.group(2), int(match.group(3))
        numbers = range(first, last + 1) if separator in "~〜-" and first < last <= first + 30 else (first, last)
        return "・".join(f"{number}階" for number in numbers)
    text = re.sub(r"(?<![0-9A-Za-z])(\d{1,2})([~〜\-・,、])(\d{1,2})階", spread, text)
    found: list[str] = []
    for match in _FLOOR_IN_TITLE.finditer(text):
        name = floor_label(match.group(1))
        if name not in found:
            found.append(name)
    return found


def classify_title(title: str | None) -> tuple[str | None, str | None]:
    """図名 → （頁の役割, 階の表記）。図名から決まらなければ役割は None（AI の判定へ）。

    図名に階が 2 つ以上ある時（1 枚に 2 つの伏図・複数の階に共通の伏図）は、最初の階を返す。
    複数あることは title_floors で分かる（呼び出し側が確度を下げ、人に確かめてもらう）。
    """
    if not title:
        return None, None
    text = title.replace(" ", "")
    if "図面リスト" in text or re.search(r"仕様書|特記|標準図|案内図|概要|ボーリング|柱状図|地質", text):
        return ROLE_NOTES, None
    if "スリーブ" in text:
        # 梁の貫通孔の位置の図（「3階梁スリーブ図」「2階梁スリーブ伏図」）。通り芯と梁の符号が並ぶので AI は伏図と
        # 答えるが、部材を読む図ではない（伏図として取り込むと、同じ階の梁が二重に入る）
        return ROLE_OTHER, None
    if re.search(r"柱芯線図|柱符号図|柱心線図|柱配置図", text):
        return ROLE_COLUMN_KEY, None
    if "リスト" in text or re.search(r"断面表|部材表", text):
        if _NOT_SECTION_LIST.search(text) and not re.search(r"柱|梁|壁|スラブ|床|基礎(?!杭)", text.replace("杭基礎", "")):
            return ROLE_OTHER, None       # 杭リスト・継手リストなど（部材の断面の表ではない）
        return ROLE_SCHEDULE, None
    if "伏図" in text:
        if re.search(r"スリーブ|地盤改良|杭|天井|配線|設備", text):
            return ROLE_OTHER, None
        floors = title_floors(text)
        return ROLE_PLAN, floors[0] if floors else None
    if re.search(r"軸組図|断面図|矩計", text):
        return ROLE_SECTION, None
    if re.search(r"詳細図|配筋図|配線図|キープラン|架構図", text):
        return ROLE_DETAIL, None
    return None, None


def floor_label(text: str) -> str:
    """図名の階の表記 → 階の名前（"2階" → "2F"、"R階" → "RF"、"M2階" → "M2F"、"基礎" はそのまま）"""
    value = _norm(text)
    if value in ("基礎", "ピット階"):
        return "基礎" if value == "基礎" else "ピット"
    if value in ("屋上階", "屋根"):
        return "RF"
    return value.replace("階", "F")


def _lines(tokens) -> list[str]:
    """同じ行で隣り合う文字を、左から順につなぐ（注記は語ごとに分かれて入っているので、行に戻してから読む）。

    同じ高さでも離れている文字（別の段の注記・図の中の文字）はつながない。
    """
    rows: list[list[tuple[float, float, float, str]]] = []   # (左端, 右端, y, 文字)
    for text, x, y, width, height in sorted(tokens, key=lambda item: (item[2], item[1])):
        entry = (x - width / 2, x + width / 2, y, text)
        if rows and abs(rows[-1][-1][2] - y) <= max(0.003, height * 0.6):
            rows[-1].append(entry)
        else:
            rows.append([entry])
    lines: list[str] = []
    for row in rows:
        row.sort()
        current, right = row[0][3], row[0][1]
        for left, end, _, text in row[1:]:
            if left - right > 0.012:
                lines.append(current)
                current = text
            else:
                current += text
            right = end
        lines.append(current)
    return lines


def level_notes(words: list[dict[str, Any]]) -> dict[str, tuple[str, float, str]]:
    """伏図の注記の「2FL=1FL+5,000」を読む → {"2F": ("1F", 5.0, "2FL=1FL+5,000")}"""
    found: dict[str, tuple[str, float, str]] = {}
    for text in _lines(_tokens(words)):
        for match in _LEVEL_NOTE.finditer(text.replace(" ", "").upper()):
            upper, lower, sign, amount = match.groups()
            offset = float(amount.replace(",", "")) / 1000.0 * (1 if sign == "+" else -1)
            found.setdefault(f"{upper}F", (f"{lower}F", offset, match.group(0)))
    return found


def floor_elevations(notes: dict[str, tuple[str, float, str]], base: str = "1F") -> dict[str, float]:
    """注記をたどって、base（1F）を 0 とした各階の高さを出す。たどれない階は入れない（推測しない）"""
    elevations = {base: 0.0}
    changed = True
    while changed:
        changed = False
        for upper, (lower, offset, _) in notes.items():
            if upper not in elevations and lower in elevations:
                elevations[upper] = round(elevations[lower] + offset, 4)
                changed = True
    return elevations


# ---------------------------------------------------------------------------- 伏図の注記の既定
_SYMBOL_IN_NOTE = r"([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})"
_DEFAULT_SLAB = re.compile(r"(?<![A-Za-z一-龥ぁ-んァ-ヶ])スラブは、?" + _SYMBOL_IN_NOTE + r"とする")
_DEFAULT_WALL = re.compile(r"(?<![A-Za-z一-龥ぁ-んァ-ヶ])壁は、?" + _SYMBOL_IN_NOTE + r"とする")
_FL_OFFSET = r"([0-9A-Z]{1,3})FL([+\-±]\d[\d,]*)?"
# 「3.大梁および小梁天端は、2FL-10とする。」。鉄骨梁の天端は RC の梁の決まりではないので読まない
_BEAM_TOP = re.compile(r"(?<!鉄骨)(?<!骨)(大梁および小梁|大梁・小梁|大梁及び小梁|大梁|小梁|梁)天端は、?" + _FL_OFFSET + r"とする")
# 「】付き符号の梁天端は、2FL-500とする。」「>付き符号の梁天端は、水勾配による。」（括弧の開く側は別の文字に分かれて入る）
_BRACKET_TOP = re.compile(r"([】〉>\])）])付き符号の(?:大梁|小梁|梁)?天端は、?(?:" + _FL_OFFSET + r"とする|([^。]{1,30}?)(?:とする|による))")
_BRACKET_KEYS = {"】": "】", "〉": ">", ">": ">", "]": "]", ")": ")", "）": ")"}


def _offset_m(sign_and_digits: str | None) -> float:
    """「-500」「+2,330」→ m。書かれていなければ 0（「2FLとする」）"""
    if not sign_and_digits:
        return 0.0
    digits = float(sign_and_digits[1:].replace(",", "")) / 1000.0
    return -digits if sign_and_digits[0] == "-" else digits


def plan_notes(words: list[dict[str, Any]]) -> dict[str, Any]:
    """伏図の注記から、符号の無い床板・壁の符号と、梁の天端の高さの決まりを読む。

    戻り値:
      {"default_slab": {"symbol": "S15", "source_text": "スラブは、S15とする"} | None,
       "default_wall": {"symbol": "W18", "source_text": ...} | None,
       "beam_top": {"default": {"floor": "2F", "value_m": -0.01, "source_text": ...} | None,
                    "by_bracket": {"】": {"floor": "2F", "value_m": -0.5, "source_text": ...},
                                   ">": {"floor": None, "value_m": None, "source_text": ...}}}}
    同じ決まりが 2 通りに書かれている時（別の小さな図の注記など）は、その決まりを None にする（どちらか決められない）。
    """
    slabs: dict[str, str] = {}
    walls: dict[str, str] = {}
    tops: dict[tuple[str, float], str] = {}
    brackets: dict[str, dict[tuple[str | None, float | None], str]] = {}
    for line in _lines(_tokens(words)):
        text = line.replace(" ", "")
        for match in _DEFAULT_SLAB.finditer(text):
            slabs.setdefault(match.group(1), match.group(0))
        for match in _DEFAULT_WALL.finditer(text):
            walls.setdefault(match.group(1), match.group(0))
        for match in _BRACKET_TOP.finditer(text):
            key = _BRACKET_KEYS[match.group(1)]
            if match.group(2):
                rule = (f"{match.group(2).upper()}F", _offset_m(match.group(3)))
            else:
                rule = (None, None)
            brackets.setdefault(key, {}).setdefault(rule, match.group(0))
        for match in _BEAM_TOP.finditer(_BRACKET_TOP.sub("", text)):
            tops.setdefault((f"{match.group(2).upper()}F", _offset_m(match.group(3))), match.group(0))

    def single(found: dict[str, str]) -> dict[str, str] | None:
        if len(found) != 1:
            return None
        symbol, source = next(iter(found.items()))
        return {"symbol": symbol, "source_text": source}

    def rule_of(found: dict[tuple[str | None, float | None], str]) -> dict[str, Any] | None:
        if len(found) != 1:
            return None
        (floor, value), source = next(iter(found.items()))
        return {"floor": floor, "value_m": value, "source_text": source}

    return {
        "default_slab": single(slabs), "default_wall": single(walls),
        "beam_top": {"default": rule_of(tops),
                     "by_bracket": {key: rule for key, found in brackets.items() if (rule := rule_of(found))}},
    }


def beam_top_for(notes: dict[str, Any] | None, label_text: str, floor_name: str | None) -> dict[str, Any] | None:
    """この符号の梁の天端の決まり。{"value_m": 階の床からの高さ, "source_text": 注記} か None。

    括弧つきの符号（【b70】・<b80>）は、その括弧の決まりを使う。括弧の決まりが数値でない時（水勾配による）と、
    注記が別の階の床を基準にしている時は None（値を入れない）。括弧の無い符号は既定の決まり。
    """
    rules = (notes or {}).get("beam_top") or {}
    text = _norm(label_text)
    closing = _BRACKET_KEYS.get(text[-1]) if text else None
    if closing is not None:
        # 括弧つきの符号に、括弧の無い符号の決まりを当てない（括弧は「天端が違う」印）
        rule = (rules.get("by_bracket") or {}).get(closing)
    else:
        rule = rules.get("default")
    if not rule or rule.get("value_m") is None:
        return None
    if not floor_name or floor_label(rule.get("floor") or "") != floor_label(_norm(floor_name).upper()):
        return None
    return {"value_m": rule["value_m"], "source_text": rule["source_text"]}


def beam_top_is_special(notes: dict[str, Any] | None, label_text: str) -> bool:
    """括弧つきの符号で、天端を数値で決められないもの（「水勾配による」など、または決まりの書かれていない括弧）。

    括弧は「天端がほかと違う」印なので、既定の高さを入れない（未解決のまま人が決める）。
    """
    text = _norm(label_text)
    closing = _BRACKET_KEYS.get(text[-1]) if text else None
    if closing is None:
        return False
    rule = (((notes or {}).get("beam_top") or {}).get("by_bracket") or {}).get(closing)
    return not rule or rule.get("value_m") is None


# ---------------------------------------------------------------------------- 柱の符号の図
def _axis_labels(tokens, column_symbols: set[str]) -> tuple[list[tuple[str, float]], list[tuple[str, float]]]:
    """通り芯の記号の並びを探す。横一列に並ぶ別々の記号（X の線）と、縦一列に並ぶ別々の記号（Y の線）"""
    candidates = [(text, x, y) for text, x, y, _, _ in tokens
                  if _GRID_LABEL.match(text) and normalize_symbol(text) not in column_symbols
                  and not _COLUMN_SYMBOL.match(text)]

    def plausible(line: list[tuple[str, float]]) -> bool:
        """数字だけの文字の並びは、1・2・3 のように 1 ずつ増える（減る）時だけ通り芯の記号とみなす。

        柱の符号の図には、柱の寄り寸法（350・400 など）が寸法線に沿って 1 列に並ぶ。数字だけを無条件に
        通り芯の記号にすると、その列を通り芯の並びとして採ってしまう。
        """
        digits = [int(text) for text, _ in line if text.isdigit()]
        if len(digits) < len(line):
            return True          # 文字つきの記号（X1・YA3・A）が混じる並び
        steps = {b - a for a, b in zip(digits, digits[1:])}
        return steps <= {1} or steps <= {-1}

    def best_line(along: int, across: int) -> list[tuple[str, float]]:
        best: list[tuple[str, float]] = []
        ordered = sorted(candidates, key=lambda item: item[across])
        start = 0
        for end in range(len(ordered)):
            while ordered[end][across] - ordered[start][across] > 0.008:
                start += 1
            group: dict[str, float] = {}
            for text, x, y in ordered[start:end + 1]:
                group.setdefault(text, (x, y)[along - 1])
            line = sorted(group.items(), key=lambda kv: kv[1])
            if len(line) > len(best) and plausible(line):
                best = line
        return best if len(best) >= 2 else []

    return best_line(1, 2), best_line(2, 1)


def read_column_key(words: list[dict[str, Any]], schedule_types: dict[str, set[str]] | None = None) -> dict[str, Any] | None:
    """柱の符号の図の文字から、通り芯の交点ごとの柱の符号を取り出す。

    戻り値: {"marks": {"XA1/YA7": "C1", ...}, "grid_x": [...], "grid_y": [...],
             "unassigned": [交点に割り当てられなかった符号], "conflicts": [1 つの交点に別の符号が重なった所]}
    通り芯の並びが見つからない・柱の符号が無い時は None。

    柱の符号とみなす文字: 符号表で柱になっている符号、または柱の符号の形（C1・C1A・SC1 など）の 1 語。
    鉄骨の柱（符号表で鉄骨）もそのまま返す。型枠の対象にするかは、使う側が符号表で決める
    （ここで落とすと、伏図の読取がその交点の柱を「符号の無い RC の柱」として入れてしまう）。
    """
    schedule_types = schedule_types or {}
    column_symbols = {symbol for symbol, types in schedule_types.items() if "COL" in types}
    tokens = _tokens(words)
    x_labels, y_labels = _axis_labels(tokens, column_symbols)
    if len(x_labels) < 2 or len(y_labels) < 2:
        return None
    columns = [(text, x, y) for text, x, y, _, _ in tokens
               if normalize_symbol(text) in column_symbols or _COLUMN_SYMBOL.match(text)]
    if not columns:
        return None

    def nearest(lines: list[tuple[str, float]], value: float) -> tuple[str, float] | None:
        """文字を割り当てる通り芯。両隣の通り芯の間隔の、近い側 45% に入っている時だけ（どちらとも言えない所は割り当てない）。

        通り芯の並びの外側にある文字（凡例・注記の中の符号）は、端の通り芯から隣の間隔の 45% までに限る。
        限らないと、図の外の凡例の「C1」が端の交点の柱として入る。
        """
        ordered = sorted(lines, key=lambda item: item[1])
        below = [item for item in ordered if item[1] <= value]
        above = [item for item in ordered if item[1] > value]
        if below and above:
            low, high = below[-1], above[0]
            pick = low if value - low[1] <= high[1] - value else high
            return pick if abs(pick[1] - value) <= 0.45 * (high[1] - low[1]) else None
        edge, neighbour = (ordered[0], ordered[1]) if not below else (ordered[-1], ordered[-2])
        return edge if abs(edge[1] - value) <= 0.45 * abs(neighbour[1] - edge[1]) else None

    marks: dict[str, str] = {}
    conflicts: list[dict[str, Any]] = []
    unassigned: list[str] = []
    for text, x, y in columns:
        nearest_x, nearest_y = nearest(x_labels, x), nearest(y_labels, y)
        if nearest_x is None or nearest_y is None:
            unassigned.append(text)
            continue
        key = f"{nearest_x[0]}/{nearest_y[0]}"
        if key in marks and marks[key] != text:
            conflicts.append({"at": key, "symbols": sorted({marks[key], text})})
            continue
        marks[key] = text
    for conflict in conflicts:
        marks.pop(conflict["at"], None)
    if not marks:
        return None
    return {"marks": marks, "grid_x": [label for label, _ in x_labels], "grid_y": [label for label, _ in y_labels],
            "unassigned": sorted(set(unassigned)), "conflicts": conflicts}


def column_mark(marks: dict[str, str] | None, grid_x: str, grid_y: str) -> str | None:
    """通り芯の交点の柱の符号。記号の表記の揺れ（全角・空白・ハイフン）は寄せて引く"""
    if not marks:
        return None
    wanted = (normalize_symbol(grid_x), normalize_symbol(grid_y))
    for key, symbol in marks.items():
        gx, _, gy = key.partition("/")
        if (normalize_symbol(gx), normalize_symbol(gy)) == wanted:
            return symbol
    return None
