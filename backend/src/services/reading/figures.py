"""頁の中の図の検出（読取のハーネス 段 2 の B・作業指示書 W5 の (3)・2026-11-28）。AI を使わない（費用 0）。

1 頁に図が 1 つとは限らない。小さな建物は基礎伏図の余白に断面 A-A〜C-C を描き（描き方の知識 49）、軸組図の頁には通りごとの
軸組図が 6 つ並ぶ。図ごとに切り出して読む段（W5 の (5)(6)）の入口として、頁の中の図の範囲と種類を決め、文字の層の図の題と
結ぶ。読むだけで、部材と数量の列を書き換えない。

決め方（建物の名前・符号・座標に合わせない）:
- 図の範囲: 頁を 72dpi（1 画素 = 1pt）の濃淡の画像にし、墨の画素を「図と図の間の白の幅」より狭い隙間でつないだ塊を図とする。
  実際の図面は図を枠で囲まない（2 案件の 72 頁で確かめた・題は図の下の小さな札）ので、枠を探さず塊で決める。枠で囲んだ図は
  枠が塊の外形になる。用紙の枠と、図を囲む内枠（中に図の大きさの塊がある枠）は図ではないので、その内側の塊を図とする。
- 小さな塊（頁の面積の `MIN_FIGURE_SHARE` 未満＝文字・記号・方位）は図にしない。数は `small_marks` に残す（黙って捨てない）。
- 図の題: 文字の層の語のうち、図の種類の語（伏図・A-A 断面・軸組図・詳細図・リスト・凡例・特記…）で終わる語に、同じ行の
  左隣の語（「YA1通り」＋「軸組図」）をつないだ物。図枠の「図名」の欄の文字（頁の題）は図の題にしない。「全断面」
  「梁断面」（断面リストの欄の見出し）は記号の無い断面なので題にしない。
- 題と図を結ぶ: 題が塊の中にあればその塊。外なら、題の無い塊のうち一番近い物（`TITLE_REACH_SHARE` の中）。届かなければ
  「範囲の分からない図」（bbox なし）として残す。1 つの塊に種類の違う題が 2 つ以上入ったら `mixed`（図が離れていない）。
- 題の無い塊は、中の文字に凡例・特記の語があればその種類、無ければ `untitled`（種類が文字から決まらない図）。
- 文字の層の無い頁（画像の図面）は、範囲だけを出し、種類は `untitled`（画像で種類を決める段は (5)）。

座標は頁の左上を原点とする pt（画像の画素と同じ）。`page_bbox` は頁に対する割合（記録に残す形）。
"""
from __future__ import annotations

import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

READER_VERSION = 1
RENDER_DPI = 72                 # 1 画素 = 1pt（図の範囲を pt で返す）
INK_LEVEL = 200                 # これより暗い画素を墨とする（0〜255）
GAP_SHARE = 0.006               # 塊をつなぐ隙間（頁の短い辺に対する割合）。図と図の間の白はこれより広い
FRAME_FIGURE_SHARE = 0.1        # 枠の中の塊が枠の面積のこれ以上なら、枠は図を囲む内枠（中の塊を図とする）
SHEET_LINE_SHARE = 0.9          # 頁の幅（高さ）のこれ以上続く直線は用紙の枠・表題欄の線（塊を作る前に消す）
FRAME_HOLE_SHARE = 0.9          # 塊の中の穴が外接の箱の縦横ともこれ以上なら枠。中に図の大きさの塊があれば、枠の中を見る
CORRIDOR_REACH = 4               # 題の近くとみる幅（題の文字の太さの倍数）
CORRIDOR_LINES = 6              # 白い帯を横切ってよい線の本数（伏図の柱間の行は梁の線が多く、帯にならない）
CORRIDOR_SHARE = 0.03          # 題の帯を横切る墨がこれ以下（帯の長さに対する割合）なら、細い線だけの白い帯とみる
LABEL_SHARE = 6                 # 題の太さのこの倍より薄い塊は題の札だけ（近くの題の無い図に結ぶ）
MIN_SIDE_SHARE = 0.02          # 図の短い辺の下限（頁の短い辺に対する割合）。細長い寸法線・文字の列は図にしない
MIN_FIGURE_SHARE = 0.003        # 頁の面積に対するこれ未満の塊は文字・記号（図にしない・数を残す）
TITLE_REACH_SHARE = 0.08        # 塊の外の題を結ぶ距離の上限（頁の短い辺に対する割合）
MAX_TITLE_CHARS = 24            # これより長い行は注記の文（題にしない）
TITLE_BLOCK_MARGIN = 0.03       # 表題欄の「図名」の行から帯の端までの余白（頁の高さ〈幅〉に対する割合）
RENDER_TIMEOUT_SECONDS = 120
MAX_FIGURES = 60                # 頁ごとに記録に残す図の数の上限（超えた数は figures_omitted に残す）

# 図の種類（読取のハーネスの役割の語と同じ）。上から順に見る
KIND_LABELS = {
    "plan": "伏図", "section": "断面図", "elevation": "軸組図・立面図", "detail": "詳細図・配筋図",
    "schedule": "リスト・表", "column_key": "柱の符号の図", "legend": "凡例", "notes": "特記・注記",
    "other": "その他（スリーブ・地盤改良・地質など）", "mixed": "種類の違う題が 1 つの塊に入った図",
    "untitled": "題の無い図",
}
# 「A-A断面」「B-B 断面図」「断面 C-C」「A断面」（記号 1 文字＋断面）。drawing_words の断面の図の題と同じ読み
_SECTION_VIEW = re.compile(
    r"(?<![A-Z0-9])([A-Z])(?:[-‐−―ー~～]\1'?)?断面(?:図)?(?!リスト|表|欠損|寸法|形状|性能)"
    r"|断面図?([A-Z])[-‐−―ー~～]\2(?![A-Z0-9])")
_CLOSING = re.compile(r"[)）\]」]$")
_KIND_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("legend", re.compile(r"凡例$")),
    ("notes", re.compile(r"(仕様書|特記事項|特記|注記|概要|標準図|案内図|ボーリング|柱状図|地質.*図|図面リスト)$")),
    ("other", re.compile(r"(スリーブ|地盤改良|杭|天井|配線|設備).*伏図$")),
    ("column_key", re.compile(r"(柱芯線図|柱符号図|柱心線図|柱配置図)$")),
    ("schedule", re.compile(r"(リスト|断面表|部材表|一覧表?|寸法表)$")),
    ("plan", re.compile(r"伏図$")),
    ("elevation", re.compile(r"(軸組図|立面図|姿図)$")),
    ("section", re.compile(r"(断面図|矩計図?)$")),
    ("detail", re.compile(r"(詳細図?|配筋図|架構図)$")),
)
_SCALE = re.compile(r"^(S|SCALE)?[=:：]?1/\d{1,4}$|^A\d[:：]|^1[:：]\d{1,4}$", re.IGNORECASE)
_TITLE_LABELS = {"図名", "図面名称", "図面名", "名称", "TITLE", "DRAWINGTITLE"}


def _norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).replace(" ", "").replace("　", "")


def figure_kind(title: str | None) -> str | None:
    """図の題 → 図の種類（KIND_LABELS の鍵）。種類の語で終わらない文字は None（題ではない）"""
    text = _norm(title)
    if not text or len(text) > MAX_TITLE_CHARS:
        return None
    tail = _CLOSING.sub("", text)
    match = None
    for match in _SECTION_VIEW.finditer(tail):
        pass
    if match and match.end() >= len(tail) - 1 and not re.search(r"地質", text):
        return "section"           # 題は種類の語で終わる（「B-B断面図1,400」は寸法の文字がつながった物）
    for kind, pattern in _KIND_RULES:
        if pattern.search(tail):
            if kind == "detail" and text.endswith("詳細") and len(text) < 3:
                return None          # 「詳細」1 語だけは表の欄の見出し（「A部詳細」は題）
            return kind
    return None


def _boxes(words: list[dict[str, Any]] | None, size: tuple[float, float]) -> list[tuple[str, float, float, float, float]]:
    """(文字, x0, y0, x1, y1)。語の位置（頁に対する割合）を pt にする"""
    width, height = size
    out = []
    for word in words or []:
        box = word.get("bbox_2d")
        text = _norm(word.get("text"))
        if text and isinstance(box, (list, tuple)) and len(box) == 4:
            x0, y0, x1, y1 = (float(v) for v in box)
            out.append((text, x0 * width, y0 * height, x1 * width, y1 * height))
    return out


def _title_block_rows(boxes) -> list[tuple[float, float, float]]:
    """図枠の「図名」の欄の行（欄の左端 x・行の上 y・行の下 y）。この行の右にある文字は頁の題で、図の題ではない"""
    rows = []
    for text, x0, y0, x1, y1 in boxes:
        if text.upper() in _TITLE_LABELS:
            rows.append((x1, y0, y1))
        elif text == "名":
            height = y1 - y0
            if any(t == "図" and abs((ty0 + ty1) / 2 - (y0 + y1) / 2) < height * 0.6 and 0 < x0 - tx1 < height * 2
                   for t, tx0, ty0, tx1, ty1 in boxes):
                rows.append((x1, y0, y1))
    return rows


def _chains(boxes, index: int) -> list[list[int]]:
    """語 index から始まる、右へ（同じ行）と下へ（縦書きの同じ列）の語のつながり（4 語まで）。縮尺の文字でつながりを切る"""
    chains = []
    for direction in ("right", "down"):
        chain = [index]
        for _ in range(3):
            text, x0, y0, x1, y1 = boxes[chain[-1]]
            height, width = max(y1 - y0, 1.0), max(x1 - x0, 1.0)
            if direction == "right":
                near = [j for j, (t, a, b, c, d) in enumerate(boxes)
                        if j not in chain and abs((b + d) / 2 - (y0 + y1) / 2) < height * 0.5 and 0 <= a - x1 < height * 1.2]
                pick = min(near, key=lambda j: boxes[j][1], default=None)
            else:
                near = [j for j, (t, a, b, c, d) in enumerate(boxes)
                        if j not in chain and abs((a + c) / 2 - (x0 + x1) / 2) < width * 0.5 and 0 <= b - y1 < width * 1.2]
                pick = min(near, key=lambda j: boxes[j][2], default=None)
            if pick is None or _SCALE.match(boxes[pick][0]) or boxes[pick][0].upper() in _TITLE_LABELS:
                break
            chain.append(pick)
        chains.append(chain)
    return chains


def title_block_area(words: list[dict[str, Any]] | None, size: tuple[float, float]) \
        -> tuple[float, float, float, float] | None:
    """表題欄の範囲 (x0, y0, x1, y1)。「図名」の欄が頁の下（右）の帯にある時、その帯の中の文字が並ぶ範囲（帯だけで決めると、
    右の縦長の表題欄の下の方に「図名」がある図面で、頁の下の幅いっぱいの図を消してしまう）。範囲の中の塊は図にしない"""
    width, height = size
    boxes = _boxes(words, size)
    rows = _title_block_rows(boxes)
    if not rows:
        return None
    x, y0, _y1 = max(rows, key=lambda row: row[1])
    candidates = []
    if y0 >= 0.75 * height:
        top = y0 - TITLE_BLOCK_MARGIN * height
        inside = [b for b in boxes if b[2] >= top]
        if inside:
            candidates.append((min(b[1] for b in inside), top, max(b[3] for b in inside), height))
    if x >= 0.75 * width:
        left = x - TITLE_BLOCK_MARGIN * width - 0.05 * width
        inside = [b for b in boxes if b[1] >= left]
        if inside:
            candidates.append((left, min(b[2] for b in inside), width, max(b[4] for b in inside)))
    if not candidates:
        return None
    # 下の帯と右の帯の両方に当たる時は、文字の範囲の狭い方（表題欄の形に近い方）
    return min(candidates, key=lambda a: (a[2] - a[0]) * (a[3] - a[1]))


def figure_titles(words: list[dict[str, Any]] | None, size: tuple[float, float]) -> list[dict[str, Any]]:
    """頁の中の図の題（図名の欄の文字を除く）。{title, kind, bbox(pt)} の一覧（上から・左から）。

    題は語が分かれて入る（「YA1通り」「軸組図」・「B-B断」「面」・縦書きの「A断」「面」）。語ごとに、右へと下へ 4 語までの
    つながりの頭からの部分のうち、種類が決まる一番長い物を候補にし、長い候補から語を重ねずに採る"""
    boxes = _boxes(words, size)
    block_rows = _title_block_rows(boxes)
    candidates: list[tuple[int, str, str, list[int]]] = []
    for index in range(len(boxes)):
        if boxes[index][0].upper() in _TITLE_LABELS or boxes[index][0] in ("図", "名"):
            continue                 # 図枠の欄の見出しは題の頭にしない
        best = None
        for chain in _chains(boxes, index):
            for length in range(1, len(chain) + 1):
                title = "".join(boxes[j][0] for j in chain[:length])
                kind = figure_kind(title)
                if kind and (best is None or len(title) > len(best[1])):
                    best = (len(title), title, kind, chain[:length])
        if best:
            candidates.append(best)
    found: list[dict[str, Any]] = []
    used: set[int] = set()
    for _length, title, kind, parts in sorted(candidates, key=lambda c: -c[0]):
        if used.intersection(parts):
            continue
        bx0, by0 = min(boxes[j][1] for j in parts), min(boxes[j][2] for j in parts)
        bx1, by1 = max(boxes[j][3] for j in parts), max(boxes[j][4] for j in parts)
        height = boxes[parts[0]][4] - boxes[parts[0]][2]
        if any(by0 < row_y1 and by1 > row_y0 and bx1 > row_x - height for row_x, row_y0, row_y1 in block_rows):
            continue                 # 図枠の図名の欄（頁の題）
        used.update(parts)
        found.append({"title": title[:MAX_TITLE_CHARS], "kind": kind, "bbox": (bx0, by0, bx1, by1)})
    found.sort(key=lambda item: (round(item["bbox"][1]), item["bbox"][0]))
    return found


def drop_sheet_lines(ink):
    """頁の幅（高さ）の SHEET_LINE_SHARE 以上続く横（縦）の墨の並び＝用紙の枠・表題欄の線を消した墨の画像。
    図の線が用紙の枠に触れると、図が枠の塊に入って消える（岐阜の基礎伏図で確かめた）ので、塊を作る前に消す"""
    import numpy as np

    out = ink.copy()
    for axis in (1, 0):
        image = ink if axis == 1 else ink.T
        length = SHEET_LINE_SHARE * image.shape[1]
        padded = np.pad(image, ((0, 0), (1, 1))).astype(np.int8)
        steps = np.diff(padded, axis=1)
        starts, ends = np.argwhere(steps == 1), np.argwhere(steps == -1)
        for (row, first), (_, last) in zip(starts, ends):
            if last - first >= length:
                if axis == 1:
                    out[row, first:last] = False
                else:
                    out[first:last, row] = False
    return out


def blobs_from_ink(ink, gap_px: int) -> tuple[list[tuple[int, int, int, int]], int]:
    """墨の画像（真偽の 2 次元配列）→ 図の塊の外接の箱 (x0, y0, x1, y1) の一覧と、小さな塊の数。用紙の枠の内側を見る"""
    import cv2
    import numpy as np

    height, width = ink.shape
    if not ink.any():
        return [], 0
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(gap_px, 1), max(gap_px, 1)))
    joined = cv2.dilate(ink.astype(np.uint8) * 255, kernel)
    contours, hierarchy = cv2.findContours(joined, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return [], 0
    tree = hierarchy[0]
    pad = max(gap_px, 1) // 2
    min_area = MIN_FIGURE_SHARE * width * height
    min_side = MIN_SIDE_SHARE * min(width, height)
    boxes: list[tuple[int, int, int, int]] = []
    small = 0

    def children(index: int) -> list[int]:
        out, child = [], int(tree[index][2])
        while child != -1:
            out.append(child)
            child = int(tree[child][0])
        return out

    def figure_box(index: int) -> tuple[int, int, int, int] | None:
        x, y, w, h = cv2.boundingRect(contours[index])
        x0, y0 = min(x + pad, x + w - 1), min(y + pad, y + h - 1)
        x1, y1 = max(x + w - pad, x0 + 1), max(y + h - pad, y0 + 1)
        if (x1 - x0) * (y1 - y0) < min_area or min(x1 - x0, y1 - y0) < min_side:
            return None
        return (x0, y0, x1, y1)

    def frame_holes(index: int) -> list[int]:
        """枠の穴（塊の外接の箱の FRAME_HOLE_SHARE 以上を占める穴）のうち、中に図の大きさ（枠の FRAME_FIGURE_SHARE 以上）の
        塊〈図の大きさの塊の面積の合計〉がある物。枠の中が題・注記の文字だけなら、枠そのものが図（凡例・特記の箱・枠で囲んだ図）"""
        x, y, w, h = cv2.boundingRect(contours[index])
        out = []
        for hole in children(index):
            _, _, hw, hh = cv2.boundingRect(contours[hole])
            inner_boxes = [figure_box(inner) for inner in children(hole)]
            if hw >= FRAME_HOLE_SHARE * w and hh >= FRAME_HOLE_SHARE * h \
                    and sum((b[2] - b[0]) * (b[3] - b[1]) for b in inner_boxes if b) >= FRAME_FIGURE_SHARE * w * h:
                out.append(hole)
        return out

    def visit(index: int) -> None:
        nonlocal small
        holes = frame_holes(index)
        if holes:
            # 用紙の枠・図を囲む内枠: 枠の中の塊を見る（ほかの穴〈表題欄の升〉の中も見る）
            for hole in children(index):
                for inner in children(hole):
                    visit(inner)
            return
        box = figure_box(index)
        if box is None:
            small += 1
            return
        boxes.append(box)

    top = [i for i in range(len(contours)) if int(tree[i][3]) == -1]
    for index in top:
        visit(index)
    boxes.sort(key=lambda b: (b[1], b[0]))
    return boxes, small


def _part_box(ink, x0: int, y0: int, x1: int, y1: int, limit: float, rows: bool) -> tuple[int, int, int, int] | None:
    """塊の一部 [x0,x1)×[y0,y1) の中身の箱。横切る細い線だけの行（列）は数えない（rows=True は行で、False は列で見る）"""
    part = ink[y0:y1, x0:x1]
    if part.size == 0:
        return None
    counts = part.sum(axis=1) if rows else part.sum(axis=0)
    solid = [i for i, n in enumerate(counts) if n > limit]
    if not solid:
        return None
    first, last = solid[0], solid[-1]
    if rows:
        cols = part[first:last + 1].any(axis=0).nonzero()[0]
        return (x0 + int(cols[0]), y0 + first, x0 + int(cols[-1]) + 1, y0 + last + 1)
    lines = part[:, first:last + 1].any(axis=1).nonzero()[0]
    return (x0 + first, y0 + int(lines[0]), x0 + last + 1, y0 + int(lines[-1]) + 1)


def _corridors(ink, box: tuple[int, int, int, int], title: tuple[int, int, int, int], rows: bool) \
        -> tuple[list[tuple[int, int]], float]:
    """題の近く（題の太さの CORRIDOR_REACH 倍の中）の白い帯（横切る細い線しか無い行・列の 2 本以上の並び）を近い順に。
    題の文字そのものは数えない"""
    bx0, by0, bx1, by1 = box
    tx0, ty0, tx1, ty1 = title
    if rows:
        lo, hi, thick, span = ty0, ty1, max(ty1 - ty0, 2), bx1 - bx0
        start, stop = max(ty0 - CORRIDOR_REACH * thick, by0 + 1), min(ty1 + CORRIDOR_REACH * thick, by1 - 1)
        area = ink[start:stop, bx0:bx1].copy()
        area[:, max(tx0 - bx0 - 1, 0):max(tx1 - bx0 + 1, 0)] = False
        counts = area.sum(axis=1)
        crossings = (area[:, 1:] & ~area[:, :-1]).sum(axis=1) + area[:, 0]
    else:
        lo, hi, thick, span = tx0, tx1, max(tx1 - tx0, 2), by1 - by0
        start, stop = max(tx0 - CORRIDOR_REACH * thick, bx0 + 1), min(tx1 + CORRIDOR_REACH * thick, bx1 - 1)
        area = ink[by0:by1, start:stop].copy()
        area[max(ty0 - by0 - 1, 0):max(ty1 - by0 + 1, 0), :] = False
        counts = area.sum(axis=0)
        crossings = (area[1:, :] & ~area[:-1, :]).sum(axis=0) + area[0, :]
    limit = CORRIDOR_SHARE * span
    runs, run = [], None
    for offset, (count, lines) in enumerate(list(zip(counts, crossings)) + [(limit + 1, 0)]):
        if count <= limit and lines <= CORRIDOR_LINES:
            run = (run[0], start + offset) if run else (start + offset, start + offset)
        elif run:
            if run[1] > run[0]:
                runs.append(run)
            run = None
    middle = (lo + hi) / 2
    runs.sort(key=lambda r: min(abs(r[0] - middle), abs(r[1] - middle)))
    return runs, limit


def split_at_titles(ink, blobs: list[tuple[int, int, int, int]], titles: list[dict[str, Any]]) \
        -> list[tuple[int, int, int, int]]:
    """題の近くに、塊を横切る細い線（通り芯・寸法線）しか無い白い帯がある時、その帯で塊を 2 つに分ける。図と図が通り芯で
    つながって 1 つの塊になる描き方（小さな建物の伏図の脇の断面。題は図と図の間の白い所に置く）を分ける。横書きの題は
    行の帯、縦書きの題は列の帯を見る。分けた両方が図の大きさに満たなければ分けない"""
    min_area = MIN_FIGURE_SHARE * ink.shape[0] * ink.shape[1]
    min_side = MIN_SIDE_SHARE * min(ink.shape)
    queue, done = list(blobs), []
    while queue:
        box = queue.pop(0)
        bx0, by0, bx1, by1 = box
        split = None
        for title in titles:
            tx0, ty0, tx1, ty1 = (int(round(v)) for v in title["bbox"])
            if not _inside(((tx0 + tx1) / 2, (ty0 + ty1) / 2), box):
                continue
            rows = (tx1 - tx0) >= (ty1 - ty0)
            runs, limit = _corridors(ink, box, (tx0, ty0, tx1, ty1), rows)
            if not runs:
                continue
            masked = ink[by0:by1, bx0:bx1].copy()         # 題の文字は図の中身に数えない
            masked[max(ty0 - by0 - 1, 0):max(ty1 - by0 + 1, 0), max(tx0 - bx0 - 1, 0):max(tx1 - bx0 + 1, 0)] = False
            width, height = bx1 - bx0, by1 - by0
            for first, last in runs:
                if rows:
                    a = _part_box(masked, 0, 0, width, first - by0, limit, True)
                    b = _part_box(masked, 0, last + 1 - by0, width, height, limit, True)
                else:
                    a = _part_box(masked, 0, 0, first - bx0, height, limit, False)
                    b = _part_box(masked, last + 1 - bx0, 0, width, height, limit, False)
                # 分けた片方が題の札の行だけ（題の太さの CORRIDOR_REACH 倍に満たない）なら、題は図の下の札で、分けない
                thick = max(ty1 - ty0, 2) if rows else max(tx1 - tx0, 2)
                if a and b and all((p[2] - p[0]) * (p[3] - p[1]) >= min_area and min(p[2] - p[0], p[3] - p[1]) >= min_side
                                   and ((p[3] - p[1]) if rows else (p[2] - p[0])) >= CORRIDOR_REACH * thick
                                   for p in (a, b)):
                    split = tuple((p[0] + bx0, p[1] + by0, p[2] + bx0, p[3] + by0) for p in (a, b))
                    break
            if split:
                break
        if split:
            queue.extend(split)
        else:
            done.append(box)
    done.sort(key=lambda b: (b[1], b[0]))
    return done


def _inside(point: tuple[float, float], box) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def _distance(a, b) -> float:
    dx = max(b[0] - a[2], a[0] - b[2], 0.0)
    dy = max(b[1] - a[3], a[1] - b[3], 0.0)
    return (dx * dx + dy * dy) ** 0.5


def figures_from_blobs(blobs: list[tuple[float, float, float, float]], titles: list[dict[str, Any]],
                       words: list[dict[str, Any]] | None, size: tuple[float, float]) -> list[dict[str, Any]]:
    """図の塊と題を結ぶ。図の一覧（上から・左から）を返す"""
    width, height = size
    blobs = list(blobs)
    reach = TITLE_REACH_SHARE * min(width, height)
    owned: dict[int, list[dict[str, Any]]] = {i: [] for i in range(len(blobs))}
    loose: list[dict[str, Any]] = []
    labels: dict[int, int] = {}
    for title in titles:
        box = title["bbox"]
        centre = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        holders = [i for i, blob in enumerate(blobs) if _inside(centre, blob)]
        if holders:
            owner = min(holders, key=lambda i: (blobs[i][2] - blobs[i][0]) * (blobs[i][3] - blobs[i][1]))
            owned[owner].append(title)
        else:
            loose.append(title)
    # 題の札だけの細い塊（題の太さの LABEL_SHARE 倍より薄い）は、近くの題の無い図の札として結ぶ（図の下の札が離れて
    # 別の塊になる描き方）
    for index, mine in owned.items():
        if len(mine) != 1:
            continue
        box, (tx0, ty0, tx1, ty1) = blobs[index], mine[0]["bbox"]
        across = (box[3] - box[1]) / max(ty1 - ty0, 1.0) if (tx1 - tx0) >= (ty1 - ty0) \
            else (box[2] - box[0]) / max(tx1 - tx0, 1.0)
        if across >= LABEL_SHARE:
            continue
        near = [(j, _distance(box, blobs[j])) for j in owned if j != index and not owned[j] and j not in labels.values()]
        near = [(j, d) for j, d in near if d <= reach]
        if near:
            labels[index] = min(near, key=lambda item: item[1])[0]
    for label, figure in labels.items():
        owned[figure], owned[label] = owned[label], []
        a, b = blobs[figure], blobs[label]
        blobs[figure] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
    for title in loose:
        free = [(i, _distance(title["bbox"], blobs[i])) for i in owned if not owned[i] and i not in labels]
        near = [(i, d) for i, d in free if d <= reach]
        if near:
            owned[min(near, key=lambda item: item[1])[0]].append(title)
        else:
            title["unplaced"] = True
    boxes = _boxes(words, size)
    figures: list[dict[str, Any]] = []
    for index, blob in enumerate(blobs):
        if index in labels:
            continue
        mine = owned[index]
        kinds = list(dict.fromkeys(t["kind"] for t in mine))
        if len(kinds) == 1:
            kind = kinds[0]
        elif kinds:
            kind = "mixed"
        else:
            inner = "".join(t for t, x0, y0, x1, y1 in boxes if _inside(((x0 + x1) / 2, (y0 + y1) / 2), blob))
            kind = "legend" if "凡例" in inner else "notes" if re.search(r"特記|注記", inner) else "untitled"
        figures.append({
            "kind": kind, "title": mine[0]["title"] if mine else None,
            "titles": [t["title"] for t in mine] if len(mine) > 1 else None,
            "bbox": tuple(float(v) for v in blob), "bbox_source": "drawn",
            "title_source": "pdf_text" if mine else None,
            "title_bbox": tuple(float(v) for v in mine[0]["bbox"]) if mine else None,   # 題の右の縮尺の文字を探す（板 T-S0）
        })
    for title in titles:
        if title.get("unplaced"):
            figures.append({"kind": title["kind"], "title": title["title"], "titles": None, "bbox": None,
                            "bbox_source": "none", "title_source": "pdf_text",
                            "title_bbox": tuple(float(v) for v in title["bbox"]),
                            "reason": "題の近くに図の塊が無い（図の範囲が分からない）"})
    return figures


def render_ink(pdf_path: Path, page: int):
    """頁を 72dpi の濃淡の画像にし、墨の真偽の配列を返す（pdftoppm・時間の上限つき）。読めなければ ValueError"""
    import cv2

    with tempfile.TemporaryDirectory(prefix="cad-figures-") as directory:
        stem = Path(directory) / "page"
        try:
            subprocess.run(["pdftoppm", "-r", str(RENDER_DPI), "-gray", "-f", str(page), "-l", str(page),
                            "-singlefile", str(pdf_path), str(stem)],
                           check=True, timeout=RENDER_TIMEOUT_SECONDS, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as exc:
            raise ValueError(f"頁を {RENDER_TIMEOUT_SECONDS} 秒で画像にできない") from exc
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(f"頁を画像にできない（{type(exc).__name__}）") from exc
        image = cv2.imread(str(stem.with_suffix(".pgm")), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError("頁の画像を読めない")
    return image < INK_LEVEL


def figures_on_page(pdf_path: Path, page: int, words: list[dict[str, Any]] | None) -> dict[str, Any]:
    """1 頁の図の検出の記録。{version, status, figures[], small_marks, size}。失敗は status と reason に残す
    （画像の処理の失敗〈cv2・メモリ〉も頁ごとに残し、ほかの頁と、同じ図面の壁の帯・網掛けの読みは続ける）"""
    try:
        return _figures_on_page(pdf_path, page, words)
    except ValueError as exc:
        return {"version": READER_VERSION, "status": "error", "reason": str(exc), "figures": []}
    except Exception as exc:  # noqa: BLE001 — 頁ごとの失敗は理由に残して続ける（隣の読みと同じ）
        return {"version": READER_VERSION, "status": "error", "figures": [],
                "reason": f"頁の図を検出できない（{type(exc).__name__}）"}


def _figures_on_page(pdf_path: Path, page: int, words: list[dict[str, Any]] | None) -> dict[str, Any]:
    ink = drop_sheet_lines(render_ink(pdf_path, page))
    height, width = ink.shape
    size = (float(width), float(height))
    gap = max(int(round(GAP_SHARE * min(width, height))), 2)
    blobs, small = blobs_from_ink(ink, gap)
    area = title_block_area(words, size)
    block = 0
    if area:
        margin = TITLE_BLOCK_MARGIN * min(width, height)
        kept = [b for b in blobs if not (b[0] >= area[0] - margin and b[1] >= area[1] and b[2] <= area[2] + margin
                                         and b[3] <= area[3] + margin)]
        block, blobs = len(blobs) - len(kept), kept
    titles = figure_titles(words, size)
    blobs = split_at_titles(ink, blobs, titles)
    figures = figures_from_blobs(blobs, titles, words, size)
    return {"version": READER_VERSION, "status": "ok", "figures": figures, "small_marks": small,
            "title_block_marks": block, "size": size}


def detect_figures(pdf: bytes | str | Path, page: int, words: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """図面（PDF の中身か場所）の 1 頁の図の一覧。words を渡さなければ文字の層を読む。読めない頁は ValueError"""
    if isinstance(pdf, (str, Path)):
        path = Path(pdf)
        content = None
    else:
        path, content = None, bytes(pdf)
    with tempfile.TemporaryDirectory(prefix="cad-figures-src-") as directory:
        if path is None:
            path = Path(directory) / "source.pdf"
            path.write_bytes(content or b"")
        if words is None:
            from src.services.watches.drawing_words import document_words

            words = document_words(path.read_bytes(), page).get(page) or []
        result = figures_on_page(path, page, words)
    if result["status"] != "ok":
        raise ValueError(result["reason"])
    return result["figures"]


FIGURE_COLUMNS = ("kind", "title", "page_bbox")


def compact_figures(result: dict[str, Any]) -> dict[str, Any]:
    """案件の設定（図面の文字の記録）に残す形。図は列の名前（FIGURE_COLUMNS）と行の並び（小さく保つ）。範囲は頁に対する
    割合（小数 3 桁）で、範囲の分からない図（近くに塊の無い題）は None。種類の違う題が入った図の題は「・」でつなぐ"""
    out: dict[str, Any] = {"version": result.get("version", READER_VERSION), "status": result.get("status")}
    if result.get("reason"):
        out["reason"] = result["reason"]
    width, height = result.get("size") or (0.0, 0.0)
    rows = []
    for figure in result.get("figures") or []:
        box = figure.get("bbox")
        page_bbox = [round(box[0] / width, 3), round(box[1] / height, 3), round(box[2] / width, 3),
                     round(box[3] / height, 3)] if box and width and height else None
        title = "・".join(figure["titles"][:4]) if figure.get("titles") else figure.get("title")
        rows.append([figure["kind"], title, page_bbox])
    out["rows"] = rows[:MAX_FIGURES]
    if len(rows) > MAX_FIGURES:
        out["figures_omitted"] = len(rows) - MAX_FIGURES      # 黙って捨てない
    for key in ("small_marks", "title_block_marks"):
        if result.get(key):
            out[key] = result[key]
    return out


def figure_rows(record: dict[str, Any] | None) -> list[dict[str, Any]]:
    """記録の行 → {kind, title, page_bbox} の一覧（読み手の側の形）"""
    return [dict(zip(FIGURE_COLUMNS, row)) for row in (record or {}).get("rows") or []
            if isinstance(row, (list, tuple)) and len(row) == len(FIGURE_COLUMNS)]
