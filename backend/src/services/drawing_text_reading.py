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


# ---------------------------------------------------------------------------- 符号の形（2026-11-20・1 か所にまとめた）
# 取込（label_anchored_extraction_service.candidate_labels）・見張りの数え（page_symbols）・部材になっていない符号の受け皿
# （unplaced_labels.bare_symbol）・取込の記録の突き合わせ（watches/import_discards）が、それぞれ符号の形の写しを持ち、括弧の
# 種類と数・後ろの「,」「、」の扱いが食い違っていた（見張りが数える語を取込が候補にしない・受け皿が ≪ ≫ 《 》 を知らない）。
# 符号の形と括弧はここだけで決め、ほかはこの部品を使う（優先表 C0 (1)）
SYMBOL_CORE = r"[A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2}"
OPEN_BRACKETS = "[<【(〔〈≪《"
CLOSE_BRACKETS = "]>】)〕〉≫》"
_OPEN = f"[{re.escape(OPEN_BRACKETS)}]"
_CLOSE = f"[{re.escape(CLOSE_BRACKETS)}]"
SYMBOL_WORD = re.compile(rf"^{_OPEN}*({SYMBOL_CORE}){_CLOSE}*$")
_EDGE_BRACKETS = re.compile(rf"^{_OPEN}+|{_CLOSE}+$")
WORD_PUNCT = ",、"      # 並べて書いた符号の後ろの区切り（「B1,」）。語の後ろだけ外す


def strip_brackets(text: Any) -> str:
    """語の前後の括弧を外す（「【FG1】」「≪≪FG1B≫≫」→ FG1・FG1B。符号の形かどうかは見ない）"""
    return _EDGE_BRACKETS.sub("", _norm(text))


def symbol_word(text: Any) -> str | None:
    """1 語の文字 → 括弧と後ろの天端の数（描き方の知識 39）を外した符号。符号の形でなければ None。
    「B1」「【B1】」「<<B1>>」「B1,」「B1(-100)」→ B1。大文字と小文字は図面どおり"""
    normalized = split_top_value(_norm(text).rstrip(WORD_PUNCT))[0]
    match = SYMBOL_WORD.match(normalized)
    return match.group(1) if match else None


# ---------------------------------------------------------------------------- 符号に似て、形に合わない書き方（2026-11-20）
# 「2G1」「G1'」「B1A2」「W15〜W20」「G1・G2」は符号の形に合わないので部材の候補にしないが、黙って捨てず、理由と件数を
# 取込の記録に残す（優先表 C0 (1)・AGENTS.md「黙って捨てない」）。部材として読む（自動で読む）のは、この記録で数を見てから
ODD_RANGE = "RANGE"
ODD_LIST = "LIST"
ODD_LEADING_NUMBER = "LEADING_NUMBER"
ODD_PRIME = "PRIME"
ODD_COMPOUND = "COMPOUND"
ODD_REASON_TEXT = {
    ODD_RANGE: "範囲の書き方（W15〜W20）",
    ODD_LIST: "並べた書き方（G1・G2）",
    ODD_LEADING_NUMBER: "頭に数字の付いた書き方（2G1）",
    ODD_PRIME: "後ろに「'」の付いた書き方（G1'）",
    ODD_COMPOUND: "符号が続いた書き方（B1A2）",
}
_ODD_FORMS = (
    (ODD_RANGE, re.compile(rf"^{SYMBOL_CORE}[~〜\-]{SYMBOL_CORE}$")),
    (ODD_LIST, re.compile(rf"^{SYMBOL_CORE}(?:[・･,、/]{SYMBOL_CORE})+$")),
    (ODD_LEADING_NUMBER, re.compile(rf"^\d{{1,2}}{SYMBOL_CORE}$")),
    (ODD_PRIME, re.compile(rf"^{SYMBOL_CORE}['’′`]+$")),
    (ODD_COMPOUND, re.compile(r"^[A-Za-z]{1,4}\d{1,3}[A-Za-z]{1,2}\d{1,3}[A-Za-z]{0,2}$")),
)
_SYMBOL_IN_TEXT = (re.compile(SYMBOL_CORE), re.compile(r"[A-Za-z]{1,4}\d{1,3}"))


def odd_symbol_form(text: Any) -> tuple[str, list[str]] | None:
    """符号に似て形に合わない 1 語 → (理由, 中に見える符号の一覧)。当たらなければ None（符号の形の語も None）。
    中の符号は、続けて読んだ形（B1A）と文字＋数字だけの形（B1・A2）の両方を入れる（使う側が符号の表に引き当てる）"""
    normalized = strip_brackets(text).replace(" ", "").translate(_DASHES)
    if not normalized or symbol_word(normalized):
        return None
    for reason, pattern in _ODD_FORMS:
        if pattern.match(normalized):
            body = normalized[re.match(r"^\d*", normalized).end():]
            found: list[str] = []
            for finder in _SYMBOL_IN_TEXT:
                for symbol in finder.findall(body):
                    if symbol not in found:
                        found.append(symbol)
            if reason == ODD_RANGE and len(set(re.split(r"[~〜\-]", normalized))) == 1:
                return None     # 両端が同じ（「F1-F1」）は断面の位置の印で、範囲ではない
            return reason, found
    return None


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


def _line_boxes(tokens) -> list[tuple[str, float, float, float]]:
    """同じ行で隣り合う文字を左から順につないだ行と、その位置（文字, 左端, 右端, 中心 y）。座標は頁に対する割合。

    同じ高さでも離れている文字（別の段の注記・図の中の文字）はつながない。
    """
    rows: list[list[tuple[float, float, float, str]]] = []   # (左端, 右端, y, 文字)
    for text, x, y, width, height in sorted(tokens, key=lambda item: (item[2], item[1])):
        entry = (x - width / 2, x + width / 2, y, text)
        if rows and abs(rows[-1][-1][2] - y) <= max(0.003, height * 0.6):
            rows[-1].append(entry)
        else:
            rows.append([entry])
    lines: list[tuple[str, float, float, float]] = []
    for row in rows:
        row.sort()
        current, start, right, y = row[0][3], row[0][0], row[0][1], row[0][2]
        for left, end, row_y, text in row[1:]:
            if left - right > 0.012:
                lines.append((current, start, right, y))
                current, start, y = text, left, row_y
            else:
                current += text
            right = end
        lines.append((current, start, right, y))
    return lines


def _lines(tokens) -> list[str]:
    """同じ行で隣り合う文字を、左から順につなぐ（注記は語ごとに分かれて入っているので、行に戻してから読む）"""
    return [text for text, *_ in _line_boxes(tokens)]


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


# ---------------------------------------------------------------------------- 頁の中の階の手がかり（2026-11-14）
# 1 枚の頁に 2 つ目の伏図が小さく描かれることがある（岐阜: 「R階伏図・PHR階伏図」の頁の右に塔屋の「PHR階伏図」）。
# 取込は図名の最初の階だけを取り込むので、2 つ目の階は黙って落ちる（反省: 塔屋の壁・床が製品に無かった）。
# 図枠の図名とは別に、頁の中の伏図の題・基準の階からの高さの注記・頁に書かれた部材の符号を拾い、見張りが聞けるようにする
_PLAN_TITLE_IN_PAGE = re.compile(
    r"((?:基礎|ピット階|PHR?階|PH\d階|M\d{1,2}階|R階|屋上階|B\d{1,2}階|\d{1,2}(?:[~〜\-・,、]\d{1,2})?階)"
    r"(?:床|梁|床版|小梁)?伏図)")
MAX_PLAN_TITLE_LINE = 24     # 注記の文の中の「…階伏図による」を拾わない（題は短い行）
_NOT_A_TITLE = re.compile(r"による|示す|とする|参照|準ずる|同じ")
# 「スラブ天端レベルは、RFL+4,000とする」（その頁の小さな図の床の高さを、基準の階からの差で書く）
_LEVEL_FROM_DATUM = re.compile(r"(スラブ天端|床天端|床版天端|天端)(?:レベル)?(?:は|=)、?([0-9A-Z]{1,3})FL([+\-])(\d[\d,]*)")
MIN_LEVEL_OFFSET_M = 1.0     # 1m より小さい差は床の段差（FL-10 など）で、別の階ではない
# 頁に書かれた部材の符号の語（括弧つきも）と、1 か所の注記で多数を示す書き方（「片持梁:cb50A」）
_CALLOUT_WORD = re.compile(r"^([一-龥ぁ-んァ-ヶー]{1,8})[:：]\s*([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})$")


def plan_titles_in_page(words: list[dict[str, Any]] | None) -> list[str]:
    """頁の中の伏図の題（行に戻した文字のうち、短い行の「…階伏図」）。図枠の図名の行も入る（呼び出し側で分ける）。
    注記の文（「…による」「…を示す」）と長い行は拾わない。階の無い題（「床版・梁天端伏図」）は拾わない"""
    found: list[str] = []
    for line in _lines(_tokens(words or [])):
        text = unicodedata.normalize("NFKC", line).replace(" ", "")
        if len(text) > MAX_PLAN_TITLE_LINE or _NOT_A_TITLE.search(text):
            continue
        for match in _PLAN_TITLE_IN_PAGE.finditer(text):
            if match.group(1) not in found:
                found.append(match.group(1))
    return found


def level_offset_notes(words: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """基準の階からの差で書いた床の高さの注記（「スラブ天端レベルは、RFL+4,000とする」→ RF から +4.0m）。
    1m より小さい差（床の段差）は入れない"""
    found: list[dict[str, Any]] = []
    for line in _lines(_tokens(words or [])):
        text = unicodedata.normalize("NFKC", line).replace(" ", "").translate(_DASHES)
        for match in _LEVEL_FROM_DATUM.finditer(text):
            _subject, datum, sign, digits = match.groups()
            offset = float(digits.replace(",", "")) / 1000.0 * (1 if sign == "+" else -1)
            if abs(offset) < MIN_LEVEL_OFFSET_M:
                continue
            item = {"datum": floor_label(f"{datum}階"), "offset_m": round(offset, 3), "text": match.group(0)[:40]}
            if item not in found:
                found.append(item)
    return found


def page_symbols(words: list[dict[str, Any]] | None) -> tuple[dict[str, int], list[dict[str, str]]]:
    """頁に書かれた部材の符号の語の数（括弧を外した符号ごと）と、1 か所の注記で多数を示す書き方（「片持梁:cb50A」）。
    通り芯の名前・注記の文の中の符号も入るので、使う側で符号の表にある符号だけを見る"""
    counts: dict[str, int] = {}
    callouts: list[dict[str, str]] = []
    for word in words or []:
        text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip()
        symbol = symbol_word(text)     # 「B1(-100)」も B1 として数える（描き方の知識 39）。形は取込と同じ部品
        if symbol:
            counts[symbol] = counts.get(symbol, 0) + 1
            continue
        callout = _CALLOUT_WORD.match(text)
        if callout:
            item = {"symbol": callout.group(2), "text": text[:20]}
            if item not in callouts:
                callouts.append(item)
    return counts, callouts


# ---------------------------------------------------------------------------- 伏図の注記の既定
_SYMBOL_IN_NOTE = r"([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})"
# 「耐圧スラブは、FS65とする」「基礎スラブはFS45とする」も基礎伏図の既定（ER-DRW-04・ER-DRW-18。2026-11-30 まで
# 直前の漢字で読まず、岐阜の基礎伏図の符号の無い 32 区画が厚さ無しで外れていた）。片持・デッキ・土間のスラブは既定でない
_DEFAULT_SLAB = re.compile(r"(?<![A-Za-z一-龥ぁ-んァ-ヶ])(?:基礎耐圧|耐圧|基礎)?スラブは、?" + _SYMBOL_IN_NOTE + r"とする")
_DEFAULT_WALL = re.compile(r"(?<![A-Za-z一-龥ぁ-んァ-ヶ])壁は、?" + _SYMBOL_IN_NOTE + r"とする")
_FL_OFFSET = r"([0-9A-Z]{1,3})FL([+\-±]\d[\d,]*)?"
# 「3.大梁および小梁天端は、2FL-10とする。」。鉄骨梁の天端は RC の梁の決まりではないので読まない
_BEAM_TOP = re.compile(r"(?<!鉄骨)(?<!骨)(大梁および小梁|大梁・小梁|大梁及び小梁|大梁|小梁|梁)天端は、?" + _FL_OFFSET + r"とする")
# 「】付き符号の梁天端は、2FL-500とする。」「>付き符号の梁天端は、水勾配による。」（括弧の開く側は別の文字に分かれて入る）
_BRACKET_TOP = re.compile(r"([】〉>\])）≫》〕])付き符号の(?:大梁|小梁|梁)?天端は、?(?:" + _FL_OFFSET + r"とする|([^。]{1,30}?)(?:とする|による))")
# 「≫」「》」「〕」は 2026-11-13 に足した（岐阜の基礎伏図の ≪FG1B≫。足す前は括弧として数えず、既定の天端を入れていた）
_BRACKET_KEYS = {"】": "】", "〉": ">", ">": ">", "]": "]", ")": ")", "）": ")", "≫": "≫", "》": "≫", "〕": "〕"}
# 注記の数値の前の「-」の書き方の揺れ（岐阜の基礎梁スリーブ図は「SGL‐250」と U+2010 で書かれている）。NFKC では「-」にならない
_DASHES = str.maketrans({"‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-", "−": "-"})


def _note_text(line: str) -> str:
    """注記の行を読む形にそろえる（空白を除き、「-」の揺れを「-」に）"""
    return line.replace(" ", "").translate(_DASHES)


def _offset_m(sign_and_digits: str | None) -> float:
    """「-500」「+2,330」→ m。書かれていなければ 0（「2FLとする」）"""
    if not sign_and_digits:
        return 0.0
    digits = float(sign_and_digits[1:].replace(",", "")) / 1000.0
    return -digits if sign_and_digits[0] == "-" else digits


# 特記の組の見出し（「特記なき限り、下記による。」）
_NOTE_HEADER = re.compile(r"特記な[きけ]れ?限り")
# 特記の組の行どうしの縦のすき間の上限と、行の頭の位置のずれ（頁に対する割合。A1 で紙の上の約 9mm と 3〜4cm）。
# 岐阜の基礎伏図（37 頁）は行の間 0.010・字下げ 0.014
NOTE_LINE_GAP = 0.016
NOTE_INDENT = 0.04
# 見出しの上で、その組の題（「放流施設（西） 基礎伏図」）を探す高さ（岐阜は見出しの 0.020 上。見出しの行が次の行と
# 1 行にまとまって入ると 0.029 上）
NOTE_TITLE_REACH = 0.04


def figure_note_blocks(words: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """頁の特記の組（「特記なき限り、下記による。」で始まる行のまとまり）と、組のすぐ上に書かれた図の題（描き方の知識 59）。

    1 枚の伏図に本体と別の小さな図（「放流施設（西） 基礎伏図」）が載る時、小さな図の特記は、その図の題のすぐ下に
    自分の組として書かれる。本体の特記の組には題が付かない（本体の題は図の下か図枠にある）。
    戻り値: [{"title": 題の文字 | None, "title_box": [x0, y0, x1, y1] | None, "header_box": [...],
              "lines": [行の文字], "default_slab": {"symbol", "source_text"} | None}]（座標は頁に対する割合）
    """
    lines = _line_boxes(_tokens(words or []))
    rows = sorted(((_note_text(unicodedata.normalize("NFKC", text)), left, right, y)
                   for text, left, right, y in lines), key=lambda item: (item[3], item[1]))
    headers = [row for row in rows if _NOTE_HEADER.search(row[0])]
    blocks: list[dict[str, Any]] = []
    for header, left, right, y in headers:
        # 組の行: 見出しの下に続き、行の頭が見出しの頭からずれすぎない行（次の見出しか、すき間で終わる）
        body: list[tuple[str, float, float, float]] = []
        last_y = y
        for row in rows:
            if row[3] <= y:
                continue
            if row[3] - last_y > NOTE_LINE_GAP or (_NOTE_HEADER.search(row[0]) and abs(row[1] - left) <= NOTE_INDENT):
                break
            if left - 0.01 <= row[1] <= left + NOTE_INDENT:
                body.append(row)
                last_y = row[3]
        block_right = max([right] + [row[2] for row in body])
        # 題: 見出しのすぐ上の行（同じ高さに分かれて入った文字はつなぐ）で、組の幅に重なり「図」を含む物
        above = [row for row in rows if y - NOTE_TITLE_REACH <= row[3] < y - 0.002
                 and row[2] > left and row[1] < block_right and not _NOTE_HEADER.search(row[0])]
        title = title_box = None
        if above:
            nearest = max(row[3] for row in above)
            parts = sorted((row for row in above if abs(row[3] - nearest) <= 0.004), key=lambda row: row[1])
            joined = "".join(row[0] for row in parts)
            if "図" in joined and len(joined) <= MAX_PLAN_TITLE_LINE + 8:
                title = joined
                title_box = [round(min(row[1] for row in parts), 4), round(nearest - 0.004, 4),
                             round(max(row[2] for row in parts), 4), round(nearest + 0.004, 4)]
        slab = None
        for row in [(header, left, right, y)] + body:
            match = _DEFAULT_SLAB.search(row[0])
            if match:
                slab = {"symbol": match.group(1), "source_text": match.group(0)}
                break
        blocks.append({"title": title, "title_box": title_box,
                       "header_box": [round(left, 4), round(y - 0.004, 4), round(right, 4), round(y + 0.004, 4)],
                       # 見出しの行は次の行と 1 行にまとまって入ることがある（岐阜 37 頁）ので、組の行に含める
                       "lines": [row[0][:60] for row in [(header, left, right, y)] + body][:12], "default_slab": slab})
    return blocks


def plan_notes(words: list[dict[str, Any]]) -> dict[str, Any]:
    """伏図の注記から、符号の無い床板・壁の符号と、梁の天端の高さの決まりを読む。

    戻り値:
      {"default_slab": {"symbol": "S15", "source_text": "スラブは、S15とする"} | None,
       "default_wall": {"symbol": "W18", "source_text": ...} | None,
       "beam_top": {"default": {"floor": "2F", "value_m": -0.01, "source_text": ...} | None,
                    "by_bracket": {"】": {"floor": "2F", "value_m": -0.5, "source_text": ...},
                                   ">": {"floor": None, "value_m": None, "source_text": ...}},
                    "by_value": {"floor": "2F", "source_text": ")内の値は、2FLからの梁天端を示す"}}}
    by_value は符号の後ろの丸括弧の数（「B1(-100)」）の基準。注記がある時だけ入る（floor: "" はその階の FL、
    None は FL でない基準〈SGL など〉）。
    同じ決まりが 2 通りに書かれている時（別の小さな図の注記など）は、その決まりを None にする（どちらか決められない）。
    既定の床板が 2 通りの時だけ、候補を "default_slab_candidates" に入れる（書かれた順）。そのうち題の付いた小さな図の
    特記の組にある物は "figure_slab_notes"（題・題の位置・組の行・符号）にも入れる（描き方の知識 59）。
    """
    slabs: dict[str, str] = {}
    walls: dict[str, str] = {}
    tops: dict[tuple[str, float], str] = {}
    brackets: dict[str, dict[tuple[str | None, float | None], str]] = {}
    values: dict[str, str] = {}
    for line in _lines(_tokens(words)):
        text = _note_text(line)
        for match in _TOP_VALUE_NOTE.finditer(text):
            values.setdefault(match.group(1), match.group(0))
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

    beam_top: dict[str, Any] = {
        "default": rule_of(tops),
        "by_bracket": {key: rule for key, found in brackets.items() if (rule := rule_of(found))}}
    if len(values) == 1:
        # 「( )内の値は、2FLからの梁天端を示す」: 符号の後ろの数の基準（2 通り書かれていれば決めない＝入れない）
        datum, source = next(iter(values.items()))
        fl = _FL_DATUM.fullmatch(datum)
        beam_top["by_value"] = {"floor": _floor_of(fl), "source_text": source}
    notes: dict[str, Any] = {"default_slab": single(slabs), "default_wall": single(walls), "beam_top": beam_top}
    if len(slabs) > 1:
        # 2 通りに書かれた既定の床板（別の小さな図の注記など）は決めない。候補は残し、読取が仮に採るかを決める（決定 22）
        notes["default_slab_candidates"] = [{"symbol": symbol, "source_text": source} for symbol, source in slabs.items()]
        # 2 通りのうち、題の付いた小さな図の特記の組にある物（描き方の知識 59・ER-DRW-40）。読取が、その図の区画にだけ当てる
        figures = [{"title": block["title"], "title_box": block["title_box"], "lines": block["lines"],
                    **block["default_slab"]}
                   for block in figure_note_blocks(words) if block["title"] and block["default_slab"]]
        if figures:
            notes["figure_slab_notes"] = figures
    return notes


def beam_top_for(notes: dict[str, Any] | None, label_text: str, floor_name: str | None) -> dict[str, Any] | None:
    """この符号の梁の天端の決まり。{"value_m": 階の床からの高さ, "source_text": 注記} か None。

    括弧つきの符号（【b70】・<b80>）は、その括弧の決まりを使う。括弧の決まりが数値でない時（水勾配による）と、
    注記が別の階の床を基準にしている時は None（値を入れない）。括弧の無い符号は既定の決まり。
    """
    rules = (notes or {}).get("beam_top") or {}
    label, value = split_top_value(label_text)
    if value is not None:
        # 符号の後ろの数（「B1(-100)」）は、その梁だけの天端。基準の注記が使えなければ入れない（既定にもしない）
        rule = rules.get("by_value")
        if not rule or rule.get("floor") is None:
            return None
        if rule["floor"] and (not floor_name
                              or floor_label(rule["floor"]) != floor_label(_norm(floor_name).upper())):
            return None
        return {"value_m": top_value_m(value), "source_text": f"{label}({value}): {rule['source_text']}"}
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


def beam_top_is_special(notes: dict[str, Any] | None, label_text: str, floor_name: str | None = None) -> bool:
    """括弧つきの符号で、天端を数値で決められないもの（「水勾配による」など、または決まりの書かれていない括弧）。
    符号の後ろに数のある符号（「B1(-100)」）で、数の基準の注記が無い・使えないものも入る。

    括弧・数は「天端がほかと違う」印なので、既定の高さを入れない（未解決のまま人が決める）。
    """
    if split_top_value(label_text)[1] is not None:
        return beam_top_for(notes, label_text, floor_name) is None
    text = _norm(label_text)
    closing = _BRACKET_KEYS.get(text[-1]) if text else None
    if closing is None:
        return False
    rule = (((notes or {}).get("beam_top") or {}).get("by_bracket") or {}).get(closing)
    return not rule or rule.get("value_m") is None


# ---------------------------------------------------------------------------- 括弧つきの梁の符号と、基準つきの天端の注記
# 2026-11-13（括弧つきの梁）: 岐阜薬科大学の構造図で、括弧つきの梁（天端がほかと違う印）の天端が既定の高さで入っていた。
#  - 縦書きの符号（この図面は下から上へ読む向き）では、括弧が符号の上下に別の語として入り、取込は括弧を落としていた
#    （基礎伏図の 57 か所・2 階伏図の【 】32 か所ほか）。縦に並んだ 2 つの符号の間では「><」が 1 語にまとまって入る
#  - 基礎伏図の注記は地盤（SGL）を基準に書かれ（「【 】付き符号の梁天端は、SGL-500とする」「1FL = SGL+150」）、
#    「◯FL±数値」だけを読む plan_notes では読めなかった
# ここには、括弧の拾い方（取込の candidate_labels と見張りの記録が同じ部品を使う）と、天端の注記を基準つきで読む部品を置く。
# 読めなかった天端の注記は文を残す（黙って既定の高さにしない。見張り watches/beam_tops.py が疑いにする）
BRACKET_OPEN_TO_CLOSE = {"<": ">", "≪": "≫", "【": "】", "[": "]", "(": ")", "〔": "〕"}
# 見た目の同じ括弧は同じ種類に数える（取込の _BRACKET_KEYS と同じ: 〈〉は＜＞、《》は≪≫）。＜＞［］（）は NFKC で <>[]() になる
_SAME_BRACKET = str.maketrans({"〈": "<", "〉": ">", "《": "≪", "》": "≫"})
BRACKET_KIND_BY_CLOSING = {close: opening + close for opening, close in BRACKET_OPEN_TO_CLOSE.items()}
_BRACKET_CHARS = frozenset(BRACKET_OPEN_TO_CLOSE) | frozenset(BRACKET_OPEN_TO_CLOSE.values()) | frozenset("〈〉《》")
_LABEL_WORD = re.compile(r"^([<≪【\[(〔]*)([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})([>≫】\])〕]*)$")
# 括弧と符号の語の間のすき間の上限（頁に対する割合。A1 で紙の上の約 3mm。岐阜の実測は 0〜1.7‰）
BRACKET_GAP = 0.004
# 梁の形の符号（大梁 G・小梁 b・基礎梁 FG・FB・Fb・小梁 sb・片持ち梁 CG・壁梁 WG など）。床板 S・壁 W・柱 C・基礎 F は入れない
BEAM_LIKE_SYMBOL = re.compile(r"^(?:c?F[GBb]|[A-Za-z]{0,2}[GBb])\d{1,3}[A-Za-z]{0,2}$")


def _same(text: str) -> str:
    return text.translate(_SAME_BRACKET)


def bracket_glyph_words(words: list[dict[str, Any]] | None) -> list[tuple[frozenset[str], tuple[float, float, float, float]]]:
    """括弧の字だけでできた語（「【」「】」「><」「】【」）の、括弧の字（同じ見た目の括弧はそろえる）と位置"""
    found = []
    for word in words or []:
        text = _norm(word.get("text")).replace(" ", "")
        box = word.get("bbox_2d")
        if text and set(text) <= _BRACKET_CHARS and isinstance(box, (list, tuple)) and len(box) == 4:
            found.append((frozenset(_same(text)), tuple(float(v) for v in box)))
    return found


def label_brackets(text: str, box, glyphs: list[tuple[frozenset[str], tuple[float, float, float, float]]]) -> str | None:
    """符号の語に付く括弧の種類（"【】"・"<>"・"≪≫" など）。無ければ None。

    語に付いた括弧と、すぐ左右（横書き）・すぐ上下（縦書き）の括弧だけの語を見る。縦書きは上から読む図面と下から読む
    図面がある（岐阜は下から上で、開き括弧が符号の下）ので、開きと閉じはどちらの側でもよい。開きと閉じが符号を挟んで
    向かい合う時だけ返す（片方だけ・離れた括弧・種類が 1 つに決まらない並びは None。推測しない）
    """
    match = _LABEL_WORD.match(_same(_norm(text).replace(" ", "")))
    if not match:
        return None
    lead, _symbol, tail = match.groups()
    if lead and tail:
        return lead[-1] + tail[0] if BRACKET_OPEN_TO_CLOSE.get(lead[-1]) == tail[0] else None
    x0, y0, x1, y1 = (float(v) for v in box)
    attached = set(lead) | set(tail)   # 語に付いた片方の括弧は、どちらの側にもあるとみる（向きは文字だけでは分からない）
    for horizontal in (True, False):
        before, after = set(attached), set(attached)
        for chars, (bx0, by0, bx1, by1) in glyphs:
            if horizontal:
                if abs((by0 + by1) - (y0 + y1)) / 2 > max(y1 - y0, by1 - by0) * 0.6:
                    continue
                gap_before, gap_after = x0 - bx1, bx0 - x1
            else:
                if abs((bx0 + bx1) - (x0 + x1)) / 2 > max(x1 - x0, bx1 - bx0) * 0.6:
                    continue
                gap_before, gap_after = y0 - by1, by0 - y1
            if -0.001 <= gap_before <= BRACKET_GAP:
                before |= chars
            if -0.001 <= gap_after <= BRACKET_GAP:
                after |= chars
        kinds = {opening + close for opening, close in BRACKET_OPEN_TO_CLOSE.items()
                 if (opening in before and close in after) or (opening in after and close in before)}
        if len(kinds) == 1:
            return kinds.pop()
    return None


def bracketed_labels(words: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """頁の括弧つきの梁の符号: [{"k": 括弧の種類, "s": 符号, "x": 中心 x, "y": 中心 y}]（位置は頁に対する割合）。

    位置は符号の語の中心。取込が部材の記録に残す符号の文字の位置（input_evidence.label）と同じなので、見張りは部材と
    1 本ずつ突き合わせられる（同じ符号が括弧つきと括弧なしの両方で使われる図面がある。岐阜の 2 階の b70）
    """
    glyphs = bracket_glyph_words(words)
    found: list[dict[str, Any]] = []
    for word in words or []:
        text = _norm(word.get("text")).replace(" ", "")
        box = word.get("bbox_2d")
        if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        match = _LABEL_WORD.match(_same(text))
        if not match or not BEAM_LIKE_SYMBOL.match(match.group(2)):
            continue
        if not glyphs and not (match.group(1) or match.group(3)):
            continue
        kind = label_brackets(text, box, glyphs)
        if kind:
            x0, y0, x1, y1 = (float(v) for v in box)
            found.append({"k": kind, "s": match.group(2), "x": round((x0 + x1) / 2, 4), "y": round((y0 + y1) / 2, 4)})
    return found


def bracketed_symbols(words: list[dict[str, Any]] | None) -> dict[str, dict[str, int]]:
    """頁の括弧つきの梁の符号の数 {"【】": {"FG4B": 10}, "<>": {"FG3A": 6}}"""
    counts: dict[str, dict[str, int]] = {}
    for label in bracketed_labels(words):
        bucket = counts.setdefault(label["k"], {})
        bucket[label["s"]] = bucket.get(label["s"], 0) + 1
    return counts


# 基準: 「2FL」「RFL」「B1FL」「FL」（その階）・「SGL」「GL」・「2SL」「SL」（スラブの高さ。FL との関係の注記で解く）
_DATUM = r"((?:B?\d{1,2}|[A-Z]{1,3})?FL|SGL|GL|(?:B?\d{1,2}|[A-Z]{1,3})?SL)"
_SIGNED = r"([+\-±])(\d[\d,]*)"
_TOP_SUBJECT = r"(基礎梁|地中梁|大梁および小梁|大梁・小梁|大梁及び小梁|大梁|小梁|梁)"
_BRACKET_MARK = r"([>≫】\])〕〉》])(?:付き|付|内の|印の)?(?:符号|記号)?の?"
_TOP_IS = r"(?:の)?天端(?:は、?|=)"
_TOP_DEFAULT_RULE = re.compile(r"(?<!鉄骨)(?<!骨)" + _TOP_SUBJECT + _TOP_IS + _DATUM + r"(?:" + _SIGNED + r")?(?![A-Za-z\d])")
_TOP_BRACKET_RULE = re.compile(_BRACKET_MARK + _TOP_SUBJECT + r"?" + _TOP_IS + _DATUM + r"(?:" + _SIGNED + r")?(?![A-Za-z\d])")
# 符号を名指しした天端（「梁天端はcb150a:2SL-450」）。公開環境の基準の案件の図面の大庇伏図の書き方（2026-11-13）
# 2 行目からは「梁天端は」を省いて「cb150b:2SL-280(元端)」とだけ書かれる
_TOP_SYMBOL_RULE = re.compile(_TOP_SUBJECT + r"?(?:" + _TOP_IS + r")?([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})[:]" + _DATUM
                              + r"(?:" + _SIGNED + r")?(?![A-Za-z\d])")
_TOP_SLAB_RULE = re.compile(r"(?:" + _BRACKET_MARK + r")?" + _TOP_SUBJECT + r"?" + _TOP_IS + r"スラブ(下端|天端)")
# 括弧の天端に触れているが、上の形に読めない注記（「>付き符号の梁天端は、水勾配による」）
_BRACKET_TOP_MENTION = re.compile(_BRACKET_MARK + r"[^。]{0,12}?天端[^。]{0,30}")
_DATUM_RELATION = re.compile(_DATUM + r"=" + _DATUM + _SIGNED)
# 符号の後ろの丸括弧の数の基準（「4.( )内の値は、2FLからの梁天端を示す。」「( )内は、3FLからの梁天端を示す。」）。
# 「(」は離れた別の語に入るので「)」から読む。鉄骨梁の同じ形の注記（「…2FLからの鉄骨梁天端を示す」）は読まない
_TOP_VALUE_NOTE = re.compile(r"[)）]内(?:の値|の数値|の数字)?は、?" + _DATUM + r"からの" + _TOP_SUBJECT + r"天端を示す")
_STEEL_VALUE_NOTE = re.compile(r"[)）]内(?:の値|の数値|の数字)?は、?" + _DATUM + r"からの鉄骨(?:大梁|小梁|梁)天端を示す")
# 梁の天端に触れた文（「…梁天端は、水勾配による」「梁は天端…」）。断面図の高さの名前（「基礎梁天端」だけ）は数えない。
# 鉄骨梁の天端（型枠の対象外）は数えない
# 「天端深さ」「天端高さ」「天端レベル」（凡例で符号ごとの深さを書く図面がある。「FG2 h-200／設計GLからの地中梁天端深さ」）も数える
_TOP_MENTION = re.compile(r"(?<!鉄骨)(?<!骨)梁.{0,10}天端(?:は|=|深さ|高さ|レベル)|(?<!鉄骨)(?<!骨)梁は.{0,4}天端")
MAX_TOP_NOTE_TEXT = 80
MAX_UNPARSED_TOP_NOTES = 10
# 決まりの主語 → 部材の種類
SUBJECT_TYPES = {"基礎梁": ("FGB",), "地中梁": ("FGB",), "大梁": ("GIR",), "小梁": ("BEM",),
                 "大梁および小梁": ("GIR", "BEM"), "大梁・小梁": ("GIR", "BEM"), "大梁及び小梁": ("GIR", "BEM"),
                 "梁": ("GIR", "BEM", "FGB")}


# ---------------------------------------------------------------------------- 符号の後ろの丸括弧の数（描き方の知識 39）
# 2026-11-20: 岐阜の 2〜R 階の伏図は、天端がほかと違う梁を「B1(-100)」と 1 語で書き、注記「( )内の値は、2FLからの梁天端を
# 示す。」で数の基準を示す。取込の符号の形にも見張りの数えにも合わず、41 語が件数も
# 残さず落ちていた（反省 28）。語から数を外して符号として扱い、数は天端の値として残す（黙って既定の天端にしない）
_TOP_VALUE_SUFFIX = re.compile(rf"^({_OPEN}?{SYMBOL_CORE}{_CLOSE}?)\(([+\-±]?\d[\d,]*)\)$")


def split_top_value(text: Any) -> tuple[str, str | None]:
    """「B1(-100)」→ ("B1", "-100")。符号の後ろに丸括弧の数が無ければ (文字, None)（全角・「−」の揺れはそろえる）"""
    normalized = _norm(text)
    match = _TOP_VALUE_SUFFIX.match(normalized.replace(" ", "").translate(_DASHES))
    if not match:
        return normalized, None
    return match.group(1), match.group(2)


def top_value_m(value: str) -> float:
    """符号の後ろの数「-100」「+50」「±0」「1,200」→ m（符号の無い数は上向き）"""
    sign = value[0] if value[:1] in ("+", "-", "±") else "+"
    return _signed_m(sign, value.lstrip("+-±"))


def _signed_m(sign: str | None, digits: str | None) -> float:
    if not digits:
        return 0.0
    value = float(digits.replace(",", "")) / 1000.0
    return -value if sign == "-" else value


def _kind_of(closing: str) -> str | None:
    return BRACKET_KIND_BY_CLOSING.get(_same(closing))


def beam_top_notes(words: list[dict[str, Any]] | None) -> dict[str, Any]:
    """頁の注記の、梁の天端の決まりを基準つきで読む（基準の高さへの換算は datum_elevation）。

    戻り値（読めた物だけ・空の項目は省く）:
      {"default": [{"subject": "基礎梁", "datum": "SGL", "offset_m": -0.25, "text": ...}],
       "brackets": {"【】": {"datum": "SGL", "offset_m": -0.5, "text": ...}},
       "bracket_texts": {"<>": "<>付き符号の梁天端は、水勾配による"},       ← 数値に読めなかった括弧の決まり
       "symbols": [{"symbol": "cb150a", "datum": "2SL", "offset_m": -0.45, "text": ...}],
       "slab": [{"subject": "小梁", "bracket": None, "ref": "下端", "text": "小梁天端=スラブ下端とする"}],
       "relations": [{"left": "1FL", "right": "SGL", "offset_m": 0.15, "text": "1FL=SGL+150"}],
       "value": {"datum": "2FL", "subject": "梁", "text": ")内の値は、2FLからの梁天端を示す"},  ← 符号の後ろの数の基準
       "unparsed": ["大梁および小梁天端は、水勾配による。"]}
    同じ括弧・同じ符号に別々の決まりが書かれている時は、どちらとも決めず読めなかった物に回す
    """
    defaults: list[dict[str, Any]] = []
    brackets: dict[str, list[dict[str, Any]]] = {}
    bracket_texts: dict[str, str] = {}
    symbols: dict[str, list[dict[str, Any]]] = {}
    slabs: list[dict[str, Any]] = []
    relations: list[dict[str, Any]] = []
    unparsed: list[str] = []
    values: dict[str, dict[str, Any]] = {}
    for line in _lines(_tokens(words or [])):
        text = _note_text(line)
        used = False
        for match in _TOP_VALUE_NOTE.finditer(text):
            values.setdefault(match.group(1), {"datum": match.group(1), "subject": match.group(2),
                                               "text": match.group(0)[:MAX_TOP_NOTE_TEXT]})
            used = True
        # 「)内の値は…梁天端」を括弧つきの符号の決まりとして読まない（鉄骨梁の同じ形の注記も。型枠の対象外）
        text = _STEEL_VALUE_NOTE.sub("", _TOP_VALUE_NOTE.sub("", text))
        for match in _TOP_BRACKET_RULE.finditer(text):
            closing, _subject, datum, sign, digits = match.groups()
            kind = _kind_of(closing)
            if kind:
                brackets.setdefault(kind, []).append({"datum": datum, "offset_m": _signed_m(sign, digits),
                                                      "text": match.group(0)[:MAX_TOP_NOTE_TEXT]})
                used = True
        rest = _TOP_BRACKET_RULE.sub("", text)
        for match in _TOP_SYMBOL_RULE.finditer(rest):
            _subject, symbol, datum, sign, digits = match.groups()
            symbols.setdefault(symbol, []).append({"symbol": symbol, "datum": datum, "offset_m": _signed_m(sign, digits),
                                                   "text": match.group(0)[:MAX_TOP_NOTE_TEXT]})
            used = True
        rest = _TOP_SYMBOL_RULE.sub("", rest)
        for match in _TOP_DEFAULT_RULE.finditer(rest):
            subject, datum, sign, digits = match.groups()
            defaults.append({"subject": subject, "datum": datum, "offset_m": _signed_m(sign, digits),
                             "text": match.group(0)[:MAX_TOP_NOTE_TEXT]})
            used = True
        for match in _TOP_SLAB_RULE.finditer(text):
            closing, subject, ref = match.groups()
            slabs.append({"subject": subject or "梁", "bracket": _kind_of(closing) if closing else None,
                          "ref": ref, "text": match.group(0)[:MAX_TOP_NOTE_TEXT]})
            used = True
        for match in _BRACKET_TOP_MENTION.finditer(text):
            kind = _kind_of(match.group(1))
            if kind and kind not in brackets and not any(s["bracket"] == kind for s in slabs):
                bracket_texts.setdefault(kind, match.group(0)[:MAX_TOP_NOTE_TEXT])
                used = True
        for match in _DATUM_RELATION.finditer(text):
            left, right, sign, digits = match.groups()
            if left != right:
                relations.append({"left": left, "right": right, "offset_m": _signed_m(sign, digits),
                                  "text": match.group(0)[:MAX_TOP_NOTE_TEXT]})
        if not used and _TOP_MENTION.search(text) and len(unparsed) < MAX_UNPARSED_TOP_NOTES:
            unparsed.append(text[:MAX_TOP_NOTE_TEXT])
    result: dict[str, Any] = {}
    single: dict[str, dict[str, Any]] = {}
    for kind, rules in brackets.items():
        if len({(rule["datum"], rule["offset_m"]) for rule in rules}) == 1:
            single[kind] = rules[0]
        else:
            bracket_texts[kind] = f"{kind} の天端の決まりが {len(rules)} 通り書かれている"
    named: list[dict[str, Any]] = []
    for symbol, rules in symbols.items():
        if len({(rule["datum"], rule["offset_m"]) for rule in rules}) == 1:
            named.append(rules[0])
        elif len(unparsed) < MAX_UNPARSED_TOP_NOTES:
            unparsed.append(f"{symbol} の天端の決まりが {len(rules)} 通り書かれている")
    value_rule = None
    if len(values) == 1:
        value_rule = next(iter(values.values()))
    elif values and len(unparsed) < MAX_UNPARSED_TOP_NOTES:
        unparsed.append(f"( )内の値の基準が {len(values)} 通り書かれている（{'・'.join(values)}）")
    for key, value in (("default", defaults), ("brackets", single), ("bracket_texts", bracket_texts), ("symbols", named),
                       ("value", value_rule), ("slab", slabs), ("relations", relations), ("unparsed", unparsed)):
        if value:
            result[key] = value
    return result


_FL_DATUM = re.compile(r"(B?\d{1,2}|[A-Z]{1,3})?FL")
_SL_DATUM = re.compile(r"(B?\d{1,2}|[A-Z]{1,3})?SL")


def _floor_of(match: re.Match | None) -> str | None:
    """「2FL」「2SL」→「2F」・「RFL」→「RF」・番号の無い「FL」「SL」→ "" （その階）。形が違えば None"""
    if match is None:
        return None
    return f"{match.group(1)}F" if match.group(1) else ""


def datum_elevation(datum: str, relations: list[dict[str, Any]] | None, floors: dict[str, float],
                    own: float | None = None) -> float | None:
    """基準（「2FL」「SGL」「RFL」「FL」「2SL」）の絶対の高さ（m）。解けなければ None（推測しない）。

    floors は階の名前（"1F"・"RF"・"基礎"）→ 階の高さ。own はその頁の階の高さ（番号の無い「FL」「SL」に使う）。
    FL の基準はその階の高さ。ほかの基準は注記の関係を 1 段だけたどる: 「1FL = SGL+150」→ SGL = 1FL−0.15、
    「SL=FL-25」（番号の無い関係）→ 2SL = 2FL−0.025
    """
    fl = _FL_DATUM.fullmatch(datum)
    if fl:
        label = _floor_of(fl)
        return own if label == "" else floors.get(label)
    sl = _SL_DATUM.fullmatch(datum)
    for relation in relations or []:
        left, right, offset = str(relation.get("left") or ""), str(relation.get("right") or ""), relation.get("offset_m")
        if offset is None:
            continue
        # left = right + offset。両方の向きで「this = other + value」として見る
        for this, other, value in ((left, right, float(offset)), (right, left, -float(offset))):
            generic_sl = bool(sl) and this != datum and _SL_DATUM.fullmatch(this) is not None \
                and _floor_of(_SL_DATUM.fullmatch(this)) == ""
            if this != datum and not generic_sl:
                continue
            base = _FL_DATUM.fullmatch(other)
            if base is None:
                continue
            label = _floor_of(base)
            if label == "":
                # 番号の無い FL との関係。番号の無い SL の関係（SL=FL-25）は、求める基準の階（2SL → 2F）に当てはめる
                label = _floor_of(sl) if generic_sl else ""
            elif generic_sl:
                continue     # 「SL=2FL-25」のように階を名指しした関係は、ほかの階の SL に当てはめない
            height = own if label == "" else floors.get(label)
            if height is not None:
                return round(height + value, 4)
    return None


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
