#!/usr/bin/env python3
"""断面リストの答え合わせ（製品のコードを使わない）。

PDF の文字の層から、断面リストの表（符号の見出しの行・階の見出し・断面 B×D の文字）を位置だけで読み取り、
「符号 × 階 → 断面」の正解の一覧にする。製品が読んだ符号表（read_trial.py が保存した結果の schedules）と突き合わせる。

  python3 schedule_key.py key --pdf <構造図の PDF> --page 50 --out <非公開の場所>/schedule-key-p50.json
  python3 schedule_key.py compare --key <schedule-key-p50.json> --trial <trial-….json>

読み方: 断面の文字（1,100x1,100・500x1,000）ごとに、真上にある符号の見出し（いちばん近い見出しの行で、横の位置が
最も近い符号）と、その見出しの行より下・断面の文字より上にある階の見出し（「2階」「R階」）を対応させる。
階の見出しが無い表（小梁・壁・床）は「共通」。顧客の図面と結果は repo に置かない。
"""
import argparse
import collections
import json
from pathlib import Path
import re
import subprocess
import unicodedata

WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>')
SYMBOL = re.compile(r"^[A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2}$")
# 鉄筋の径（D13・SD345 など）は符号の形をしているが、部材の符号ではない
REBAR = re.compile(r"^(?:S?D|HD|SBPD|UHD|USD|KSS)\d+[A-Za-z]{0,2}$")
SECTION = re.compile(r"^(\d{1,2},?\d{3}|\d{3})[xX×](\d{1,2},?\d{3}|\d{3})$")
FLOOR = re.compile(r"^(?:(\d{1,2})|(R)|(B\d)|(PH\d?))階$")


def norm(text):
    return unicodedata.normalize("NFKC", text or "").strip()


def page_words(pdf, page):
    xml = subprocess.run(["pdftotext", "-q", "-bbox", "-f", str(page), "-l", str(page), pdf, "-"],
                         capture_output=True, text=True, check=True).stdout
    return [(norm(text), (float(x0) + float(x1)) / 2, (float(y0) + float(y1)) / 2)
            for x0, y0, x1, y1, text in WORD.findall(xml) if norm(text)]


def floor_name(text):
    match = FLOOR.match(text)
    if not match:
        return None
    number, roof, basement, penthouse = match.groups()
    return f"{int(number)}F" if number else "RF" if roof else f"{basement}F" if basement else f"{penthouse}F"


def build_key(args):
    words = page_words(args.pdf, args.page)
    # 符号の見出しの行: 同じ高さ（±2pt）に符号の形の文字が 3 つ以上並ぶ行
    rows = collections.defaultdict(list)
    for text, x, y in words:
        if SYMBOL.match(text) and not REBAR.match(text):
            rows[round(y / 2)].append((x, y, text))
    # 見出しの行は、違う符号が 3 つ以上並ぶ行（同じ文字が並ぶ行は見出しではない）
    headers = sorted((sum(y for _, y, _ in row) / len(row), sorted(row)) for row in rows.values()
                     if len({text for _, _, text in row}) >= 3)
    floors = [(y, x, floor_name(text)) for text, x, y in words if floor_name(text)]
    cells = {}
    for text, x, y in words:
        match = SECTION.match(text)
        if not match:
            continue
        above = [header for header in headers if header[0] < y]
        if not above:
            continue
        header_y, symbols = above[-1]
        symbol_x, _, symbol = min(symbols, key=lambda item: abs(item[0] - x))
        # その符号の列の中にある断面だけを取る（列の幅は、隣の符号までの半分。端の列は隣の列と同じ幅）。
        # 1 つのマスに端部・中央の断面が横に並ぶ表（ハンチ付きの梁）があるので、符号の真下だけには限らない
        others = sorted(abs(other_x - symbol_x) for other_x, _, _ in symbols if other_x != symbol_x)
        if abs(symbol_x - x) > (others[0] / 2 if others else 60):
            continue
        # その表の左端の階の見出し（見出しの行の左端より左にあるもの）で、断面の文字より上のいちばん下
        left_edge = symbols[0][0]
        between = [(fy, name) for fy, fx, name in floors if header_y < fy <= y + 2 and fx < left_edge]
        floor = max(between)[1] if between else "共通"
        b, d = (int(value.replace(",", "")) for value in match.groups())
        cells.setdefault(f"{symbol}@{floor}", []).append([b, d])
    key = {"page": args.page, "cells": cells, "symbols": sorted({name.split("@")[0] for name in cells}),
           "headers": [[symbol for _, _, symbol in symbols] for _, symbols in headers]}
    Path(args.out).write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n")
    Path(args.out).chmod(0o600)
    print(json.dumps({"page": args.page, "header_rows": len(headers), "cells": len(cells), "symbols": len(key["symbols"]),
                      "floors": dict(collections.Counter(name.split("@")[1] for name in cells))}, ensure_ascii=False))


def compare(args):
    key = json.loads(Path(args.key).read_text())
    trial = json.loads(Path(args.trial).read_text())
    payload = trial.get("schedules") or {}
    rows = payload.get("schedules") or payload.get("items") or (payload if isinstance(payload, list) else [])
    product = collections.defaultdict(list)
    for row in rows:
        if row.get("source_page") not in (None, key["page"]):
            continue
        sizes = sorted(round(float(row[name]) * 1000) for name in ("width", "depth", "height") if row.get(name))
        product[f"{row.get('symbol')}@{row.get('floor_scope') or '共通'}"].append(sizes)
    upper = lambda name: name.split("@")[0].upper() + "@" + name.split("@")[1]     # noqa: E731（製品は符号を大文字で持つ）
    by_upper = collections.defaultdict(list)
    for name, values in product.items():
        by_upper[upper(name)].extend(values)
    same, different, missing = 0, [], []
    for name, sections in sorted(key["cells"].items()):
        found = by_upper.get(upper(name))
        if not found:
            missing.append(name)
        elif any(sorted(section) == sizes[:2] or sorted(section) == sizes for section in sections for sizes in found):
            same += 1
        else:
            different.append({"cell": name, "drawing": sections, "product": found})
    extra = sorted(name for name in by_upper if name not in {upper(k) for k in key["cells"]})
    # 1 つのマスに断面が 2 つ以上ある符号（端部と中央で断面が違う）。製品の表は 1 つの断面しか持てない
    multi = sorted(name for name, sections in key["cells"].items() if len({tuple(s) for s in sections}) > 1)
    report = {"page": key["page"], "cells_in_drawing": len(key["cells"]), "same": same, "cells_with_two_sections": multi,
              "different": different[:30], "missing_in_product": missing[:40],
              "product_rows_for_page": sum(len(v) for v in product.values()), "only_in_product": extra[:40]}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
        Path(args.out).chmod(0o600)


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    p_key = sub.add_parser("key")
    p_key.add_argument("--pdf", required=True)
    p_key.add_argument("--page", type=int, required=True)
    p_key.add_argument("--out", required=True)
    p_cmp = sub.add_parser("compare")
    p_cmp.add_argument("--key", required=True)
    p_cmp.add_argument("--trial", required=True)
    p_cmp.add_argument("--out")
    args = parser.parse_args()
    {"key": build_key, "compare": compare}[args.command](args)


if __name__ == "__main__":
    main()
