"""黄金の図の組を選ぶ（板 T-G0 の (1)・2026-11-29 翔さん決定 18 の 2）。製品のコードを使わない（標準の Python と poppler の
pdftotext だけ）。AI を使わない。図面と組は非公開の棚（~/backups/formwork-cad/answer-shelf/golden/・権限 700）に置き、
リポジトリには数だけを書く（顧客の図面・図の題を repo に入れない）。

何を決めるか:
- 図の種類と題: 文字の層（pdftotext -bbox）の語から、この道具の規則（KIND_RULES）だけで決める。製品の図の種類の判定は使わない。
  題の語が図の枠の中か、枠のすぐ下にあれば「図の題」。どの枠にも属さず、頁でいちばん大きい字の題の語は「頁の題」とし、
  その頁でいちばん大きい題の無い枠をその種類の図とする。文字の層の無い頁・題の無い枠は種類を「確認待ち」とし、別に数える
  （ループが目で読んで種類を決めない）。
- 図の枠: 製品の図の検出（detector_frames.py の出力・図の検出の版 1）を 1 回だけ借りて凍結する。枠は頁の左上を原点とする
  pt（72dpi の画素と同じ）。枠は読む範囲の入力で、正解ではない（正解は (2) で文字の層と線の座標から規則で付ける）。
- 選び方: 図面ごと・種類ごとの枠（QUOTAS）に、候補を頁・上から・左からの順に並べ、違う頁を先に、等間隔に選ぶ（同じ入力なら
  同じ組になる）。候補が枠より少なければ全部（足りない数を記録に残す）。

使い方:  python3 -I golden_select.py <棚の golden の場所> <出力 figures-v1.json>
  <棚>/pdf/<図面>.pdf・<棚>/frames/<図面>.json（detector_frames.py）・<棚>/words/<図面>.html（pdftotext -bbox。無ければ作る）
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

# 図面 → 案件・資料の種類（構造図／意匠図）。どの図面も同じ規則で読む（案件ごとの規則は無い）
SOURCES = {
    "gifu-structural": {"case": "岐阜", "document": "構造図"},
    "gifu-architectural": {"case": "岐阜", "document": "意匠図"},
    "yellowhat": {"case": "イエローハット", "document": "構造図"},
    "drainage": {"case": "排水処理棟", "document": "構造図"},
}

# 種類の規則（上から先に当てる）。題は NFKC・空白を除いた語。末尾の「(1)」「その2」などの番号は外して当てる
KIND_RULES = [
    ("矩計図", r"矩計"),
    ("平面詳細図", r"平面詳細図$"),
    ("階段詳細図", r"階段.*詳細図$"),
    ("仕上表", r"仕上表$"),
    ("軸組図", r"軸組図$"),
    ("断面", r"([A-Z0-9]{1,3}-[A-Z0-9]{1,3}断面|[A-Z]断面|断面図)$"),
    ("符号表", r"(リスト|符号表|断面表)$"),
    ("伏図", r"伏図$"),
    ("詳細図", r"詳細図$"),
]
PENDING = "確認待ち"
# 構造図の断面は意匠図にもある（断面図）ので、資料の種類で名前を分ける
DOCUMENT_KIND = {("意匠図", "断面"): "意匠の断面図"}
INDEX_WORDS = ("図面リスト", "図面目録")          # 図面の一覧の頁（項目の語は題ではない）
NOT_TITLE = re.compile(r"[、。,，:：]|による|参照|とする|^[・\-－]|地質|柱状")   # 地質・柱状図は躯体の図でない
MAX_TITLE_CHARS = 24
BELOW_REACH_SHARE = 0.04                         # 枠のすぐ下の題とみる距離（頁の短い辺に対する割合）
SMALL_FRAME_SHARE = 0.1                          # 頁の題の図の枠がこれより小さい（頁の面積の割合）なら頁全体を枠にする
                                                 # （表は頁幅の罫線が検出で消え、見出しの小さな塊しか残らない）
CHAIN_WORDS = 3                                  # 題は語に分かれて入る（「C-C断」「面」・縦書き）。右か下の隣を 3 語までつなぐ
CHAIN_HEAD_CHARS = 8                             # つなぐ時の頭の語の字数の上限（「YA4通」＋「軸組図」はつなぎ、図枠の
                                                 # 工事名・寸法の語＋「1階伏図」はつながない）
QUOTAS = {
    "gifu-structural": {"断面": 3, "軸組図": 4, "符号表": 4, "伏図": 3, "詳細図": 2},
    "gifu-architectural": {"矩計図": 3, "平面詳細図": 4, "階段詳細図": 3, "仕上表": 3, "意匠の断面図": 2},
    "yellowhat": {"断面": 3, PENDING: 4},
    "drainage": {PENDING: 6},
}


def norm(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def title_kind(text: str, document: str) -> str | None:
    """語 → 図の種類（題らしくない語は None）"""
    s = norm(text)
    if not s or len(s) > MAX_TITLE_CHARS or NOT_TITLE.search(s):
        return None
    s = re.sub(r"(\(\d+\)|その\d+|[-－]?\d+)$", "", s)
    for kind, pattern in KIND_RULES:
        if re.search(pattern, s):
            return DOCUMENT_KIND.get((document, kind), kind)
    return None


def read_words(html_text: str) -> dict[int, list[tuple[str, float, float, float, float]]]:
    pages: dict[int, list] = {}
    for number, chunk in enumerate(html_text.split("<page ")[1:], 1):
        pages[number] = [(html.unescape(w[4]), float(w[0]), float(w[1]), float(w[2]), float(w[3]))
                         for w in re.findall(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" '
                                             r'yMax="([\d.]+)">(.*?)</word>', chunk)]
    return pages


CELL = 24.0                                      # 隣の語を探す格子の目（pt）


def _grid(words) -> dict[tuple[int, int], list[int]]:
    grid: dict[tuple[int, int], list[int]] = {}
    for j, (_u, a0, b0, a1, b1) in enumerate(words):
        for gx in range(int(a0 // CELL), int(a1 // CELL) + 1):
            for gy in range(int(b0 // CELL), int(b1 // CELL) + 1):
                grid.setdefault((gx, gy), []).append(j)
    return grid


def _next_word(words, index, grid):
    """右（同じ行）か下（同じ列・縦書き）のすぐ隣の語の番号（字の太さの 1 倍の隙間まで）"""
    _t, x0, y0, x1, y1 = words[index]
    h, w = y1 - y0, x1 - x0
    best = None
    near = {j for gx in range(int(x0 // CELL), int((x1 + h) // CELL) + 1)
            for gy in range(int(y0 // CELL), int((y1 + w) // CELL) + 1) for j in grid.get((gx, gy), ())}
    for j in sorted(near):
        _u, a0, b0, a1, b1 = words[j]
        if j == index:
            continue
        right = min(y1, b1) - max(y0, b0) > 0.5 * min(h, b1 - b0) and 0 <= a0 - x1 <= h
        below = min(x1, a1) - max(x0, a0) > 0.5 * min(w, a1 - a0) and 0 <= b0 - y1 <= w and h >= 0.8 * w
        if right or below:
            gap = (a0 - x1) if right else (b0 - y1)
            if best is None or gap < best[0]:
                best = (gap, j)
    return best[1] if best else None


def titles_on_page(words, document: str) -> list[tuple[str, str, tuple]]:
    """頁の題の候補（題・種類・枠）。語ごとに隣を CHAIN_WORDS 語までつなぎ、種類の決まる一番長い物。語は重ねて使わない"""
    found, used = [], set()
    grid = _grid(words)
    for i in range(len(words)):
        if i in used:
            continue
        chain, best = [i], None
        while True:
            text = "".join(words[k][0] for k in chain)
            kind = title_kind(text, document)
            if kind:
                best = (text, kind, list(chain))
            if len(chain) >= CHAIN_WORDS or len(norm(text)) >= MAX_TITLE_CHARS \
                    or len(norm(words[i][0])) > CHAIN_HEAD_CHARS:
                break
            nxt = _next_word(words, chain[-1], grid)
            if nxt is None or nxt in chain or nxt in used:
                break
            chain.append(nxt)
        if best:
            text, kind, parts = best
            used.update(parts)
            box = (min(words[k][1] for k in parts), min(words[k][2] for k in parts),
                   max(words[k][3] for k in parts), max(words[k][4] for k in parts))
            found.append((norm(text), kind, box))
    return found


def _gap(point, box) -> float:
    dx = max(box[0] - point[0], 0.0, point[0] - box[2])
    dy = max(box[1] - point[1], 0.0, point[1] - box[3])
    return (dx * dx + dy * dy) ** 0.5


def _inside(point, box) -> bool:
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def page_candidates(words, frames, size, document: str) -> list[dict]:
    """1 頁の候補の図（種類・題・題の枠・図の枠・種類の出どころ）"""
    boxes = [tuple(f["bbox"]) for f in frames if f.get("bbox")]
    if not words:                                 # 文字の層の無い頁: 題の無い枠だけ（確認待ち）
        return [{"kind": PENDING, "kind_from": "文字の層なし", "title": None, "title_bbox": None, "frame": list(b)}
                for b in boxes]
    if any(norm(w[0]).startswith(INDEX_WORDS) for w in words):
        return []                                 # 図面の一覧の頁
    reach = BELOW_REACH_SHARE * min(size)
    titled: dict[int, dict] = {}
    loose: list[tuple[float, str, str, tuple]] = []
    for text, kind, (x0, y0, x1, y1) in titles_on_page(words, document):
        centre = ((x0 + x1) / 2, (y0 + y1) / 2)
        holders = [i for i, b in enumerate(boxes) if _inside(centre, b)]
        if not holders:                           # 枠のすぐ下（題の札が図の下に離れて描かれる）
            holders = [i for i, b in enumerate(boxes) if b[0] <= centre[0] <= b[2] and 0 <= y0 - b[3] <= reach]
        if not holders:                           # 枠の横（縦書きの題が図の脇に描かれる）。いちばん近い枠
            near = [(_gap(centre, b), i) for i, b in enumerate(boxes) if _gap(centre, b) <= reach]
            holders = [min(near)[1]] if near else []
        if holders:
            owner = min(holders, key=lambda i: (boxes[i][2] - boxes[i][0]) * (boxes[i][3] - boxes[i][1]))
            titled.setdefault(owner, {"kind": kind, "kind_from": "図の題", "title": text,
                                      "title_bbox": [x0, y0, x1, y1], "frame": list(boxes[owner])})
        else:
            loose.append((min(y1 - y0, x1 - x0), text, kind, (x0, y0, x1, y1)))
    out = list(titled.values())
    if loose:                                     # 頁の題（いちばん大きい字）→ 題の無い枠のうちいちばん大きい物
        text, kind, tb = max(loose, key=lambda item: item[0])[1:]
        free = [i for i in range(len(boxes)) if i not in titled]
        area = lambda b: (b[2] - b[0]) * (b[3] - b[1])  # noqa: E731
        big = max(free, key=lambda i: area(boxes[i])) if free else None
        if big is not None and area(boxes[big]) >= SMALL_FRAME_SHARE * size[0] * size[1]:
            out.append({"kind": kind, "kind_from": "頁の題", "title": text, "title_bbox": list(tb),
                        "frame": list(boxes[big])})
        elif size[0] and size[1]:
            out.append({"kind": kind, "kind_from": "頁の題", "title": text, "title_bbox": list(tb),
                        "frame": [0.0, 0.0, float(size[0]), float(size[1])], "frame_whole_page": True})
    for i, b in enumerate(boxes):                 # 題の無い枠（種類が文字から決まらない）
        if i not in titled and not any(c["frame"] == list(b) for c in out):
            out.append({"kind": PENDING, "kind_from": "題なし", "title": None, "title_bbox": None, "frame": list(b)})
    return out


def spread(candidates: list[dict], count: int) -> list[dict]:
    """違う頁を先に、頁・上・左の順で等間隔に count 個（同じ入力なら同じ結果）"""
    ordered = sorted(candidates, key=lambda c: (c["page"], round(c["frame"][1]), round(c["frame"][0])))
    seen, firsts, rest = set(), [], []
    for c in ordered:
        (rest if c["page"] in seen else firsts).append(c)
        seen.add(c["page"])
    pool = firsts + rest
    if len(pool) <= count:
        return pool
    if len(firsts) >= count:
        pool = firsts
    step = len(pool) / count
    return [pool[int(i * step)] for i in range(count)]


def select(golden: Path) -> dict:
    figures, shortfall, counts = [], {}, {}
    sources = {}
    for name, meta in SOURCES.items():
        pdf = golden / "pdf" / f"{name}.pdf"
        words_file = golden / "words" / f"{name}.html"
        if not words_file.exists():
            words_file.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["pdftotext", "-bbox", str(pdf), str(words_file)], check=True, capture_output=True)
        words = read_words(words_file.read_text(encoding="utf-8", errors="ignore"))
        frames_file = golden / "frames" / f"{name}.json"
        frames = json.loads(frames_file.read_text(encoding="utf-8"))
        sources[name] = {**meta, "pdf_sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
                         "frames_sha256": hashlib.sha256(frames_file.read_bytes()).hexdigest(),
                         "pages": frames["pages"], "detector_version": frames["reader_version"]}
        by_kind: dict[str, list] = {}
        for page, record in frames["by_page"].items():
            size = tuple(record.get("size") or (0, 0))
            for c in page_candidates(words.get(int(page)), record["figures"], size, meta["document"]):
                c.update(page=int(page), page_size=list(size))
                by_kind.setdefault(c["kind"], []).append(c)
        counts[name] = {k: len(v) for k, v in sorted(by_kind.items())}
        for kind, quota in QUOTAS[name].items():
            chosen = spread(by_kind.get(kind, []), quota)
            if len(chosen) < quota:
                shortfall[f"{name}:{kind}"] = quota - len(chosen)
            for c in chosen:
                figures.append({"source": name, "case": meta["case"], "document": meta["document"], **c,
                                "frame_from": "頁全体（検出の枠が小さい）" if c.pop("frame_whole_page", False)
                                else f"製品の図の検出 版 {frames['reader_version']}（凍結）",
                                "truth": PENDING if kind == PENDING else "未（(2) で規則から付ける）"})
    for number, f in enumerate(figures, 1):
        f["id"] = f"G-{number:03d}"
        f["frame"] = [round(v, 1) for v in f["frame"]]
    return {"version": 1, "sources": sources, "candidates": counts, "shortfall": shortfall,
            "kinds": {k: sum(1 for f in figures if f["kind"] == k) for k in sorted({f["kind"] for f in figures})},
            "pending": sum(1 for f in figures if f["kind"] == PENDING), "figures": figures}


def main() -> int:
    golden, out = Path(sys.argv[1]), Path(sys.argv[2])
    result = select(golden)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"figures": len(result["figures"]), "kinds": result["kinds"], "pending": result["pending"],
                      "shortfall": result["shortfall"],
                      "by_case": {c: sum(1 for f in result["figures"] if f["case"] == c)
                                  for c in sorted({f["case"] for f in result["figures"]})}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
