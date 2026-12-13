"""図面の文字の手がかり（計画の追記 9 の段 2・2026-11-12）。

頁の文字の全文は残していない（取込は読んだら捨てる）。見張りが「階段・パラペット・設備基礎・EV・デッキ…」が
図面に描かれているかを判断できるように、図面を保管した時（と、画面の「図面の文字を読む」）に、頁ごとの
手がかりの言葉の有無・図名・階の高さの注記だけを、案件の設定の保護するキー drawing_words に残す（小さく保つ）。
- AI を使わない（PDF の文字の層だけ・費用 0）。文字の層の無い頁（画像の図面）は「読めない頁」として残す
- 図面ごとに中身の指紋（sha256）を持つ。図面が差し替わったら古い記録は使わない（見張りは「未読」として扱う）
- 全文は残さない。残すのは、手がかりの種類の名前・図名（図枠の欄）・「2FL=1FL+5,000」の注記と、下の版 2 の物
- 版 2（2026-11-13・括弧つきの梁）: 括弧つきの梁の符号（brackets。[括弧の種類, 符号, 中心 x, 中心 y]・頁に対する割合）と、
  梁の天端の注記（top_notes。基準つきの決まり・名指しの符号・スラブ基準・「1FL = SGL+150」の関係・読めなかった文）を
  足した。位置は、取込が部材に残す符号の文字の位置と同じで、見張り（beam_tops）が部材と 1 本ずつ突き合わせるのに使う。
  版 1 の記録は「未読」として読み直す
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import accumulate
import re
import unicodedata
from typing import Any, Iterable

SETTING_WORDS = "drawing_words"
# 図面ごとの最新の読む依頼（BackgroundTask の id・2026-11-18 残作業 03 §4 の 3 の前半）。新しく頼んだ時だけ書き換え、
# 同じ仕事を返す時は変えない。保存の直前に照らし、古い依頼の遅い成功・失敗で新しい記録を上書きしない。
# 案件の設定の保護するキー（設定の保存で書けない・応答に出さない）
SETTING_OWNERS = "drawing_words_owner"
WORDS_VERSION = 5   # 版 3（2026-11-13）: 床板の天端の凡例（網掛け）を頁ごとに残す（slab_legend）。
                    # 版 4（同日）: 升目をその升目の中の線だけで決める・凡例のほかの天端の注記（notes）・見出しの位置
                    # 版 5（同日・1 階の床の段）: 床の無い所の手がかりの位置（floor_cues）と、伏図の床板の既定の符号
                    # （slab_default）。床の候補の見張り（floor_fill）が区画ごとに使う
MAX_FLOOR_CUES = 300  # 頁ごとに残す手がかりの位置の数の上限（超えた数は floor_cues_omitted に残す）
MAX_UPSTAND_NOTES = 6
UPSTAND_WORDS = re.compile(r"増打|増し打|打増|ふかし|フカシ|立上り|立ち上り|立上がり")
# 床の無い所の手がかり（区画の中か近くにあれば、床板を足す推奨を付けずに聞く・壁打ちの決め 2026-11-13）。
# 注記の文（「…を示す」「…とする」）と長い語は拾わない（注記の欄の文で区画を疑わない）
FLOOR_CUES: tuple[tuple[str, str, re.Pattern], ...] = (
    ("stairs", "階段", re.compile(r"階段")),
    ("elevator", "EV", re.compile(r"(?<![A-Za-z])E\.?V(?![A-Za-z])|エレベータ|昇降機")),
    ("void", "吹抜", re.compile(r"吹き?抜")),
    ("pit", "ピット・釜場", re.compile(r"ピット|釜場")),
    ("opening", "開口", re.compile(r"開口")),
    ("dirt", "土間", re.compile(r"土間")),
    ("shaft", "シャフト", re.compile(r"(?<![A-Za-z])E?[DP]S(?![A-Za-z])")),
)
FLOOR_CUE_LABELS = {key: label for key, label, _pattern in FLOOR_CUES}
TASK_NAME_PREFIX = "watch-words-"
MAX_TITLE = 40
MAX_TITLE_FLOORS = 8
MAX_SUB_PLANS = 6
MAX_LEVEL_OFFSETS = 6
MAX_PAGE_SYMBOLS = 400   # 伏図の頁ごとに残す符号の種類の数の上限（超えた数は symbols_omitted に残す）
MAX_CALLOUTS = 20
MAX_LEVELS = 30
MAX_BRACKET_LABELS = 400  # 頁ごとに残す括弧つきの符号の数の上限（設定を小さく保つ。超えた数は brackets_omitted に残す）
# 処理担当の仕事の時間の上限（1 時間）を超えて「実行中」の行は、止まった行（その間に進みの報告が無くても待つ）
STUCK_MINUTES = 61
PDFTOTEXT_TIMEOUT_SECONDS = 900
UPLOAD_TASK_SUFFIX = "-upload"  # 図面を保管した時の、その図面だけを読む仕事（全部を読む仕事と分ける）


@dataclass(frozen=True)
class Cue:
    """手がかりの言葉の種類"""
    key: str
    label: str
    pattern: re.Pattern


# 文字は NFKC にそろえてから探す（全角の「ＥＶ」も EV になる）。EV は英字に挟まれたもの（ELEVATION など）を除く
CUES: tuple[Cue, ...] = (
    Cue("stairs", "階段", re.compile(r"階段")),
    Cue("parapet", "パラペット", re.compile(r"パラペット")),
    Cue("upstand", "立上り", re.compile(r"立ち?上が?り")),
    Cue("elevator", "エレベーター", re.compile(r"(?<![A-Za-z])E\.?V(?![A-Za-z])|エレベータ|昇降機")),
    Cue("equipment_base", "設備基礎", re.compile(r"(?:設備|機械|機器|架台)基礎")),
    Cue("deck", "デッキ", re.compile(r"デッキ")),
    Cue("insulation_form", "断熱兼用型枠", re.compile(r"断熱.{0,6}型枠|型枠.{0,6}断熱|打込.{0,3}断熱|ピットワーク")),
    Cue("exposed", "打放", re.compile(r"(?<!化粧)打ち?放し?")),
    Cue("decorative", "化粧打放", re.compile(r"化粧打ち?放")),
    Cue("box_out", "箱抜", re.compile(r"箱抜")),
    Cue("slit", "構造スリット", re.compile(r"スリット")),
)
CUE_LABELS = {cue.key: cue.label for cue in CUES}

# 設備基礎の注記の寸法（2026-11-22 第 72 回・C5 の設備基礎の寸法を聞く場所）。意匠の平面詳細図は「設備基礎」の語の下の行に
# 「600x600xH600」（幅×奥行×高さ mm）や「H200」（高さだけ）を書く（描き方の知識 46）。見張りが質問の推奨の答えに添える。
# 読んだ印は記録の equipment_reader（無い記録は、図面の文字を読み直すと寸法が入る。版は上げない＝ほかの手がかりを未読にしない）
EQUIPMENT_READER = 1
EQUIPMENT_HEAD = re.compile(r"(?:設備|機械|機器|架台)基礎")
EQUIPMENT_SPEC = re.compile(r"(?<![0-9])([0-9]{2,5})\s*[x×X*]\s*([0-9]{2,5})\s*[x×X*]\s*H\s*=?\s*([0-9]{2,5})(?![0-9])")
EQUIPMENT_HEIGHT = re.compile(r"(?<![A-Za-z0-9])H\s*=?\s*([0-9]{2,5})(?![0-9])")
EQUIPMENT_NOTE_LINES = 2.5      # 語の下の何行分までを同じ注記の塊とみるか（語の高さの倍数）
EQUIPMENT_HEAD_MAX = 12         # これより長い語（「屋内設備機械基礎(ベタ基礎)」の見出しや注記の文）は頭にしない
MAX_EQUIPMENT_NOTES = 60        # 頁ごとに残す注記の数の上限（超えた数は equipment_omitted に残す）

# 頁の中に描かれた断面の図の題（2026-11-23 決定 16・反省の台帳 42）。小さな建物は、基礎伏図の頁の余白に断面 A-A〜C-C を描き、
# 基礎梁の上の腰壁・立上りをそこにだけ描く（描き方の知識 49）。取込は断面の図を読まないので、見張り（plan_sections）が
# 「断面の図があるのに壁が 0 枚」を聞く材料に、題の名前だけを残す。「A-A断面」「B-B 断面図」「断面 C-C」と、縦書きで
# 「A-」が落ちた「A断面」を読む（記号 1 文字＋断面）。「断面リスト」「断面表」（部材の寸法の表）は図ではないので読まない。
# 読んだ印は記録の section_views_reader（無い記録は、図面の文字を読み直すと題が入る。版は上げない）
SECTION_VIEWS_READER = 1
SECTION_HEADING_READER = 1   # 数字・縦組み・題の文字の位置。旧版の題自体は使い続ける
from .footing_dims import DIM_PAIRS_READER, dim_pairs_stale  # noqa: E402 — 寸法線の組の読んだ印（読みの部品と同じ所に置く）
# 「1-1」や「A-A′」は同じ記号の対だけ。単独の数字・S-1-1 の末尾・A-B の B は使わない。
_HEADING_SIGNS = str.maketrans({**dict.fromkeys("‐‑‒–—―−ー~〜", "-"), **dict.fromkeys("′’ʼ", "'")})
SECTION_VIEW_TITLE = re.compile(
    r"(?<![A-Za-z0-9.,/×+-])(?:([A-Z]|[0-9]{1,2})'?-\1'?|([A-Z]))断面図?"
    r"|断面図?([A-Z]|[0-9]{1,2})'?-\3'?(?![A-Za-z0-9'.,/×+-])")
_HEADING_SEPARATOR = re.compile(r"[A-Z]{1,3}-[0-9]{1,4}|(?:S(?:CALE)?[:=]?)?1[/:][0-9]{1,4}", re.IGNORECASE)
_DRAWING_NO = re.compile(r"(?:図番|図面番号|図面No\.?)[:=]?$", re.IGNORECASE)
_NOT_SECTION_TITLE = re.compile(r"リスト|表|一覧|番号|欠損|寸法|形状|性能|積|係数|を?参照|による|とする")
MAX_SECTION_VIEWS = 12
MAX_SECTION_VIEW_BOXES = 24


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def page_record(words: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """1 頁の手がかり。文字の層が無い頁は None（読めない頁）"""
    from src.services.drawing_text_reading import (
        _lines, _tokens, beam_top_notes, bracketed_labels, level_notes, page_title, plan_notes,
    )

    if not words:
        return None
    tokens = _tokens(words)
    lines = [_norm(line).replace(" ", "") for line in _lines(tokens)]
    # 行に戻した文字（語が分かれて入った「階」「段」をつなぐ）と、語ごとの文字（英字の「EV PIT」が行で「EVPIT」に
    # つながって EV と見えなくなるのを防ぐ）の両方で探す
    text = "\n".join(lines) + "\n" + "\n".join(_norm(word.get("text")) for word in words)
    cues = [cue.key for cue in CUES if cue.pattern.search(text)]
    title = page_title(words)
    levels = {label: note for label, (_lower, _offset, note) in level_notes(words).items()}
    record: dict[str, Any] = {}
    if cues:
        record["cues"] = cues
    if title:
        record["title"] = _norm(title)[:MAX_TITLE]
    if levels:
        record["levels"] = dict(list(levels.items())[:MAX_LEVELS])
    labels = bracketed_labels(words)
    if labels:
        record["brackets"] = [[label["k"], label["s"], label["x"], label["y"]] for label in labels[:MAX_BRACKET_LABELS]]
        if len(labels) > MAX_BRACKET_LABELS:
            record["brackets_omitted"] = len(labels) - MAX_BRACKET_LABELS   # 黙って捨てない（見張りが聞く側に回す）
    notes = beam_top_notes(words)
    if notes:
        record["top_notes"] = notes
    default_slab = plan_notes(words).get("default_slab")
    if default_slab:
        record["slab_default"] = {"symbol": default_slab["symbol"], "text": _norm(default_slab["source_text"])[:40]}
    # 増打ちの文（基礎梁と床板の間の質問の根拠・確かめる頁を名指しする）。頁ごとに最大 MAX_UPSTAND_NOTES 行
    upstand = [line[:60] for line in lines if UPSTAND_WORDS.search(line)]
    if upstand:
        record["upstand_notes"] = upstand[:MAX_UPSTAND_NOTES]
    marks = floor_cue_marks(words)
    if marks:
        record["floor_cues"] = marks[:MAX_FLOOR_CUES]
        if len(marks) > MAX_FLOOR_CUES:
            record["floor_cues_omitted"] = len(marks) - MAX_FLOOR_CUES   # 黙って捨てない（見張りが聞く側に回す）
    equipment = equipment_notes(words)
    if equipment:
        record["equipment"] = equipment[:MAX_EQUIPMENT_NOTES]
        if len(equipment) > MAX_EQUIPMENT_NOTES:
            record["equipment_omitted"] = len(equipment) - MAX_EQUIPMENT_NOTES   # 黙って捨てない
    record.update(_section_headings(tokens))
    # 寸法線の 2 つの数の組（2026-11-24・決定 16・描き方の知識 52）。見張り「独立基礎の縦横と伏図の寸法線」が使う。
    # 図名の文字が無い伏図の頁（小さな建物の基礎伏図）もあるので、伏図かどうかに関わらず全部の頁で残す（頁の役割と
    # 部材の頁は見張りの側で合わせる）
    from .footing_dims import dimension_pairs

    record.update(dimension_pairs(words))
    record.update(plan_page_extras(words, title))
    return record


def plan_page_extras(words: list[dict[str, Any]], title: str | None) -> dict[str, Any]:
    """伏図の頁の階の手がかりと符号（2026-11-14・頁の 2 つ目の階を黙って落とさない）。

    - title_floors: 図名に階が 2 つ以上ある時の全部の階（「R階伏図・PHR階伏図」→ RF・PHRF。取込は最初の階だけ）
    - sub_plans: 図枠の図名に無い、頁の中の伏図の題（「PHR階伏図」）とその階
    - level_offsets: 基準の階からの差で書いた床の高さの注記（「スラブ天端レベルは、RFL+4,000」）
    - symbols / callouts: 伏図の頁に書かれた部材の符号の語の数と、1 か所の注記で多数を示す書き方（「片持梁:cb50A」）。
      見張りが、符号の表にあって頁に書かれているのに部材が 0 本の符号を聞く
    - plan_extras: この版の手がかりを読んだ印（無い記録は、図面の文字を読み直すと手がかりが入る）
    """
    from src.services.drawing_text_reading import (
        level_offset_notes, page_symbols, plan_titles_in_page, title_floors,
    )

    extras: dict[str, Any] = {}
    plain_title = _norm(title or "").replace(" ", "")
    floors_in_title = title_floors(plain_title) if plain_title else []
    if len(floors_in_title) > 1:
        extras["title_floors"] = floors_in_title[:MAX_TITLE_FLOORS]
    sub_plans = []
    for sub in plan_titles_in_page(words):
        if sub == plain_title:
            continue   # 図枠の図名と同じ題（図名の行そのもの）は、図名の階で数える。図名の一部の文字と同じだけの題
                       # （「PHR階伏図」の中の「R階伏図」・「12階伏図」の中の「2階伏図」）は飛ばさない。図名の階は次の行で除く
        floors = [f for f in title_floors(sub) if f not in floors_in_title]
        if floors:
            sub_plans.append({"title": sub[:MAX_TITLE], "floors": floors[:MAX_TITLE_FLOORS]})
    if sub_plans:
        extras["sub_plans"] = sub_plans[:MAX_SUB_PLANS]
    is_plan = "伏図" in plain_title or bool(sub_plans)
    if not is_plan:
        return extras
    offsets = level_offset_notes(words)
    if offsets:
        extras["level_offsets"] = offsets[:MAX_LEVEL_OFFSETS]
    counts, callouts = page_symbols(words)
    if counts:
        ordered = sorted(counts.items())
        extras["symbols"] = dict(ordered[:MAX_PAGE_SYMBOLS])
        if len(ordered) > MAX_PAGE_SYMBOLS:
            extras["symbols_omitted"] = len(ordered) - MAX_PAGE_SYMBOLS   # 黙って捨てない
    if callouts:
        extras["callouts"] = callouts[:MAX_CALLOUTS]
    extras["plan_extras"] = 1
    return extras


def _heading_text(value: str) -> str:
    # 図番と縮尺が別の語なら題につなげない。語の中にある「S-1-1断面図」の末尾は拾わない。
    words = _norm(value).translate(_HEADING_SIGNS).split()
    return "".join("|" if _HEADING_SEPARATOR.fullmatch(word) else word for word in words)


def _section_matches(line: str):
    for match in SECTION_VIEW_TITLE.finditer(line):
        if _DRAWING_NO.search(line, 0, match.start()) or _NOT_SECTION_TITLE.match(line, match.end()):
            continue
        mark = match.group(1) or match.group(2) or match.group(3)
        yield f"{mark}-{mark}", match


def section_views(lines: Iterable[str]) -> list[str]:
    """頁の中の断面の題を「A-A」「1-1」の形にそろえる（重ねない・行の順）。"""
    return list(dict.fromkeys(name for line in lines for name, _ in _section_matches(_heading_text(line))))


_Token = tuple[str, float, float, float, float]   # drawing_text_reading._tokens の文字、中心 x・y、幅、高さ


def _heading_lines(tokens: list[_Token], vertical: bool):
    """題に使った語の位置を残したまま、同じ行または縦書きの列の近い語だけをつなぐ。"""
    along, across = (2, 1) if vertical else (1, 2)
    rows: list[list[_Token]] = []
    for token in sorted(tokens, key=lambda t: (t[across], t[along])):
        tolerance = max(0.003, min(0.006, token[across + 2] * 0.6))
        if not rows or token[across] - rows[-1][0][across] > tolerance:
            rows.append([])
        rows[-1].append(token)
    for row in rows:
        if not any("断" in t[0] for t in row):
            continue
        run: list[_Token] = []
        end = 0.0
        for token in sorted(row, key=lambda t: t[along] - t[along + 2] / 2):
            if run and token[along] - token[along + 2] / 2 - end > 0.012:
                yield run
                run = []
            run.append(token)
            end = token[along] + token[along + 2] / 2
        yield run


def _section_headings(tokens: list[_Token]) -> dict[str, Any]:
    """題の文字を含む語の枠。断面図の外形や壁の位置には使わない。原文は保存しない。"""
    if not any("断" in t[0] for t in tokens):
        return {}
    tokens = [(_heading_text(t[0]), *t[1:]) for t in tokens]
    labels: dict[tuple[str, _Token], list[_Token]] = {}
    for vertical in (False, True):
        for line in _heading_lines(tokens, vertical):
            text = "".join(t[0] for t in line)
            if "断面" not in text:
                continue
            ends = list(accumulate(len(t[0]) for t in line))
            for name, match in _section_matches(text):
                start = bisect_right(ends, match.start())
                stop = bisect_left(ends, match.end()) + 1
                if vertical and stop == start + 1:
                    continue   # 単語だけなら横の行で確認済み。「A断面」「表」の一部を拾い直さない
                # 「A-」「A断面」に分かれた縦の題は、横に読んだ「A断面」と同じ位置。長い方を残す。
                anchor = line[bisect_right(ends, text.index("断", match.start(), match.end()))]
                key = (name, anchor)
                if stop - start > len(labels.get(key, [])):
                    labels[key] = line[start:stop]
    if not labels:
        return {}
    views = list(dict.fromkeys(name for name, _ in labels))
    result: dict[str, Any] = {"section_views": views[:MAX_SECTION_VIEWS]}
    if len(views) > MAX_SECTION_VIEWS:
        result["section_views_omitted"] = len(views) - MAX_SECTION_VIEWS
    boxes = []
    for (name, _), words in labels.items():
        if name not in result["section_views"]:
            continue
        x0 = round(min(x - w / 2 for _, x, y, w, h in words), 6)
        y0 = round(min(y - h / 2 for _, x, y, w, h in words), 6)
        x1 = round(max(x + w / 2 for _, x, y, w, h in words), 6)
        y1 = round(max(y + h / 2 for _, x, y, w, h in words), 6)
        if 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1:
            boxes.append({"view": name, "bbox_2d": [x0, y0, x1, y1]})
    if boxes:
        result["section_view_boxes"] = boxes[:MAX_SECTION_VIEW_BOXES]
        if len(boxes) > MAX_SECTION_VIEW_BOXES:
            result["section_view_boxes_omitted"] = len(boxes) - MAX_SECTION_VIEW_BOXES
    return result


def floor_cue_marks(words: list[dict[str, Any]]) -> list[list[Any]]:
    """床の無い所の手がかりの語の位置 [種類, 中心 x, 中心 y]（頁に対する割合）。注記の文（「…を示す」「…とする」）と
    13 字を超える語は拾わない（注記の欄の文や長い説明で区画を疑わない）"""
    out = []
    for word in words:
        box = word.get("bbox_2d")
        text = _norm(word.get("text")).strip()
        if not (isinstance(box, (list, tuple)) and len(box) == 4) or not text or len(text) > 13 \
                or "示す" in text or "とする" in text:
            continue
        for key, _label, pattern in FLOOR_CUES:
            if pattern.search(text):
                out.append([key, round((box[0] + box[2]) / 2, 5), round((box[1] + box[3]) / 2, 5)])
                break
    return out


def _equipment_spec(text: str) -> list[int | None] | None:
    """「600x600xH600」→ [600, 600, 600]・「H200」→ [None, None, 200]。寸法の無い文は None"""
    plain = _norm(text).replace(",", "")
    found = EQUIPMENT_SPEC.search(plain)
    if found:
        return [int(found.group(1)), int(found.group(2)), int(found.group(3))]
    height = EQUIPMENT_HEIGHT.search(plain)
    return [None, None, int(height.group(1))] if height else None


def equipment_notes(words: list[dict[str, Any]]) -> list[list[Any]]:
    """設備基礎の注記の寸法 [幅, 奥行, 高さ（mm・幅と奥行は無ければ None）, 中心 x, 中心 y（頁に対する割合）]。

    「設備基礎」の語（「…を示す」「…による」の文は除く）ごとに、同じ語の中の寸法か、下 EQUIPMENT_NOTE_LINES 行の中で
    横に重なる語のうち一番近い寸法を採る（下を探すのは短い語だけ。長い見出しの下の仕様の文を拾わない）。寸法の見つからない語は残さない（有無は手がかり equipment_base が持つ）"""
    boxes = []
    for word in words or []:
        box = word.get("bbox_2d")
        text = _norm(word.get("text")).strip()
        if text and isinstance(box, (list, tuple)) and len(box) == 4:
            boxes.append((text, [float(v) for v in box]))
    out = []
    for text, (x0, y0, x1, y1) in boxes:
        head = EQUIPMENT_HEAD.search(text)
        if not head or "示す" in text or "による" in text:
            continue
        spec = _equipment_spec(text[head.end():])
        if spec is None and len(text) > EQUIPMENT_HEAD_MAX:
            continue
        if spec is None:
            height, width = max(y1 - y0, 1e-9), x1 - x0
            below = sorted(((v0 + v1) / 2, other) for other, (u0, v0, u1, v1) in boxes
                           if y1 <= (v0 + v1) / 2 <= y1 + EQUIPMENT_NOTE_LINES * height
                           and u0 <= x1 + width / 2 and u1 >= x0 - width / 2)
            for _cy, other in below:
                if EQUIPMENT_HEAD.search(other):
                    break      # 次の注記の頭より下は、その注記の寸法
                spec = _equipment_spec(other)
                if spec is not None:
                    break
        if spec is not None:
            out.append(spec + [round((x0 + x1) / 2, 5), round((y0 + y1) / 2, 5)])
    return out


def document_words(content: bytes, page_count: int) -> dict[int, list[dict[str, Any]]]:
    """PDF の全頁の文字（頁番号 → 語の一覧。語は取込と同じ形 {"text", "bbox_2d"}・座標は頁に対する割合）。

    図面を 1 回だけ書き出し、pdftotext を 1 回だけ流す（頁ごとに図面全体を書き出して流すと、128 頁で数 GB を書き、
    時間切れの頁を「文字の無い頁」と取り違える）。頁の向き（回転）は取込（_extract_pdf_text_evidence）と同じに扱う。
    PDF でない図面（JWW・画像）は文字の層が無いので空。読めなかった時は ValueError（図面ごとの「読めなかった」）
    """
    import subprocess
    import tempfile
    import xml.etree.ElementTree as ET
    from pathlib import Path

    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.import_pipeline_service import ImportPipelineService

    if not DrawingPreprocessService.is_pdf(content):
        return {}
    try:
        with tempfile.TemporaryDirectory(prefix="cad-words-") as directory:
            source, target = Path(directory) / "source.pdf", Path(directory) / "words.html"
            source.write_bytes(content)
            subprocess.run(["pdftotext", "-bbox-layout", "-enc", "UTF-8", str(source), str(target)], check=True,
                           timeout=PDFTOTEXT_TIMEOUT_SECONDS, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            info = subprocess.run(["pdfinfo", "-f", "1", "-l", str(max(int(page_count), 1)), str(source)], check=True,
                                  timeout=120, capture_output=True, text=True).stdout
            document = ET.fromstring(target.read_bytes())
    except (OSError, subprocess.SubprocessError, ET.ParseError) as exc:
        raise ValueError(f"図面の文字を読めませんでした（{type(exc).__name__}）") from exc
    rotations = {int(m.group(1)): int(m.group(2)) for m in re.finditer(r"^Page\s+(\d+)\s+rot:\s+(-?\d+)", info, re.MULTILINE)}
    pages: dict[int, list[dict[str, Any]]] = {}
    nodes = [node for node in document.iter() if node.tag.rsplit("}", 1)[-1] == "page"]
    for number, page_node in enumerate(nodes, 1):
        width, height = float(page_node.attrib.get("width", 0)), float(page_node.attrib.get("height", 0))
        if width <= 0 or height <= 0:
            pages[number] = []
            continue
        if rotations.get(number, 0) % 180 == 90:
            width, height = height, width
        words = []
        for node in page_node.iter():
            if node.tag.rsplit("}", 1)[-1] != "word":
                continue
            value = "".join(node.itertext()).strip()[:256]
            bbox = ImportPipelineService._normalize_bbox([
                float(node.attrib["xMin"]) / width, float(node.attrib["yMin"]) / height,
                float(node.attrib["xMax"]) / width, float(node.attrib["yMax"]) / height,
            ])
            if value and bbox:
                words.append({"text": value, "bbox_2d": bbox})
        pages[number] = words
    return pages


def read_drawing(content: bytes, page_count: int, wall_schedule=None, frames: dict[int, dict] | None = None,
                 page_roles: list | None = None) -> dict[str, Any]:
    """図面の全頁を読み、記録を作る（同期・処理担当の中で呼ぶ）。文字の層の無い頁は「読めない頁」。
    注記「スラブ天端は、下記による」のある頁だけ、網掛けの凡例と升目も読む（slab_legend。読めない頁は error に理由）。
    壁の候補の帯も読む（wall_bands・2026-11-15・W1 の読み。AI を使わない）。読む頁は wall_band_pages で決める:
    取り込んだ部材のある頁（frames・page_frames の図面 1 つ分）と、取込の部材の無い図面では伏図の頁。
    wall_schedule（WallSchedule）は案件の符号表から。壁リストの厚さが無ければ線を読まずに理由だけ残す"""
    from src.services.slab_legend import legend_rows

    words_by_page = document_words(content, page_count)
    pages: dict[str, Any] = {}
    unreadable: list[int] = []
    legends: dict[int, dict] = {}
    plans: dict[int, list[dict[str, Any]]] = {}
    for page in range(1, int(page_count) + 1):
        words = words_by_page.get(page)
        record = page_record(words)
        if record is None:
            unreadable.append(page)
            continue
        if record:
            pages[str(page)] = record
        legend = legend_rows(words)
        if legend is not None:
            legends[page] = legend
        if record.get("plan_extras"):
            plans[page] = words
    from src.services.elevation_walls import READER_VERSION as ELEVATION_READER

    record: dict[str, Any] = {"pages": pages, "unreadable": unreadable, "wall_basis": wall_basis(frames, wall_schedule),
                              "elevation_reader": ELEVATION_READER, "equipment_reader": EQUIPMENT_READER,
                              "section_views_reader": SECTION_VIEWS_READER, "dim_pairs_reader": DIM_PAIRS_READER,
                              "section_heading_reader": SECTION_HEADING_READER}
    record.update(read_figures(content, words_by_page, unreadable, int(page_count)))
    wall_pages, skipped =wall_band_pages(plans, pages, frames, page_roles, unreadable, int(page_count))
    if skipped:
        # 読まなかった伏図の頁と理由（黙って捨てない・見張りの段で、読まなかった頁の壁を聞く材料）
        record["wall_pages_skipped"] = {str(page): reason for page, reason in sorted(skipped.items())}
    section_pages = elevation_pages(pages, page_roles, unreadable, int(page_count))
    if not legends and not wall_pages and not section_pages:
        return record
    import tempfile
    from pathlib import Path

    # 図面は一時の場所に 1 回だけ書き出し、網掛けと壁の帯で使い回す（終われば片付ける）
    with tempfile.TemporaryDirectory(prefix="cad-words-src-") as directory:
        source = Path(directory) / "source.pdf"
        source.write_bytes(content)
        if legends:
            for page, hatch in read_hatches(content, legends, source).items():
                pages.setdefault(str(page), {})["slab_legend"] = hatch
        if wall_pages:
            chosen = {page: words_by_page.get(page) for page in wall_pages}
            for page, bands in read_wall_bands(content, chosen, wall_schedule, source, wall_pages).items():
                pages.setdefault(str(page), {})["wall_bands"] = bands
            # 読んだ時の壁リスト（符号と厚さ）。後で壁リストが変わったら、帯を読み直す材料（見張りの段で使う）
            record["wall_list"] = wall_schedule.key() if wall_schedule is not None else []
        if section_pages:
            chosen = {page: words_by_page.get(page) for page in section_pages}
            for page, walls in read_elevations(chosen, source).items():
                pages.setdefault(str(page), {})["elevation_walls"] = walls
    return record


# 1 つの図面の図の検出の時間の上限（秒）。超えた頁は読まずに理由を残す。岐阜の構造図 71 頁で約 100 秒（2026-11-28）。
# 処理担当の仕事の時間の上限（soft 3500 秒）は案件の全部の図面に掛かるので、図面が多い案件では足りなくなり得る
# （壁の帯・網掛け・軸組図の上限も図面ごと・既知。HANDOFF の未確認に書いた）
FIGURES_BUDGET_SECONDS = 300


def read_figures(content: bytes, words_by_page: dict[int, list[dict[str, Any]]], unreadable: Iterable[int],
                 page_count: int) -> dict[str, Any]:
    """頁の中の図の検出（読取のハーネス 段 2 の B・W5 の (3)・services/reading/figures.py）。記録の鍵 figures（頁 → 図の行）
    と、読んだ印 figures_reader。頁の記録（pages）の形は変えない。文字の層の無い頁は読まず、頁の番号を figures_no_text に
    残す（題を文字で探すため。画像の頁の図の検出は図ごとの読みの段で）。頁ごとの失敗は status と reason に残す"""
    import tempfile
    from pathlib import Path

    from src.services.reading.figures import READER_VERSION, compact_figures, figures_on_page

    import time

    no_text = set(unreadable)
    found: dict[str, Any] = {}
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="cad-figures-src-") as directory:
        source = Path(directory) / "source.pdf"
        source.write_bytes(content)
        for page in range(1, page_count + 1):
            if page in no_text:
                continue
            if time.monotonic() - started > FIGURES_BUDGET_SECONDS:
                found[str(page)] = {"version": READER_VERSION, "status": "skipped",
                                    "reason": f"図面 1 つの図の検出の時間（{FIGURES_BUDGET_SECONDS} 秒）を超えた", "rows": []}
                continue
            found[str(page)] = compact_figures(figures_on_page(source, page, words_by_page.get(page)))
    out: dict[str, Any] = {"figures": found, "figures_reader": READER_VERSION}
    if no_text:
        out["figures_no_text"] = sorted(no_text)
    return out


def elevation_pages(pages: dict[str, dict], page_roles: list | None, unreadable: Iterable[int], page_count: int) -> list[int]:
    """軸組図の RC 壁の網掛けを読む頁（2026-11-20・拾いこぼしを無くす 3 の 2 段目の (1)）: 頁の仕分けが
    「軸組図・断面図・矩計」（SECTION）の頁。仕分けは保存した page_roles を先に、無ければ図名（classify_title）で決める
    （拾いこぼしの見張りの数え方と同じ順）。文字の層の無い頁は読まない（凡例・題・通り芯の名前を文字で探すため）。
    仕分けに失敗した頁（ok が False・役割は OTHER のまま保存される）の役割は信じず、図名で決める（2026-11-20 第 31 回）"""
    from src.services.drawing_text_reading import classify_title

    roles = {entry.get("page"): entry.get("role") for entry in page_roles or []
             if isinstance(entry, dict) and entry.get("role") and entry.get("ok") is not False}
    no_text = set(unreadable)
    chosen = []
    for page in range(1, int(page_count) + 1):
        if page in no_text:
            continue
        role = roles.get(page)
        if role is None:
            title = (pages.get(str(page)) or {}).get("title")
            role = classify_title(title)[0] if title else None
        if role == "SECTION":
            chosen.append(page)
    return chosen


# 1 つの図面の軸組図の網掛けを読む時間の上限（秒）。壁の帯（900 秒）・網掛けの凡例・ほかの図面の分を、処理担当の仕事の
# 時間の上限（soft 3500 秒）の中に残す。超えた頁は読まずに理由を残す
ELEVATION_BUDGET_SECONDS = 600


def read_elevations(chosen: dict[int, list[dict[str, Any]] | None], source) -> dict[int, dict]:
    """軸組図の頁を 1 頁ずつ読み、記録の形（compact_record）にする。頁ごとの失敗は status と reason にして、
    ほかの頁は読み続ける。頁ごとの秒を残す"""
    import time

    from src.services import elevation_walls as E

    out: dict[int, dict] = {}
    began = time.monotonic()
    for page, words in sorted(chosen.items()):
        if time.monotonic() - began > ELEVATION_BUDGET_SECONDS:
            out[page] = {**E._failed("time_budget", f"図面 1 つの軸組図を読む時間の上限（{ELEVATION_BUDGET_SECONDS} 秒）を超えたので、"
                                                    "この頁は読まなかった"), "piece_columns": list(E.PIECE_COLUMNS)}
            continue
        started = time.monotonic()
        try:
            result = E.compact_record(E.read_page_elevation_walls(source, page, words))
        except Exception as exc:  # noqa: BLE001 — 1 頁の失敗で図面全体の手がかりを失わない（理由を残す）
            result = {**E._failed("error", f"軸組図の網掛けを読めない（{type(exc).__name__}）"),
                      "piece_columns": list(E.PIECE_COLUMNS)}
        result["seconds"] = round(time.monotonic() - started, 2)
        out[page] = result
    return out


def elevation_stale(record: dict[str, Any]) -> bool:
    """記録が今の軸組図の読みの版で読まれていないか（読みの前の記録・版の古い記録）。壁の帯の鍵（wall_basis）には
    混ぜない（混ぜると、壁の答えから壁を作る処理が古い記録を使わなくなり、読み直すまで数量が変わる）"""
    from src.services.elevation_walls import READER_VERSION

    return record.get("elevation_reader") != READER_VERSION


def section_views_stale(record: dict[str, Any], page_roles: list | None = None) -> bool:
    """記録が頁の中の断面の図の題を読む前の物か（2026-11-23 決定 16）。全部を読む仕事と読み直しの合図が、軸組図の読みの版と
    同じく読み直す（AI を使わない。読まないと、見張り「伏図の頁の断面の図」が前の版の記録として比べないまま残る）。
    寸法線の組を読む前の記録（2026-11-24・見張り「独立基礎の縦横と伏図の寸法線」）も同じく読み直す"""
    if record.get("section_views_reader") != SECTION_VIEWS_READER or dim_pairs_stale(record):
        return True
    if record.get("section_heading_reader") == SECTION_HEADING_READER:
        return False
    # 旧記録の題や壁の材料は現在の原図に対応する限り有効。伏図・断面の手がかりのある図面だけを読み直す。
    from src.services.reading.figures import figure_rows

    if any(isinstance(r, dict) and r.get("role") == "FLOOR_PLAN" for r in page_roles or []):
        return True
    pages, figures = record.get("pages"), record.get("figures")
    if isinstance(pages, dict) and any(page.get("section_views") or page.get("plan_extras")
                                       or "伏図" in str(page.get("title") or "")
                                       for page in pages.values() if isinstance(page, dict)):
        return True
    return isinstance(figures, dict) and any(row.get("kind") in ("plan", "section")
                                             for page in figures.values() if isinstance(page, dict)
                                             for row in figure_rows(page))


# 取込の部材の無い図面で、壁の帯を読まない伏図の図名（2026-11-15 壁打ちの直し 3）。根伐図・杭伏図は躯体の壁の
# 切り口ではなく掘削・杭の線、詳細図は図の中の拡大、鉄骨の伏図は鉄骨の部材の線（排水処理棟の文字のある版の根伐図で
# 25 本 107m を壁の候補と読んだ）。取込の部材がある図面は、部材のある頁だけを読むので、この決まりは使わない
NOT_WALL_PLAN_TITLE = re.compile(r"根伐|根切|杭伏|杭配置|詳細図|鉄骨(?!鉄筋)")


def wall_band_pages(plans: dict[int, Any], records: dict[str, dict], frames: dict[int, dict] | None,
                    page_roles: list | None, unreadable: Iterable[int] = (),
                    page_count: int | None = None) -> tuple[dict[int, dict | None], dict[int, str]]:
    """壁の帯を読む頁（頁 → 取込の対応・無ければ None）と、読まない伏図の頁の理由（純な関数）。

    1. 図面から部材を取り込んでいれば、取り込んだ部材（外していない物）のある頁だけを読む。取込が使った頁が、
       その案件の伏図（取込の頁の仕分けと人の確かめを通った頁）。部材の無い伏図の頁は読まない
    2. 取り込んでいない図面（部材を手で入れた案件など）は、伏図の頁（図名に「伏図」）を読む。ただし
       頁の仕分け（page_roles・判定できた頁）が伏図でない頁と、図名が NOT_WALL_PLAN_TITLE の頁は読まない。
       文字の層の無い頁（unreadable）でも、頁の仕分けが伏図なら読む（帯は作れないが、読めない理由を頁ごとに残す）"""
    imported = {page: frame for page, frame in (frames or {}).items() if (frame or {}).get("members")}
    skipped: dict[int, str] = {}
    if page_count is not None:
        for page in [page for page in imported if not 1 <= page <= page_count]:
            imported.pop(page)
            skipped[page] = "取り込んだ部材の頁が、今の図面の頁数を超えている（図面の中身が変わった恐れ）"
    if imported:
        for page in plans:
            if page not in imported:
                skipped[page] = "この図面の取込で部材を作っていない頁（根伐図・杭伏図・詳細図・鉄骨伏図など）"
        return dict(imported), skipped
    roles = {entry.get("page"): entry for entry in page_roles or []
             if isinstance(entry, dict) and entry.get("ok") and isinstance(entry.get("page"), int)}
    chosen: dict[int, dict | None] = {}
    candidates = sorted(set(plans) | {page for page in unreadable if (roles.get(page) or {}).get("role") == "FLOOR_PLAN"})
    for page in candidates:
        role = roles.get(page)
        # 図名は、図面の文字の図名か頁の仕分けの図名（AI が読んだ図名）。図枠の図名を文字から決められない頁がある（排水
        # 処理棟の文字のある版の根伐図は、文字の図名が無く、頁の中に「1階床伏図」の題だけがある）。頁の中の伏図の題
        # （sub_plans）は「…階伏図」の形だけなので照らさない（照らすと小さな図の題で頁ごと外しかねない・2026-11-15 レビュー）
        entry = records.get(str(page)) or {}
        titles = [str(entry.get("title") or ""), str((role or {}).get("title") or "")]
        found = next((m for m in (NOT_WALL_PLAN_TITLE.search(title) for title in titles) if m), None)
        if role is not None and role.get("role") != "FLOOR_PLAN":
            skipped[page] = f"頁の仕分けが伏図でない（{role.get('role')}）"
        elif found:
            skipped[page] = f"図名に「{found.group(0)}」がある頁（躯体の壁の切り口の図でない）"
        else:
            chosen[page] = None
    return chosen, skipped


def wall_basis(frames: dict[int, dict] | None, wall_schedule=None) -> dict[str, Any]:
    """壁の帯を読んだ時の材料の鍵（読みの版・壁リスト・取り込んだ部材のある頁ごとの取込の対応）。

    図面の文字は図面を上げた直後に読むので、その時は取込の部材が無い。取込の後や壁リストが変わった後に、この鍵が
    今の部材から作った鍵と違えば読み直す（読む処理が全部の図面を見る時・2026-11-15 レビュー）"""
    import hashlib
    import json

    from src.services.wall_bands import READER_VERSION

    def key(frame: dict) -> str:
        kept = {k: frame.get(k) for k in ("source", "points", "members", "from_deleted", "x", "y")}
        for axis in ("fit_x", "fit_y"):
            fit = frame.get(axis) or {}
            kept[axis] = [round(float(fit.get("slope") or 0.0), 4), round(float(fit.get("intercept") or 0.0), 3)]
        text = json.dumps(kept, sort_keys=True, ensure_ascii=False, default=lambda v: round(v, 4))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    # 帯の読みは壁の厚さだけでなく、帯の脇の符号の種類（梁・鉄骨…の符号を壁と見なさない）と梁の幅も使うので、
    # 鍵に両方を入れる（厚さだけの鍵では、種類や梁の幅だけ直した符号表で古い帯を使い続ける・2026-11-18 残作業 03）
    types = getattr(wall_schedule, "types", None) or {}
    widths = getattr(wall_schedule, "widths", None) or {}
    return {"reader": READER_VERSION,
            "wall_list": wall_schedule.key() if wall_schedule is not None else [],
            "kinds": [[symbol, sorted(types[symbol])] for symbol in sorted(types)],
            "beam_widths": [[symbol, widths[symbol]] for symbol in sorted(widths)],
            "frames": {str(page): key(frame) for page, frame in sorted((frames or {}).items())
                       if (frame or {}).get("members")}}


# 1 つの図面の伏図の壁の帯を読む時間の上限（秒）。処理担当の仕事の時間の上限（soft 3500 秒）の 4 分の 1。
# 図面の文字・網掛け・ほかの図面の分を残す。超えた頁は読まずに理由を残す（作らずに聞く側）
WALL_BANDS_BUDGET_SECONDS = 900


def read_wall_bands(content: bytes, plans: dict[int, list[dict[str, Any]] | None], wall_schedule=None,
                    source=None, frames: dict[int, dict | None] | None = None) -> dict[int, dict]:
    """伏図の頁の壁の候補の帯を 1 頁ずつ読む。source（書き出した図面）が無ければ一時の場所に書き出す。
    頁ごとの失敗は、その頁の status と reason にして、ほかの頁は読み続ける。頁ごとの秒を残す（処理の延びを測る）。
    図面 1 つの読みの時間が WALL_BANDS_BUDGET_SECONDS を超えたら、残りの頁は読まずに time_budget"""
    import tempfile
    import time
    from pathlib import Path

    from src.services.wall_bands import READER_VERSION, compact_record, read_page_wall_bands

    if wall_schedule is None or not getattr(wall_schedule, "thicknesses", None):
        reason = "壁の厚さの出どころ（符号表の壁リストの厚さ）が無い。符号の数字から厚さを決めない"
        return {page: {"version": READER_VERSION, "status": "no_thickness", "reason": reason} for page in plans}
    if source is None:
        with tempfile.TemporaryDirectory(prefix="cad-walls-src-") as directory:
            written = Path(directory) / "source.pdf"
            written.write_bytes(content)
            return read_wall_bands(content, plans, wall_schedule, written, frames)
    out: dict[int, dict] = {}
    began = time.monotonic()
    for page, words in sorted(plans.items()):
        if time.monotonic() - began > WALL_BANDS_BUDGET_SECONDS:
            out[page] = {"version": READER_VERSION, "status": "time_budget",
                         "reason": f"図面 1 つの壁の帯を読む時間の上限（{WALL_BANDS_BUDGET_SECONDS} 秒）を超えたので、この頁は読まなかった"}
            continue
        started = time.monotonic()
        try:
            result = read_page_wall_bands(source, page, words, wall_schedule, frame=(frames or {}).get(page))
        except Exception as exc:  # noqa: BLE001 — 1 頁の失敗で図面全体の手がかりを失わない（理由を残す）
            result = {"status": "error", "reason": f"壁の帯を読めない（{type(exc).__name__}）", "bands": [],
                      "excluded": {}, "measures": {}}
        record = compact_record(result)
        record["seconds"] = round(time.monotonic() - started, 2)
        out[page] = record
    return out


def read_hatches(content: bytes, legends: dict[int, dict], source=None) -> dict[int, dict]:
    """凡例のある頁の網掛けを 1 頁ずつ読む。source（書き出した図面）が無ければ一時の場所に 1 回だけ書き出し、終われば片付ける。
    頁ごとの失敗は、その頁の error（取れない範囲）にして、ほかの頁は読み続ける"""
    import tempfile
    import time
    from pathlib import Path

    from src.services.slab_legend import _public, read_page_hatch

    if source is None:
        with tempfile.TemporaryDirectory(prefix="cad-hatch-src-") as directory:
            written = Path(directory) / "source.pdf"
            written.write_bytes(content)
            return read_hatches(content, legends, written)
    out: dict[int, dict] = {}
    for page, legend in sorted(legends.items()):
        started = time.monotonic()
        try:
            hatch = read_page_hatch(source, page, legend)
        except Exception as exc:  # noqa: BLE001 — 1 頁の失敗で図面全体の手がかりを失わない（取れない範囲に残す）
            # 形はほかの失敗（read_page_hatch の error）と同じにする（箱の範囲は残さない）
            hatch = {"heading": legend.get("heading"), "heading_box": legend.get("heading_box"),
                     "notes": legend.get("notes") or [], "rows": _public(legend.get("rows") or []),
                     "error": f"網掛けを読めない（{type(exc).__name__}）"}
        hatch["seconds"] = round(time.monotonic() - started, 2)
        out[page] = hatch
    return out


def saved_words(settings: dict | None) -> dict[str, dict]:
    raw = (settings or {}).get(SETTING_WORDS)
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(raw, dict) else {}


def current_records(drawings: list[dict], settings: dict | None) -> tuple[dict[str, dict], list[dict], list[dict]]:
    """図面ごとの今の記録（中身の指紋が今の図面と同じもの）・未読の図面・読めなかった図面"""
    saved = saved_words(settings)
    current, unread, failed = {}, [], []
    for drawing in drawings:
        record = saved.get(str(drawing["id"]))
        if not record or record.get("version") != WORDS_VERSION or (
                drawing.get("content_sha256") and record.get("sha256") != drawing.get("content_sha256")):
            unread.append(drawing)
        elif record.get("error"):
            failed.append({**drawing, "error": record["error"]})
        else:
            current[str(drawing["id"])] = record
    return current, unread, failed


# 壁の帯の材料が今と違う記録から外す物（使う写しだけ。DB の記録はそのまま・2026-11-18 残作業 03 §4 の 1）
WALL_KEYS = ("wall_list", "wall_pages_skipped")


async def wall_materials(db, project_id) -> tuple[dict[str, dict[int, dict]], Any]:
    """壁の帯の材料（図面ごとの取込の頁の対応・案件の符号表の WallSchedule）を今の DB から読む（読むだけ）。
    読む仕事（何を読み直すか）と見張り（どの記録の帯を使うか）が、同じ材料と同じ鍵で比べるための入口"""
    from uuid import UUID

    from sqlalchemy import select

    from src.db.models import MemberSchedule
    from src.services.page_frames import load_page_frames
    from src.services.wall_bands import schedule_from_rows

    pid = project_id if isinstance(project_id, UUID) else UUID(str(project_id))
    rows = (await db.execute(select(MemberSchedule).where(MemberSchedule.project_id == pid))).scalars().all()
    return await load_page_frames(db, pid), schedule_from_rows(rows)


def wall_stale(record: dict[str, Any], frames: dict[int, dict] | None, wall_schedule=None) -> bool:
    """記録の壁の帯が、今の材料（取込の対応・符号表）で読んだ物と違い得るか（鍵の比べ。鍵の無い記録は、壁の帯を
    読む前の記録なので違い得る側）。読む仕事の「全部を読む」はこれが真の図面を読み直す"""
    return record.get("wall_basis") != wall_basis(frames, wall_schedule)


def without_wall_bands(record: dict[str, Any]) -> dict[str, Any]:
    """記録の写しから壁の帯の物だけを外す（文字の手がかり・図名・凡例・天端の注記は残す。元の記録は変えない）。
    写しには wall_stale を付ける（壁の帯を使う見張りが「壁の材料が古い」と言える）"""
    pages = {}
    for page, entry in (record.get("pages") or {}).items():
        pages[page] = {k: v for k, v in entry.items() if k != "wall_bands"} if isinstance(entry, dict) else entry
    copy = {k: v for k, v in record.items() if k not in WALL_KEYS}
    copy["pages"] = pages
    copy["wall_stale"] = True
    return copy


def split_wall_stale(records: dict[str, dict], frames_by_drawing: dict[str, dict[int, dict]],
                     wall_schedule=None) -> tuple[dict[str, dict], list[str]]:
    """見張りが使う記録（壁の材料が古い図面は壁の帯を外した写し）と、壁の材料が古い図面の id（整列）"""
    used: dict[str, dict] = {}
    stale: list[str] = []
    for drawing_id, record in records.items():
        if wall_stale(record, frames_by_drawing.get(drawing_id), wall_schedule):
            used[drawing_id] = without_wall_bands(record)
            stale.append(drawing_id)
        else:
            used[drawing_id] = record
    return used, sorted(stale)


def cue_pages(records: dict[str, dict], drawings: list[dict]) -> dict[str, list[tuple[str, int]]]:
    """手がかりの種類 → [(図面の名前, 頁)]"""
    names = {str(d["id"]): str(d.get("filename") or "") for d in drawings}
    found: dict[str, list[tuple[str, int]]] = {}
    for drawing_id, record in records.items():
        for page, entry in (record.get("pages") or {}).items():
            for key in entry.get("cues") or []:
                found.setdefault(key, []).append((names.get(drawing_id, ""), int(page)))
    return {k: sorted(v, key=lambda item: (item[0], item[1])) for k, v in found.items()}


def equipment_suggestions(records: dict[str, dict], drawings: list[dict]) -> dict[str, Any]:
    """設備基礎の注記の寸法を、寸法ごとにまとめる（見張りの推奨の答えに添える）。
    {"specs": [{"width_mm", "depth_mm", "height_mm", "notes": 注記の数, "places": [(図面の名前, 頁)]}...（注記の多い順）],
     "unread": [寸法を読む前の記録の図面の名前]}。注記の数は基礎の数ではない（1 つの注記が並んだ基礎を指すことがある）"""
    names = {str(d["id"]): str(d.get("filename") or "") for d in drawings}
    groups: dict[tuple, dict[str, Any]] = {}
    unread = []
    for drawing_id, record in records.items():
        if record.get("equipment_reader") != EQUIPMENT_READER:
            unread.append(names.get(drawing_id, ""))
            continue
        for page, entry in (record.get("pages") or {}).items():
            for note in entry.get("equipment") or []:
                if not (isinstance(note, list) and len(note) >= 3):
                    continue
                key = tuple(note[:3])
                group = groups.setdefault(key, {"width_mm": key[0], "depth_mm": key[1], "height_mm": key[2],
                                                "notes": 0, "places": []})
                group["notes"] += 1
                place = (names.get(drawing_id, ""), int(page))
                if place not in group["places"]:
                    group["places"].append(place)
    specs = sorted(groups.values(), key=lambda g: (-g["notes"], g["width_mm"] is None, str(g)))
    for group in specs:
        group["places"].sort()
    return {"specs": specs, "unread": sorted(unread)}


def spec_text(spec: dict[str, Any]) -> str:
    """「600×600×H600」・「H200」"""
    if spec.get("width_mm") is None:
        return f"H{spec['height_mm']}"
    return f"{spec['width_mm']}×{spec['depth_mm']}×H{spec['height_mm']}"


def pages_text(places: list[tuple[str, int]], limit: int = 4) -> str:
    """「図面 A の 3・5 頁ほか 2 か所」"""
    shown = places[:limit]
    by_name: dict[str, list[int]] = {}
    for name, page in shown:
        by_name.setdefault(name, []).append(page)
    text = "・".join(f"{name or '図面'} の {'・'.join(str(p) for p in pages)} 頁" for name, pages in by_name.items())
    return text + (f" ほか {len(places) - limit} か所" if len(places) > limit else "")


def saved_owners(settings: dict | None) -> dict[str, str]:
    raw = (settings or {}).get(SETTING_OWNERS)
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(raw, dict) else {}


async def record_drawing(db, project_id, drawing_id, sha256: str | None, record: dict[str, Any], *,
                         task_id: str | None = None) -> bool:
    """図面 1 件の記録を案件の設定に残す（行の鍵を取って読み直す。消えた図面の記録は片付ける）。

    保存の直前に、案件の行の鍵の中で照らす（2026-11-18 残作業 03 §4 の 3）。次の時は残さず False を返す:
    - 図面が消えた
    - 図面の中身の指紋が、読んだ時（sha256）と今で違う（読んでいる間に差し替わった）
    - task_id を渡した時、その図面の最新の依頼が別の仕事（新しい依頼が後から来た。古い仕事の遅い成功も失敗も
      新しい記録を上書きしない）。最新の依頼の記録が無い図面（この仕組みの前の依頼）は残す
    壁の帯の材料（取込の対応・符号表）が読んだ後に変わった時は残す（使う側が wall_basis で古いと判断し、帯を使わず
    読み直しのボタンを出す・§4 の 1。文字の手がかりは使える）
    """
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from src.db.models import Drawing, Project

    project = (await db.execute(select(Project).where(Project.id == project_id).with_for_update()
                                .execution_options(populate_existing=True))).scalar_one()
    hashes = {str(row.id): row.content_sha256 for row in (await db.execute(
        select(Drawing.id, Drawing.content_sha256).where(Drawing.project_id == project_id))).all()}
    key = str(drawing_id)
    settings = dict(project.settings or {})
    owners = saved_owners(settings)
    if key not in hashes or (hashes[key] and hashes[key] != sha256) \
            or (task_id is not None and owners.get(key) not in (None, str(task_id))):
        return False
    saved = {k: v for k, v in saved_words(settings).items() if k in hashes}
    saved[key] = {"version": WORDS_VERSION, "sha256": sha256,
                  "read_at": datetime.now(timezone.utc).isoformat(), **record}
    settings[SETTING_WORDS] = saved
    if SETTING_OWNERS in settings:
        settings[SETTING_OWNERS] = {k: v for k, v in owners.items() if k in hashes}
    project.settings = settings
    flag_modified(project, "settings")
    await db.flush()
    return True


ACCEPT_ATTEMPTS = 3
_CONCURRENT_SQLSTATES = {"40001", "40P01"}


def _concurrent_update(exc: Exception) -> bool:
    orig = getattr(exc, "orig", None)
    return (getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)) in _CONCURRENT_SQLSTATES


async def _accept(db, project_id, organization_id, drawing_ids: list[str] | None, fresh_materials: bool = False):
    """案件の行の鍵の中で、待ち・実行中の仕事を返すか新しく頼むかを決め、新しく頼む時は対象の図面の最新の依頼を
    この仕事に書き換える（同じ取引で commit）。戻り値は (行, 新しく頼んだか, celery の id, 書き換える前の最新の依頼)。
    書き換える前の最新の依頼は対象の図面ごとの前の仕事の id（無ければ None）で、頼めなかった時に戻すために使う。
    fresh_materials（取込・符号表の保存の後の合図）の時は、待ちの仕事だけを返す。実行中の仕事は始めた時に壁の帯の
    材料を読んでいるので、今の材料で読まない（返すと古い材料の記録が残る・2026-11-18 残作業 03 §4 の 3 の後半）"""
    import uuid
    from datetime import timedelta

    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from src.db.models import BackgroundTask, Drawing, Project, TaskStatus

    pid = project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(str(project_id))
    project = (await db.execute(select(Project).where(Project.id == pid).with_for_update()
                                .execution_options(populate_existing=True))).scalar_one()
    existing = [str(row) for row in (await db.execute(select(Drawing.id).where(Drawing.project_id == pid))).scalars()]
    settings = dict(project.settings or {})
    owners = saved_owners(settings)
    # 全部の図面を読む仕事（画面の「図面の文字を読む」）と、保管した図面だけを読む仕事は名前を分ける。待ち・実行中の
    # 「全部を読む仕事」があり、今の図面のすべての最新の依頼がその仕事なら、それを返す（同じ図面を 2 回読まない）。
    # 一部の図面を後の依頼（保管した図面だけを読む仕事など）へ渡した仕事は返さない（その図面を残せないので、
    # 「読みました」と見せると未読が残る）。図面だけを読む仕事は返さない。止まった行（STUCK_MINUTES 進まない）は待たない
    name = f"{TASK_NAME_PREFIX}{project_id}" + (UPLOAD_TASK_SUFFIX if drawing_ids else "")
    fresh = datetime.now(timezone.utc) - timedelta(minutes=STUCK_MINUTES)
    running = (await db.execute(
        select(BackgroundTask).where(BackgroundTask.name == name)
        .where(BackgroundTask.organization_id == organization_id)
        .where(BackgroundTask.status.in_([TaskStatus.PENDING, TaskStatus.RUNNING]))
        .where(BackgroundTask.updated_at >= fresh)
        .order_by(BackgroundTask.created_at.desc()).limit(1))).scalar_one_or_none()
    if running is not None and not drawing_ids and all(owners.get(d) == str(running.id) for d in existing) \
            and not (fresh_materials and running.status != TaskStatus.PENDING):
        await db.commit()
        return running, False, None, {}
    celery_task_id = str(uuid.uuid4())
    task = BackgroundTask(organization_id=organization_id, name=name, status=TaskStatus.PENDING,
                          result={"progress": 0, "message": "図面の文字を読む順番を待っています",
                                  "celery_task_id": celery_task_id})
    db.add(task)
    await db.flush()
    targets = [d for d in existing if d in {str(x) for x in drawing_ids}] if drawing_ids else existing
    owners = {k: v for k, v in owners.items() if k in existing}
    previous = {d: owners.get(d) for d in targets}
    owners.update({d: str(task.id) for d in targets})
    settings[SETTING_OWNERS] = owners
    project.settings = settings
    flag_modified(project, "settings")
    await db.commit()
    await db.refresh(task)
    return task, True, celery_task_id, previous


def _project_uuid(project_id):
    import uuid

    return project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(str(project_id))


async def _give_back(db, project_id, task_id: str, previous: dict[str, str | None]) -> None:
    """頼めなかった仕事が持つ最新の依頼を、頼む前の仕事へ戻す（前が無ければ外す）。後の依頼が既に持つ図面は触らない。
    呼び出し側の取引の中で、案件の行の鍵を取ってから書く（受付と同じ順: 案件の行 → 仕事の行）"""
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified

    from src.db.models import Project

    project = (await db.execute(select(Project).where(Project.id == _project_uuid(project_id)).with_for_update()
                                .execution_options(populate_existing=True))).scalar_one_or_none()
    if project is None:
        return
    settings = dict(project.settings or {})
    owners = saved_owners(settings)
    mine = [d for d in previous if owners.get(d) == task_id]
    if not mine:
        return
    for d in mine:
        if previous[d] is None:
            owners.pop(d, None)
        else:
            owners[d] = previous[d]
    settings[SETTING_OWNERS] = owners
    project.settings = settings
    flag_modified(project, "settings")


async def start_reading(db, project_id, organization_id, drawing_ids: list[str] | None = None, *,
                        fresh_materials: bool = False):
    """図面の文字を読む処理を処理担当へ頼む（同じ案件の処理が待ち・実行中なら、それを返す。fresh_materials の時は
    待ちの仕事だけを返す・_accept）。

    戻り値は (処理の行, 新しく頼んだか)。頼めなかった時は例外（呼び出し側で扱う）。
    呼び出し側の取引は先に確定する（API の接続は REPEATABLE READ なので、古い写しのまま案件の行の鍵を取ると、
    鍵を待つ間に他が書いた時に直列化の失敗になる。その時は新しい取引で ACCEPT_ATTEMPTS 回まで頼み直す）
    """
    from sqlalchemy import select, update
    from sqlalchemy.exc import DBAPIError

    from src.db.models import BackgroundTask, Project, TaskStatus

    await db.commit()
    for attempt in range(1, ACCEPT_ATTEMPTS + 1):
        try:
            task, started, celery_task_id, previous = await _accept(db, project_id, organization_id, drawing_ids,
                                                                    fresh_materials)
            break
        except DBAPIError as exc:
            await db.rollback()
            if attempt == ACCEPT_ATTEMPTS or not _concurrent_update(exc):
                raise
    if not started:
        return task, False
    try:
        from src.tasks.watch_tasks import read_drawing_words_task

        read_drawing_words_task.apply_async(args=(str(project_id), str(task.id), drawing_ids or None),
                                            task_id=celery_task_id)
    except Exception:
        # 頼めなかった行を「待ち」のまま残さない（次に押した時に、動かない行を返さない）。待ちの時だけ失敗にする
        # （送れたのに例外になり、処理担当がもう動かした・終えた行を失敗に戻さない）
        # 待ちの行を失敗にした時は、その仕事が持つ最新の依頼も頼む前の仕事へ戻す（戻さないと、動いている前の仕事が
        # 読んだ結果を「後の依頼がある」として残さず、押し直すまで未読が残る）。案件の行の鍵を先に取る（受付と同じ順）
        # この書込みが失敗しても（処理担当が同時に受け取った時の直列化の失敗など）、元の例外を返し、取引を中断のまま残さない
        task_id = str(task.id)
        try:
            await db.execute(select(Project.id).where(Project.id == _project_uuid(project_id)).with_for_update())
            failed = await db.execute(update(BackgroundTask).where(BackgroundTask.id == task.id)
                             .where(BackgroundTask.organization_id == organization_id)
                             .where(BackgroundTask.status == TaskStatus.PENDING)
                             .values(status=TaskStatus.FAILED, error="処理担当へ頼めませんでした",
                                     result={"progress": 0, "status": "failed",
                                             "message": "図面の文字を読む処理を頼めませんでした"})
                             .returning(BackgroundTask.id)
                             .execution_options(synchronize_session=False))
            if failed.first() is not None:
                await _give_back(db, project_id, task_id, previous)
            await db.commit()
            await db.refresh(task)
        except DBAPIError:
            await db.rollback()
        raise
    return task, True


async def rereading_needed(db, project_id, organization_id) -> bool:
    """取込・符号表の保存の後に、読み直しを頼む要があるか（読むだけ）。次のどれかなら要る:
    - 今の記録が無い図面（未読・中身が変わった・読みの版が古い）がある（読めなかった図面だけなら頼まない。合図の
      たびに同じ失敗を繰り返さない。見張りのボタンで読み直せる）
    - 今の記録のどれかが、今の壁の帯の材料（取込の対応・符号表）と違う鍵で読まれている（wall_stale）か、今の軸組図の
      読みの版で読まれていない（elevation_stale）か、頁の中の断面の図の題を読む前の記録（section_views_stale）
    - 同じ案件の図面の文字を読む仕事が実行中（始めた時の材料で読んでいるので、今の変更の前の材料かもしれない）
    図面が無い案件は頼まない"""
    from datetime import timedelta

    from sqlalchemy import or_, select

    from src.db.models import BackgroundTask, Drawing, Project, TaskStatus

    pid = _project_uuid(project_id)
    rows = [{"id": str(row.id), "content_sha256": row.content_sha256, "page_roles": row.page_roles}
            for row in (await db.execute(
                select(Drawing.id, Drawing.content_sha256, Drawing.page_roles).where(Drawing.project_id == pid))).all()]
    if not rows:
        return False
    settings = (await db.execute(select(Project.settings).where(Project.id == pid)
                                 .where(Project.organization_id == organization_id))).scalar_one_or_none()
    current, unread, _failed = current_records(rows, settings)
    if unread:
        return True
    if current:
        frames_by_drawing, wall_schedule = await wall_materials(db, pid)
        roles = {row["id"]: row["page_roles"] for row in rows}
        if any(wall_stale(record, frames_by_drawing.get(drawing_id), wall_schedule) or elevation_stale(record)
               or section_views_stale(record, roles.get(drawing_id)) for drawing_id, record in current.items()):
            return True
    name = f"{TASK_NAME_PREFIX}{project_id}"
    fresh = datetime.now(timezone.utc) - timedelta(minutes=STUCK_MINUTES)
    running = (await db.execute(
        select(BackgroundTask.id)
        .where(or_(BackgroundTask.name == name, BackgroundTask.name == name + UPLOAD_TASK_SUFFIX))
        .where(BackgroundTask.organization_id == organization_id)
        .where(BackgroundTask.status == TaskStatus.RUNNING)
        .where(BackgroundTask.updated_at >= fresh).limit(1))).scalar_one_or_none()
    return running is not None


async def request_rereading(db, project_id, organization_id=None):
    """取込（単頁の保存後・一括の全頁の後に 1 回）と符号表の保存の後の合図（2026-11-18 残作業 03 §4 の 3 の後半）。

    読み直しが要る時だけ（rereading_needed）、全部を読む仕事を 1 回頼む（待ちの仕事があればそれを返す。実行中の仕事は
    返さない・fresh_materials）。呼び出し側の取引は先に確定する。頼めなくても例外を出さない（取込・保存は成功のまま。
    見張りが古い帯を使わず、読み直しのボタンを出す・§4 の 1。次の合図か、ボタンで頼み直せる）。
    戻り値は頼んだ（または返した）処理の行。頼まなかった・頼めなかった時は None"""
    import logging

    from sqlalchemy import select

    from src.db.models import Project

    log = logging.getLogger(__name__)
    try:
        await db.commit()
        pid = _project_uuid(project_id)
        if organization_id is None:
            organization_id = (await db.execute(select(Project.organization_id)
                                                .where(Project.id == pid))).scalar_one_or_none()
            if organization_id is None:
                await db.commit()
                return None
        if not await rereading_needed(db, pid, organization_id):
            await db.commit()
            return None
        task, _started = await start_reading(db, pid, organization_id, fresh_materials=True)
        return task
    except Exception:  # noqa: BLE001 — 合図の失敗で取込・保存を失敗にしない
        log.warning("取込・符号表の保存の後の読み直しを頼めませんでした: project=%s", project_id, exc_info=True)
        # 取引を閉じる。確定できる時は確定し、中断した取引だけを巻き戻す（巻き戻しは呼び出し側の読んだ行を失効させ、
        # 応答を作る時の読み込みで落ちる。頼めなかった時は start_reading が書込みを確定済みで、読むだけの取引が残る）
        try:
            await db.commit()
        except Exception:  # noqa: BLE001
            try:
                await db.rollback()
            except Exception:  # noqa: BLE001
                pass
        return None
