"""括弧つきの梁の符号を、製品のコードを使わずに数える（答えの棚の照合・2026-11-13）。

製品（backend/src/services/drawing_text_reading.py の label_brackets）と同じ取りこぼしをしないよう、2 通りで数える。
1) 語の上下左右の隣で、括弧と符号を対にする（縦書き・「><」のような括弧だけの語を含む）。製品とは別に書いたもの
2) 括弧の字を種類ごとに数え（注記の文の中の括弧を除く）、1) で対にできた数と比べる（閉じ括弧の字の数＝対にできた数
   なら、取りこぼしが無い。開き括弧が 1 字多いのは、注記の「【 】付き符号…」の開き括弧が別の語に入るため）
棚は、製品が読んだ図面の文字の手がかり（案件の設定 drawing_words の brackets）と 1) を頁ごとに比べ、違う頁を出す。

使い方（単独）: python3 bracket_check.py <図面.pdf> …（頁ごとの数を JSON で出す。ホストの pdftotext を使う）
"""
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter

OPEN = {"[": "]", "<": ">", "【": "】", "≪": "≫", "(": ")", "〔": "〕"}
SAME = str.maketrans({"〈": "<", "〉": ">", "《": "≪", "》": "≫"})
CHARS = set(OPEN) | set(OPEN.values()) | set("〈〉《》")
SYMBOL = re.compile(r"^([<≪【\[(〔〈《]*)([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})([>≫】\])〕〉》]*)$")
BEAM = re.compile(r"^(?:c?F[GBb]|[A-Za-z]{0,2}[GBb])\d{1,3}[A-Za-z]{0,2}$")
GAP = 0.004


def pages_words(path):
    """頁番号 → [(文字, x0, y0, x1, y1)]（頁に対する割合。回転した頁は幅と高さを入れ替える）"""
    info = subprocess.run(["pdfinfo", path], capture_output=True, text=True, check=True).stdout
    count = int(re.search(r"^Pages:\s+(\d+)", info, re.M).group(1))
    rot = subprocess.run(["pdfinfo", "-f", "1", "-l", str(count), path], capture_output=True, text=True, check=True).stdout
    rotations = {int(m.group(1)): int(m.group(2)) for m in re.finditer(r"^Page\s+(\d+)\s+rot:\s+(-?\d+)", rot, re.M)}
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["pdftotext", "-bbox-layout", "-enc", "UTF-8", path, folder + "/w.html"], check=True, timeout=900)
        document = ET.fromstring(open(folder + "/w.html", "rb").read())
    result = {}
    for number, page in enumerate([n for n in document.iter() if n.tag.rsplit("}", 1)[-1] == "page"], 1):
        width, height = float(page.attrib["width"]), float(page.attrib["height"])
        if rotations.get(number, 0) % 180 == 90:
            width, height = height, width
        words = []
        for node in page.iter():
            if node.tag.rsplit("}", 1)[-1] == "word":
                text = unicodedata.normalize("NFKC", "".join(node.itertext()).strip()).replace(" ", "")
                if text:
                    x0, y0, x1, y1 = (float(node.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax"))
                    words.append((text.translate(SAME), x0 / width, y0 / height, x1 / width, y1 / height))
        result[number] = words
    return result


def paired(words):
    """1) 語の上下左右の隣で対にした括弧つきの梁の符号の数 {"【】FG4B": 10}"""
    glyphs = [(set(t), x0, y0, x1, y1) for t, x0, y0, x1, y1 in words if set(t) <= CHARS]
    found = Counter()
    for text, x0, y0, x1, y1 in words:
        match = SYMBOL.match(text)
        if not match or not BEAM.match(match.group(2)):
            continue
        lead, symbol, tail = match.groups()
        if lead and tail:
            if OPEN.get(lead[-1]) == tail[0]:
                found[lead[-1] + tail[0] + symbol] += 1
            continue
        for horizontal in (True, False):
            before, after = set(lead) | set(tail), set(lead) | set(tail)
            for chars, bx0, by0, bx1, by1 in glyphs:
                if horizontal:
                    if abs((by0 + by1) - (y0 + y1)) / 2 > max(y1 - y0, by1 - by0) * 0.6:
                        continue
                    gap_a, gap_b = x0 - bx1, bx0 - x1
                else:
                    if abs((bx0 + bx1) - (x0 + x1)) / 2 > max(x1 - x0, bx1 - bx0) * 0.6:
                        continue
                    gap_a, gap_b = y0 - by1, by0 - y1
                if -0.001 <= gap_a <= GAP:
                    before |= chars
                if -0.001 <= gap_b <= GAP:
                    after |= chars
            kinds = {o + c for o, c in OPEN.items() if (o in before and c in after) or (o in after and c in before)}
            if len(kinds) == 1:
                found[kinds.pop() + symbol] += 1
                break
    return found


def glyph_counts(words):
    """2) 括弧の字の数（括弧だけの語と、符号の語に付いた括弧。注記の文の中の括弧は数えない）"""
    counts = Counter()
    for text, *_ in words:
        if set(text) <= CHARS or SYMBOL.match(text):
            counts.update(ch for ch in text if ch in CHARS)
    return counts


def check(path):
    """頁ごとの {"labels": {"【】FG4B": 10}, "balanced": 閉じ括弧の字の数＝対にできた数 か}"""
    out = {}
    for number, words in pages_words(path).items():
        labels = paired(words)
        glyphs = glyph_counts(words)
        by_kind = Counter()
        for key, count in labels.items():
            by_kind[key[:2]] += count
        closing = {o + c: glyphs.get(c, 0) for o, c in OPEN.items() if glyphs.get(c)}
        # 梁でない符号（床板の [S1] など）に付いた括弧も字には数えるので、字の方が多い頁は「梁でない括弧がある」だけ
        short = {kind: (glyphs.get(kind[1], 0), by_kind.get(kind, 0)) for kind in by_kind
                 if glyphs.get(kind[1], 0) < by_kind.get(kind, 0)}
        if labels or closing:
            out[number] = {"labels": dict(sorted(labels.items())), "closing_glyphs": closing,
                           "paired_more_than_glyphs": short}
    return out


def compare(independent, product_pages):
    """棚の比べ: 製品の記録（drawing_words の頁の brackets）と 1) の数が違う頁"""
    differs = {}
    for page in sorted(set(independent) | {int(p) for p in product_pages}, key=int):
        mine = Counter((independent.get(page) or {}).get("labels") or {})
        theirs = Counter(f"{k}{s}" for k, s, *_ in ((product_pages.get(str(page)) or {}).get("brackets") or []))
        if mine != theirs:
            differs[page] = {"only_independent": dict(mine - theirs), "only_product": dict(theirs - mine)}
    return differs


if __name__ == "__main__":
    print(json.dumps({path: check(path) for path in sys.argv[1:]}, ensure_ascii=False, indent=1))
