#!/usr/bin/env python3
"""読取の答え合わせ（製品のコードを使わない）。

PDF の文字の層（CAD が書き出した文字そのもの）から、伏図に書かれた部材の符号と位置を取り出して
「正解の一覧」にし、AI が読んだ部材（read_trial.py が保存した結果）と突き合わせる。

  python3 reading_key.py key --pdf <構造図の PDF> --page 39 --out <非公開の場所>/key-p39.json
  python3 reading_key.py compare --key <key-p39.json> --trial <trial-….json> --floor 2F

正解に入るのは「符号だけで 1 語になっている文字」（例: B1、b70B、【b70】、PG1A）。通り芯の記号と、
文の中に出てくる符号（「スラブは、S15とする。」など）は入らない。柱と、符号が省略された床板は
図面に文字が無いので正解に入らない（＝ここで測れるのは、符号が書かれた梁・床板の拾い漏れ）。
顧客の図面と結果は repo に置かない。
"""
import argparse
import collections
import json
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>')
SYMBOL = re.compile(r"^[\[<【(〔]?([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})[\]>】)〕]?$")
GRID = re.compile(r"^[XY][A-Z]?\d+[a-z]?$")


def norm(text):
    return unicodedata.normalize("NFKC", text or "").strip()


def bare(name):
    """括弧の印（【】〈〉[] など。梁の天端の違いを表す）を外した符号"""
    m = SYMBOL.match(norm(name))
    return m.group(1) if m else norm(name)


def page_words(pdf, page):
    xml = subprocess.run(["pdftotext", "-q", "-bbox", "-f", str(page), "-l", str(page), pdf, "-"],
                         capture_output=True, text=True, check=True).stdout
    size = re.search(r'<page width="([\d.]+)" height="([\d.]+)"', xml)
    width, height = float(size.group(1)), float(size.group(2))
    words = [(float(a), float(b), float(c), float(d), norm(w)) for a, b, c, d, w in WORD.findall(xml)]
    # 回転して置かれた頁は、文字の座標が回した後の向きで出る（幅と高さが入れ替わる）
    if words and max(c for _, _, c, _, _ in words) > width * 1.02:
        width, height = height, width
    return width, height, words


def build_key(args):
    width, height, words = page_words(args.pdf, args.page)
    symbols, grids = [], []
    for x0, y0, x1, y1, text in words:
        entry = {"text": text, "x": round((x0 + x1) / 2 / width, 5), "y": round((y0 + y1) / 2 / height, 5),
                 # 縦書き（90 度回した文字）は、文字の枠が縦長になる。梁の向きの手がかり
                 "r": 1 if len(text) >= 2 and (y1 - y0) > (x1 - x0) * 1.3 else 0}
        if GRID.match(text):
            grids.append(entry)
        elif SYMBOL.match(text):
            entry["symbol"] = bare(text)
            symbols.append(entry)
    counts = collections.Counter(s["symbol"] for s in symbols)
    key = {"page": args.page, "page_size_pt": [width, height], "words": len(words), "grid_labels": len(grids),
           "symbols": symbols, "symbol_total": len(symbols), "symbol_kinds": len(counts),
           "by_prefix": dict(collections.Counter(re.match(r"[A-Za-z]+", s["symbol"]).group(0) for s in symbols).most_common())}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(key, ensure_ascii=False, indent=1) + "\n")
    out.chmod(0o600)
    print(json.dumps({k: key[k] for k in ("page", "words", "grid_labels", "symbol_total", "symbol_kinds", "by_prefix")},
                     ensure_ascii=False))


def member_box(member):
    """AI が返した図面上の位置（左上 0,0・右下 1,1）。製品の応答の中で持ち方が複数あるので順に探す"""
    for holder in (member, member.get("properties") or {}, member.get("input_evidence") or {},
                   member.get("reading_observation") or {}, member.get("source") or {}):
        if not isinstance(holder, dict):
            continue
        for name in ("bbox_2d", "source_bbox", "bbox"):
            box = holder.get(name)
            if isinstance(box, (list, tuple)) and len(box) == 4 and all(isinstance(v, (int, float)) for v in box):
                return [float(v) for v in box]
    return None


def distance_to_member(token, box):
    """符号の文字から、部材の位置（枠）までの距離（頁の幅を 1 とした長さ）。枠の中なら 0"""
    dx = max(box[0] - token["x"], 0.0, token["x"] - box[2])
    dy = max(box[1] - token["y"], 0.0, token["y"] - box[3])
    return (dx * dx + dy * dy) ** 0.5


def compare(args):
    """正解の一覧の符号 1 つずつに、同じ符号の部材を 1 対 1 で対応させる。

    対応は近い組から決める（2026-11-11 改め。以前は「一覧の順に、許容内で最初に見つかった部材」を取っていたので、
    2m 間隔で並ぶ同じ符号の小梁で隣どうしを取り違え、後の符号が「場所が違う」に数えられていた）。
    --exclude で、数えない符号（鉄骨の部材など）を、その頭の文字で外せる。
    """
    key = json.loads(Path(args.key).read_text())
    trial = json.loads(Path(args.trial).read_text())
    members = (trial.get("members") or {}).get(args.floor) or []
    margin = args.margin
    excluded = tuple(args.exclude or ())
    tokens = [t for t in key["symbols"] if not (excluded and t["symbol"].startswith(excluded))]
    by_name = collections.defaultdict(list)
    for index, member in enumerate(members):
        by_name[bare(member.get("name"))].append((index, member_box(member)))
    pairs = []
    for t_index, token in enumerate(tokens):
        for m_index, box in by_name.get(token["symbol"], []):
            if box:
                pairs.append((distance_to_member(token, box), t_index, m_index))
    pairs.sort()
    token_member, used = {}, set()
    for distance, t_index, m_index in pairs:
        if distance <= margin and t_index not in token_member and m_index not in used:
            token_member[t_index] = (m_index, distance)
            used.add(m_index)
    matched_near = len(token_member)
    matched_name_only, missing = 0, collections.Counter()
    for t_index, token in enumerate(tokens):
        if t_index in token_member:
            continue
        spare = [i for i, _ in by_name.get(token["symbol"], []) if i not in used]
        if spare:
            used.add(spare[0])
            matched_name_only += 1
        else:
            missing[token["symbol"]] += 1
    key_counts = collections.Counter(t["symbol"] for t in tokens)
    ai_counts = collections.Counter(bare(m.get("name")) for m in members)
    extra = {name: count - key_counts.get(name, 0) for name, count in ai_counts.items()
             if count > key_counts.get(name, 0)}
    total = len(tokens)
    distances = sorted(distance for _, distance in token_member.values())
    report = {
        "page": key["page"], "floor": args.floor, "margin": margin, "excluded_prefixes": list(excluded),
        "key_symbols": total, "key_symbols_before_exclusion": key["symbol_total"],
        "ai_members": len(members), "ai_members_with_box": sum(1 for m in members if member_box(m)),
        "matched_same_name_and_place": matched_near, "matched_same_name_only": matched_name_only,
        "missing": total - matched_near - matched_name_only,
        "recall_name": round((matched_near + matched_name_only) / total, 4) if total else None,
        "recall_name_and_place": round(matched_near / total, 4) if total else None,
        "distance_median": round(distances[len(distances) // 2], 4) if distances else None,
        "distance_max": round(distances[-1], 4) if distances else None,
        "missing_by_symbol": dict(missing.most_common(30)),
        "ai_more_than_key": dict(sorted(extra.items(), key=lambda kv: -kv[1])[:30]),
        "ai_by_type": dict(collections.Counter(m.get("type") for m in members).most_common()),
    }
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
        Path(args.out).chmod(0o600)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_key = sub.add_parser("key")
    p_key.add_argument("--pdf", required=True)
    p_key.add_argument("--page", type=int, required=True)
    p_key.add_argument("--out", required=True)
    p_cmp = sub.add_parser("compare")
    p_cmp.add_argument("--key", required=True)
    p_cmp.add_argument("--trial", required=True)
    p_cmp.add_argument("--floor", required=True)
    p_cmp.add_argument("--margin", type=float, default=0.02, help="位置の許容（頁の幅・高さに対する割合）")
    p_cmp.add_argument("--exclude", nargs="*", help="数えない符号の頭の文字（鉄骨の部材など。例: sb sP SG SB SC sC）")
    p_cmp.add_argument("--out")
    args = parser.parse_args()
    {"key": build_key, "compare": compare}[args.command](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
