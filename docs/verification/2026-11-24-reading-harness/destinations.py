#!/usr/bin/env python3
"""段 0 の 5: 頁・図・符号の「行き先」を、PDF の文字の層と取込の結果（部材・捨てた記録）だけで数える。製品のコードも AI も使わない。

  destinations.py <PDF> <読み.json（read_trial の保存）> [案件の設定.json] --pages 37:基礎 38:1F …  [--read-text 43,44,…]
符号 1 つの行き先: member（符号の文字の位置の部材）／member_name（同じ符号の部材が余っている）／fate（取込の記録: 置けない・部材でない・鉄骨・外した柱）／none（どれでもない）
数え方は粗い側（member_name は位置を見ない）なので、none は「少なくともこれだけ」。
"""
import argparse
import collections
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "2026-11-11-real-reading"))
import reading_key  # noqa: E402

TITLE = re.compile(r"(伏図|軸組図|断面図|断面|詳細図|リスト|矩計図|立面図|芯線図|符号図|配筋図|要領図\d?)$")


def figure_titles(pdf):
    """頁ごとの図の題（図枠の題と目次を除く）。同じ題が 2 回ある時は 1 つ"""
    out = subprocess.run(["pdftotext", "-bbox-layout", pdf, "-"], capture_output=True, text=True, check=True).stdout
    pages = []
    for body in re.split(r"<page ", out)[1:]:
        found = []
        for m in re.finditer(r'<line xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</line>', body, re.S):
            text = unicodedata.normalize("NFKC", "".join(html.unescape(x) for x in re.findall(r">([^<]+)</word>", m[5])))
            size = min(float(m[4]) - float(m[2]), float(m[3]) - float(m[1]))
            if TITLE.search(text) and len(text) <= 24 and 7.0 <= size <= 8.0 and "による" not in text:
                found.append(text)
        pages.append(sorted(set(found)))
    return pages


def head(text):
    return re.sub(r"[\]>】)〕].*$", "", re.sub(r"^[\[<【(〔]", "", unicodedata.normalize("NFKC", text or "")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("trial"); ap.add_argument("settings", nargs="?")
    ap.add_argument("--pages", nargs="+", required=True)
    ap.add_argument("--other-figures", help="case.json（crop.py の枠）。この枠の中の符号は、伏図でない図（断面）の符号として分ける")
    args = ap.parse_args()
    trial = json.load(open(args.trial))
    discards = (json.load(open(args.settings)) if args.settings else {}).get("import_discards") or []
    titles = figure_titles(args.pdf)
    boxes = [a["box_pt"] for a in json.load(open(args.other_figures))["arms"].values() if a.get("box_pt")] if args.other_figures else []
    result = {"pages": len(titles), "figure_titles": sum(map(len, titles)), "symbols": {}}
    for item in args.pages:
        page, floor = int(item.split(":")[0]), item.split(":")[1]
        w, h, words = reading_key.page_words(args.pdf, page)
        symbols = []
        for x0, y0, x1, y1, t in words:
            if not reading_key.GRID.match(t) and reading_key.SYMBOL.match(t):
                symbols.append((head(t), (x0 + x1) / 2 / w, (y0 + y1) / 2 / h))
        spots, names = [], collections.Counter()
        for m in trial["members"].get(floor, []):
            ai = m.get("ai_extracted") or {}
            lab = ((ai.get("plan_read") or {}).get("input_evidence") or {}).get("label")
            hits = [(head(lab["text"]), lab["x"], lab["y"])] if lab else []
            hits += [(head(c["text"]), (c["bbox_2d"][0] + c["bbox_2d"][2]) / 2, (c["bbox_2d"][1] + c["bbox_2d"][3]) / 2) for c in ai.get("pdf_text_candidates") or []]
            spots += hits
            for part in re.split(r"[/(（]", unicodedata.normalize("NFKC", m.get("name") or "")):   # 「F2 (FP1)」「FP1/F2」は 2 つの符号
                names[head(part).strip()] += 1
        record = next((d for d in discards if d.get("page") == page), {})
        fates = collections.Counter()
        for kind, counted in (record.get("symbol_fates") or {}).items():
            for s, n in counted.items():
                fates[head(s)] += n
        steel = {head(s) for s in record.get("steel_symbols") or []}
        removed = {head(s) for s in record.get("columns_removed_symbols") or []}
        out, none, left = collections.Counter(), collections.Counter(), []
        for s, x, y in symbols:
            if any(s == n and abs(x - u) <= 0.006 and abs(y - v) <= 0.006 for n, u, v in spots):
                out["member"] += 1; names[s] -= 1
            else:
                left.append((s, any(b[0] <= x * w <= b[2] and b[1] <= y * h <= b[3] for b in boxes)))
        for s, other in sorted(left, key=lambda v: v[1]):   # 伏図の中の符号から先に当てる
            if names[s] > 0:
                names[s] -= 1; out["member_name"] += 1
            elif fates[s] > 0:
                fates[s] -= 1; out["fate"] += 1
            elif s in steel or s in removed:
                out["fate"] += 1
            else:
                out["none_in_other_figure" if other else "none"] += 1
                none[("断面の " if other else "") + s] += 1
        result["symbols"][item] = {"words": len(symbols), **out, "titles_on_page": len(titles[page - 1])}
        print(item, dict(result["symbols"][item]), "行き先なし:", dict(none), "題:", titles[page - 1], file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False, indent=1))


main()
