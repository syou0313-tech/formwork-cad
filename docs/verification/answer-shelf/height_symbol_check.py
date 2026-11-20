"""壁の下書きの物差しが無い区間（区間の柱の面・上の部材の下端が分からない）の 1 件ずつの確かめ（答えの棚の道具・2026-11-20・
翔さん決定 2026-11-20 10:xx「高さの記号を読む：推測を確定させてから作業に移る」の段 0。製品のコードは変えない）。

2 つの段:
- collect: 使い捨てのコンテナで、計算後の写しと図面から、区間ごとに
  (b) 壁の平面の矩形（両端の通りの間 × 壁の厚さ）の真下・真上にある部材（種類・符号・頁・天端／下端の FL からの差）と、
      その部材の高さが図面の記号から読んだ物か既定（取込の印 ``level.assumed``）か、今の値（読取確認・答えで直した値）を出す。
      物差しを作る段取り（``story_boxes``・``build_section``）が使った部材か、階の境で外した部材かも分ける。
  (a) 伏図の頁の文字のうち、区間の周り（壁の向きは両端の通りの間、厚さの向きは隣の平行な通りまで）にある
      高さの記号（FL±・SL・GL・天端・下端・括弧の数・±の数）と部材の符号を、壁の階の頁・上の階の頁ごとに出す。
      伏図の帯に無い区間（``unmatched``）は、同じ通りの帯の鍵と、区間の周りの壁の符号も出す。
- classify: collect の結果だけから（製品のコードを使わない）結論を 4 つに分け、件数と㎡（区間の長さ × 階の高さの上限）を数える。
  ① 記号はあるのにソフトが読んでいない ② 部材自体が読めていない ③ 図面にも本当に無い ④ その他（決めた理由を行ごとに残す）。
- labels: 使い捨てのコンテナで、伏図の頁の文字を製品の部品（頁の文字の取り出し ``_extract_pdf_text_evidence``・
  符号の候補の取り出し ``candidate_labels``）に通し、「符号＋括弧の数」が 1 語になった文字（``B1(-100)``）のうち
  候補に入らなかった物を、頭の符号の符号表の種類と一緒に数える（AI は使わない。2026-11-20 第 35 回）。
- match: 使い捨てのコンテナで、labels の結果の落ちた梁の語を頁の通りの位置で図の座標に直し、その階の同じ向きの梁と照らす。
  無ければ同じ位置のほかの階の梁の計算済みの型枠の㎡ を見込みとして出す（AI は使わない。2026-11-20 第 36 回）。
- crossref: ホストで、classify の区間ごとに、match の「その階に梁が無い」語が区間の下（壁の階の伏図）か上（上の階の伏図）に
  載るかを数える（JSON だけ。2026-11-20 第 37 回）。
- crop: 使い捨てのコンテナで、collect の結果の区間ごとに壁の階と上の階の伏図の区間の周りを切り出し、通り（赤）・壁の帯（青）・
  周りの梁と基礎梁（緑）を描き込む（絵の確かめ用。製品のコードは頁の通りの位置 ``page_frames`` だけ使う）。

使い方:
  docker run --rm --network none --memory 3g -v <作業ツリー>/backend:/app:ro -v <この置き場>:/tool:ro \\
    -v ~/backups/formwork-cad/answer-shelf:/shelf:ro -v <出力>:/out -w /app --entrypoint python \\
    formwork-cad-backend:constraints-check-20261110 /tool/height_symbol_check.py collect \\
    --dump /shelf/snapshots/structural-set-2093/<計算後の写し>.sql.gz --project <案件> --pdf <図面>.pdf \\
    --drafts /shelf/experiments/20261120-elevation-walls/drafts-1.json --out /out/<結果>.json
  python3 -I height_symbol_check.py classify <結果>.json [--out <分け>.json]
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

LEVEL_TYPES = {"SLB", "GIR", "BEM", "FGB", "FND", "UPS"}
COLUMN_TYPES = {"COL"}
REACH_M = 3.0      # 壁の厚さの向きに、これ以内の部材を「区間の周りの部材」に出す（gap_mm で離れを残す。ずれて置かれた部材も拾う・棚だけの決め）
# 高さの記号（文字の層の語 1 つ）: FL±・SL・GL・天端・下端・括弧の数・±の数
HEIGHT_RE = re.compile(r"(?:\d?[FSG]L|天端|下端|梁天|スラブ天|段差|下り|上り|レベル)|^[（(\[【<＜≪][+\-−－±]?\d{2,4}[)）\]】>＞≫]$"
                       r"|^[+\-−－±]\d{2,4}$")
# 部材の符号（梁・床板・壁・基礎梁）
SYMBOL_RE = re.compile(r"^(?:\d?[FC]?G|\d?B|b|FB|FG|\d?S|FS|CS|DS|W|EW|SW|KW)\d{1,3}[A-Za-z]?$")
WALL_SYMBOL_RE = re.compile(r"^(?:W|EW|SW|KW|RW)\d{1,3}[A-Za-z]?$")
VOID_RE = re.compile(r"階段|吹抜|吹き抜け|EV|エレベ|PS|DS|EPS|OPEN|開口|ドライエリア|ピット")


def _overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def _member_level(raw: dict) -> dict:
    """部材の高さの出どころ: 取込の印（ai_extracted.input_evidence）と今の値（properties.input_review）"""
    try:
        ai = json.loads(raw.get("ai_extracted") or "{}") or {}
    except ValueError:
        ai = {}
    try:
        props = json.loads(raw.get("properties") or "{}") or {}
    except ValueError:
        props = {}
    ev = ai.get("input_evidence") or {}
    raw_ev = ev.get("raw_input_evidence") or {}
    unresolved = set(ev.get("unresolved_fields") or []) | set(raw_ev.get("unresolved_fields") or [])
    review = props.get("input_review") or {}
    return {"assumed": "level.assumed" in unresolved, "special": "level.special" in unresolved,
            "read_text": (raw_ev.get("level") or {}).get("source_text"),
            "level_source": ai.get("level_source"),
            "now_m": review.get("level_value_m"), "now_ref": review.get("level_reference"),
            "note": (review.get("note") or "")[:60], "human": bool(props.get("human_modified"))}


def collect(args):
    sys.path.insert(0, "/app")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import hashlib
    from elevation_product_score import page_words
    from wall_build_check import frame_rows, member_rows, read_dump, reason_rows, _num
    from src.services.page_frames import page_frames
    from src.services.wall_answer_build import WallAnswer
    from src.services.wall_answer_sync import plan_answered_walls, section_index
    from src.services.wall_bands import schedule_from_rows
    from src.services.wall_sections import (build_section, column_shifts, grid_position, member_boxes, story_boxes,
                                            wall_section)
    from src.services.watches.drawing_words import read_drawing

    dump_path = Path(args.dump)
    data = read_dump(dump_path, args.project)
    pdf_path = Path(args.pdf)
    pdf = pdf_path.read_bytes()
    pdf_sha = hashlib.sha256(pdf).hexdigest()
    drawing = next(d for d in data["drawings"] if d.get("content_sha256") == pdf_sha)
    frames = page_frames(frame_rows(data["members"])).get(drawing["id"]) or {}
    schedule = schedule_from_rows([{"symbol": r["symbol"], "member_type": r["member_type"], "width": _num(r["width"])}
                                   for r in data["schedules"]])
    record = read_drawing(pdf, int(drawing["page_count"]), schedule, frames,
                          json.loads(drawing["page_roles"]) if drawing.get("page_roles") else None)
    elevations = {f["id"]: float(f["elevation"]) for f in data["floors"]}
    names = {f["id"]: f["name"] for f in data["floors"]}
    levels = sorted(set(elevations.values()))
    members = member_rows(data["members"])
    raw_of = {m["id"]: m for m in data["members"]}
    shifts = column_shifts(reason_rows(data["column_reasons"]))

    drafts = json.loads(Path(args.drafts).read_text(encoding="utf-8"))
    keys = {r["key"]: r["code"].split(":", 1)[1] for r in drafts["rows"]
            if r.get("result") == "ask" and str(r.get("code", "")).startswith("no_faces:")}

    # 製品の段取りで同じ聞く理由になるか（写し・図面・コードが drafts の時と同じかの確かめ）
    frame_only = [m for m in members if m["type"] != "WAL"]
    plan = plan_answered_walls(answers={k: dict(zip(("floor_id", "line", "start", "end"), k.split("|")), kind="full")
                                        for k in keys},
                               elevations=elevations, members=frame_only, shifts=shifts,
                               records={drawing["id"]: record}, frames={drawing["id"]: frames})
    now_code = {a["key"]: a["code"] for a in plan["asks"]}
    now_code.update({k: "unmatched" for k in plan["unmatched"]})
    now_code.update({i["key"]: "made" for i in plan["create"]})

    # 部材ごとの箱（絶対座標）と、箱 → 部材
    typed_of: dict[str, tuple] = {}
    for m in frame_only:
        got, _ = member_boxes([m], elevations, shifts)
        if got:
            typed_of[m["id"]] = got[0]
    box_owner: dict[int, str] = {}
    all_boxes = []
    for mid, (t, b) in typed_of.items():
        all_boxes.append((t, b))
        box_owner[id(b)] = mid
    index, _pages = section_index({drawing["id"]: record}, {drawing["id"]: frames}, elevations)

    page_of_floor = {}
    for page, frame in sorted(frames.items()):
        if frame.get("source") == "import_grid":
            page_of_floor.setdefault(str(frame["floor_id"]), page)
    words_cache: dict[int, list] = {}

    def words(page):
        if page not in words_cache:
            words_cache[page] = page_words(str(pdf_path), page)
        return words_cache[page]

    def near_words(page, line, start, end):
        """頁の区間の周り（壁の向きは両端の通りの間・厚さの向きは隣の平行な通りまで）の語"""
        frame = frames.get(page) or {}
        lx, ly = frame.get("x") or {}, frame.get("y") or {}
        if line in lx:
            across, along = lx, ly
        elif line in ly:
            across, along = ly, lx
        else:
            return None
        if start not in along or end not in along:
            return None
        a0, a1 = sorted((float(along[start]), float(along[end])))
        c = float(across[line])
        others = sorted(float(v) for k, v in across.items() if k != line)
        lower = max([v for v in others if v < c - 1e-4], default=c - 0.03)
        upper = min([v for v in others if v > c + 1e-4], default=c + 0.03)
        hits = []
        for w in words(page):
            x0, y0, x1, y1 = w["bbox_2d"]
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            pa, pc = (my, mx) if line in lx else (mx, my)
            if a0 - 0.005 <= pa <= a1 + 0.005 and lower <= pc <= upper:
                hits.append({"text": w["text"], "off": round((pc - c) / max(upper - lower, 1e-6), 2),
                             "at": round((pa - a0) / max(a1 - a0, 1e-6), 2)})
        return hits

    def pick(hits):
        if hits is None:
            return None
        return {"height": [h for h in hits if HEIGHT_RE.search(h["text"])],
                "symbols": [h for h in hits if SYMBOL_RE.match(h["text"])],
                "void": [h for h in hits if VOID_RE.search(h["text"])],
                "count": len(hits)}

    def touching(section, t0, t1, upper_side, elevation):
        """壁の平面の矩形（柱の面の間でなく通りの間）と重なる横の部材と柱（高さは問わない）"""
        axis, lo, hi = section.axis, *sorted((section.start, section.end))
        w0, w1 = section.line - section.thickness / 2, section.line + section.thickness / 2
        out = []
        for mid, (t, b) in typed_of.items():
            a0, a1, c0, c1 = (b.x0, b.x1, b.y0, b.y1) if axis == "x" else (b.y0, b.y1, b.x0, b.x1)
            gap = max(c0 - w1, w0 - c1, 0.0)
            if _overlap(a0, a1, lo, hi) <= 0.001 or gap > REACH_M:
                continue
            raw = raw_of[mid]
            out.append({"id": mid, "type": t, "name": raw.get("name"), "page": raw.get("source_page"),
                        "floor": names.get(raw.get("floor_id")),
                        "top_mm": round((b.z1 - elevation) * 1000, 1), "bottom_mm": round((b.z0 - elevation) * 1000, 1),
                        "along": round(min(_overlap(a0, a1, lo, hi) / (hi - lo), 1.0), 3), "gap_mm": round(gap * 1000, 1),
                        "across_mm": round(((c0 + c1) / 2 - section.line) * 1000, 1), "width_mm": round((c1 - c0) * 1000, 1),
                        "used_below": id(b) in t0, "used_above": id(b) in t1, "level": _member_level(raw)})
        return sorted(out, key=lambda m: (m["type"] not in LEVEL_TYPES, m["bottom_mm"]))

    rows = []
    for key in sorted(keys):
        floor_id, line, start, end = key.split("|")
        elevation = elevations[floor_id]
        later = [e for e in levels if e > elevation + 0.001]
        story_m = (later[0] - elevation) if later else None
        upper_floor = next((f for f, e in elevations.items() if later and abs(e - later[0]) < 1e-6), None)
        row = {"key": key, "floor": names[floor_id], "line": line, "bay": f"{start}-{end}", "code": keys[key],
               "code_now": now_code.get(key), "story_m": round(story_m, 3) if story_m else None}
        found = index.get(key) or []
        page_here = found[0]["page"] if found else page_of_floor.get(floor_id)
        page_up = page_of_floor.get(upper_floor) if upper_floor else None
        row["pages"] = {"here": page_here, "up": page_up}
        row["text_here"] = pick(near_words(page_here, line, start, end)) if page_here else None
        row["text_up"] = pick(near_words(page_up, line, start, end)) if page_up else None
        if found:
            hit = found[0]
            made = wall_section(hit["band"], hit["frame"], line_name=line, start_name=start, end_name=end,
                                extent=hit.get("extent"), gap=hit.get("gap"))
            section = made["section"]
        else:
            frame = frames.get(page_here) or {}
            la, lm = grid_position(frame, line)
            ends = [grid_position(frame, n) for n in (start, end)]
            section = None
            if la and all(a and a != la for a, _ in ends):
                from src.services.wall_answer_build import WallSection
                section = WallSection("y" if la == "x" else "x", lm, ends[0][1], ends[1][1], 0.2)
            # 同じ階・同じ通りの帯の鍵（区間の名前がずれていないか）
            row["same_line_keys"] = sorted(k.split("|", 2)[2] for k in index if k.startswith(f"{floor_id}|{line}|"))
            row["wall_symbols_here"] = [h for h in (near_words(page_here, line, start, end) or [])
                                        if WALL_SYMBOL_RE.match(h["text"])] if page_here else None
        if section is None:
            row["section"] = None
            rows.append(row)
            continue
        grid_frame = frames.get(page_here) or {}
        g_axis, g_m = grid_position(grid_frame, line)
        row["grid_from_wall_mm"] = round((g_m - section.line) * 1000, 1) if g_m is not None else None
        row["section"] = {"axis": section.axis, "line": round(section.line, 4), "start": round(section.start, 4),
                          "end": round(section.end, 4), "thickness": round(section.thickness, 4),
                          "length_m": round(abs(section.end - section.start), 3)}
        sb = story_boxes(all_boxes, levels, elevation)
        t0 = {id(b) for _, b in sb.below}
        t1 = {id(b) for _, b in sb.above}
        if found:
            got = build_section(sb, section, WallAnswer("full"), place=hit["band"].get("place"),
                                grid_line=made["grid_line"], face_mm=hit["face_mm"])
            used = got.pop("used")
            t0 = {id(b) for _, b in used["below"]}
            t1 = {id(b) for _, b in used["above"]}
            row["build"] = {k: got.get(k) for k in ("status", "code", "levels", "gaps", "short", "missing")
                            if got.get(k) is not None}
            # 物差しの段取りが使った箱（腰壁面の増打ちで延ばした箱は元の部材が無い＝derived）
            row["used"] = {side: [{"type": t, "owner": box_owner.get(id(b)), "top_mm": round((b.z1 - elevation) * 1000, 1),
                                   "bottom_mm": round((b.z0 - elevation) * 1000, 1)} for t, b in used[side]]
                           for side in ("below", "above")}
        row["members"] = touching(section, t0, t1, None, elevation)
        rows.append(row)

    out = {"inputs": {"dump": dump_path.name, "dump_sha256": hashlib.sha256(dump_path.read_bytes()).hexdigest(),
                      "pdf_sha256": pdf_sha, "drafts": Path(args.drafts).name, "keys": len(keys)},
           "code_same": sum(1 for r in rows if r["code"] == r["code_now"]),
           "page_notes": {p: [w["text"] for w in words(p) if re.search(r"天端|下端|[FSG]L|特記", w["text"])][:80]
                          for p in sorted({r["pages"]["here"] for r in rows if r["pages"]["here"]}
                                          | {r["pages"]["up"] for r in rows if r["pages"]["up"]})},
           "rows": rows}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"keys": len(keys), "code_same": out["code_same"],
                      "codes": collections.Counter(r["code"] for r in rows)}, ensure_ascii=False))


def _line_map(frame, axis):
    """頁の通りの位置（頁に対する割合）と図の座標（m）の当てはめ（m → 割合）。通りが 2 本無ければ None"""
    key = lambda k: re.sub(r"\s", "", str(k)).upper()
    norm = {key(k): float(v) for k, v in (frame.get(axis) or {}).items()}
    pairs = [(float(m), norm[key(k)]) for k, m in (frame.get(f"model_{axis}") or {}).items()
             if key(k) in norm and m is not None]
    if len({m for m, _ in pairs}) < 2:
        return None
    n = len(pairs)
    mx, my = sum(m for m, _ in pairs) / n, sum(v for _, v in pairs) / n
    slope = sum((m - mx) * (v - my) for m, v in pairs) / sum((m - mx) ** 2 for m, _ in pairs)
    return lambda m: my + slope * (m - mx)


def crop(args):
    """collect の結果の区間ごとに、壁の階と上の階の伏図の区間の周りを切り出し、通り（赤）・壁の帯（青）・
    区間の周りの梁と基礎梁（緑・collect の across_mm と width_mm）を描き込む（絵の確かめ用・製品のコードは frames だけ使う）"""
    sys.path.insert(0, "/app")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import hashlib
    import subprocess
    import tempfile
    from PIL import Image, ImageDraw
    from wall_build_check import frame_rows, read_dump
    from src.services.page_frames import page_frames

    data = read_dump(Path(args.dump), args.project)
    pdf_sha = hashlib.sha256(Path(args.pdf).read_bytes()).hexdigest()
    drawing = next(d for d in data["drawings"] if d.get("content_sha256") == pdf_sha)
    frames = page_frames(frame_rows(data["members"])).get(drawing["id"]) or {}
    result = json.loads(Path(args.result).read_text(encoding="utf-8"))
    wanted = set(args.select or [])
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    pages: dict[int, object] = {}
    made = []
    for row in result["rows"]:
        name = f"{row['floor']}|{row['line']}|{row['bay']}"
        if wanted and name not in wanted:
            continue
        sec = row.get("section")
        for side in ("here", "up"):
            page = row["pages"].get(side)
            frame = frames.get(page) or {}
            lx, ly = frame.get("x") or {}, frame.get("y") or {}
            line = row["line"]
            start, end = row["bay"].split("-")
            if line in lx:
                across, along, c_axis = lx, ly, "x"
            elif line in ly:
                across, along, c_axis = ly, lx, "y"
            else:
                continue
            if start not in along or end not in along:
                continue
            a0, a1 = sorted((float(along[start]), float(along[end])))
            c = float(across[line])
            pad_a = (a1 - a0) * 0.15
            pad_c = max((a1 - a0) * args.pad, 0.03)
            if page not in pages:
                with tempfile.TemporaryDirectory() as folder:
                    base = Path(folder) / "p"
                    subprocess.run(["pdftoppm", "-r", str(args.dpi), "-f", str(page), "-l", str(page), "-png",
                                    "-singlefile", args.pdf, str(base)], check=True, timeout=600)
                    pages[page] = Image.open(f"{base}.png").convert("RGB")
            img = pages[page].copy()
            W, H = img.size

            def pt(a, cc):
                return (cc * W, a * H) if c_axis == "x" else (a * W, cc * H)

            draw = ImageDraw.Draw(img, "RGBA")
            draw.line([pt(a0 - pad_a, c), pt(a1 + pad_a, c)], fill=(255, 0, 0, 200), width=2)   # 通り
            to_c = _line_map(frame, c_axis)

            def band(m0, m1, color):
                if to_c is None:
                    return
                v0, v1 = sorted((to_c(m0), to_c(m1)))
                p0, p1 = pt(a0, v0), pt(a1, v1)
                draw.rectangle([min(p0[0], p1[0]), min(p0[1], p1[1]), max(p0[0], p1[0]), max(p0[1], p1[1])],
                               outline=color, width=3)

            if sec and sec.get("line") is not None:
                band(sec["line"] - sec["thickness"] / 2, sec["line"] + sec["thickness"] / 2, (0, 90, 255, 230))
                for m in row.get("members") or []:
                    if m["type"] in ("GIR", "BEM", "FGB") and m["along"] >= 0.5 and m["gap_mm"] <= 2000:
                        mid = sec["line"] + m["across_mm"] / 1000
                        band(mid - m["width_mm"] / 2000, mid + m["width_mm"] / 2000, (0, 170, 0, 200))
            q0, q1 = pt(a0 - pad_a, c - pad_c), pt(a1 + pad_a, c + pad_c)
            x0, y0 = max(0, int(min(q0[0], q1[0]))), max(0, int(min(q0[1], q1[1])))
            x1, y1 = min(W, int(max(q0[0], q1[0]))), min(H, int(max(q0[1], q1[1])))
            target = out_dir / f"{row['floor']}_{row['line']}_{row['bay']}_{side}_p{page}.png"
            img.crop((x0, y0, x1, y1)).save(target)
            made.append(target.name)
    print(json.dumps({"made": len(made), "files": made}, ensure_ascii=False))


# 符号の後ろに括弧の数が付いて 1 語になった文字（B1(-100)・b70(-100)・G2(-50)・sb20(-750)）
SUFFIXED_RE = re.compile(r"^([A-Za-z]{1,4}\d{1,3}[A-Za-z]{0,2})[（(]([+\-−－]?\d{1,4})[)）]$")


def labels(args):
    """伏図の頁の文字を製品の符号の候補の取り出しに通し、括弧の数付きの符号が落ちる所を数える（AI を使わない）"""
    sys.path.insert(0, "/app")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import hashlib
    import types
    import unicodedata
    from wall_build_check import read_dump
    from src.services.import_pipeline_service import ImportPipelineService
    from src.services.label_anchored_extraction_service import LabelAnchoredExtractionService, schedule_types_by_symbol
    from src.services.member_schedule_service import normalize_symbol
    from src.services.drawing_text_reading import plan_notes

    data = read_dump(Path(args.dump), args.project)
    content = Path(args.pdf).read_bytes()
    pdf_sha = hashlib.sha256(content).hexdigest()
    drawing = next(d for d in data["drawings"] if d.get("content_sha256") == pdf_sha)
    roles = {int(r["page"]): r for r in (json.loads(drawing["page_roles"]) if drawing.get("page_roles") else [])
             if isinstance(r, dict) and r.get("page") is not None}
    schedule = schedule_types_by_symbol([types.SimpleNamespace(symbol=r["symbol"], member_type=r["member_type"])
                                         for r in data["schedules"]])
    out = {"pages": {}, "totals": collections.Counter()}
    for page in args.pages:
        words = ImportPipelineService._extract_pdf_text_evidence(content, page, True)
        found, stats = LabelAnchoredExtractionService.candidate_labels(words, schedule)
        taken = collections.Counter(label.text for label in found)
        rows = []
        for word in words:
            text = unicodedata.normalize("NFKC", str(word.get("text") or "")).strip()
            m = SUFFIXED_RE.match(text)
            if not m:
                continue
            head = normalize_symbol(m.group(1))
            kinds = sorted(schedule.get(head) or [])
            rows.append({"text": text, "symbol": head, "value": m.group(2), "schedule_types": kinds,
                         "candidate": taken[text] > 0,
                         "x": round(sum(word["bbox_2d"][0::2]) / 2, 4), "y": round(sum(word["bbox_2d"][1::2]) / 2, 4),
                         "bbox_w": round(abs(word["bbox_2d"][2] - word["bbox_2d"][0]), 5),
                         "bbox_h": round(abs(word["bbox_2d"][3] - word["bbox_2d"][1]), 5)})
        dropped = [r for r in rows if not r["candidate"]]
        by_kind = collections.Counter(",".join(r["schedule_types"]) or "符号表に無い" for r in dropped)
        role = roles.get(page) or {}
        out["pages"][str(page)] = {"role": role.get("role"), "floor_label": role.get("floor_label"),
                                   "words": len(words), "candidates": stats["labels"],
                                   # 2026-11-20 第 38 回: 直し（描き方の知識 39）の後は、数つきの候補の数と数の基準の注記も出す
                                   "top_values": stats.get("top_values", 0), "steel_skipped": stats.get("steel_skipped", 0),
                                   "by_value": plan_notes(words)["beam_top"].get("by_value"),
                                   # 2026-11-20 第 39 回: 符号の表の符号を含むのに形に合わず候補にしなかった語（C0 (1)）
                                   "odd_symbols": stats.get("odd_symbols"),
                                   "suffixed": len(rows), "dropped": len(dropped), "dropped_by_type": dict(by_kind),
                                   "dropped_symbols": dict(collections.Counter(r["symbol"] for r in dropped)), "rows": rows}
        out["totals"].update({"suffixed": len(rows), "dropped": len(dropped),
                              "odd_symbols": (stats.get("odd_symbols") or {}).get("count", 0)})
        out["totals"].update({f"dropped:{k}": v for k, v in by_kind.items()})
    out["totals"] = dict(out["totals"])
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({p: {k: v for k, v in d.items() if k != "rows"} for p, d in out["pages"].items()} | {"totals": out["totals"]},
                     ensure_ascii=False))


BEAM_TYPES = {"GIR", "BEM"}
NEAR_M = 1.5          # 符号の文字から梁の芯までの離れの上限（文字は梁の脇に置く。反省 27 の芯のずれ 0.5〜1.1m も拾う・棚だけの決め）
END_M = 0.5           # 文字の位置が梁の長さの外にこれ以内なら、その梁の符号とみなす


def _inverse_map(frame, axis):
    """頁の割合 → 図の座標（m）。_line_map の逆（通りが 2 本無ければ None）"""
    fwd = _line_map(frame, axis)
    if fwd is None:
        return None
    a, b = fwd(0.0), fwd(1.0)
    slope = b - a
    return None if abs(slope) < 1e-12 else (lambda v: (v - a) / slope)


def _beam_hits(point, horizontal, beams):
    """文字の位置 point (X, Y) と向きに合う梁（同じ向き・芯までの離れ NEAR_M 以内・長さの中に文字がある）を、離れの近い順に"""
    X, Y = point
    hits = []
    for m in beams:
        x0, x1, y0, y1 = m["box"]
        along_x = (x1 - x0) >= (y1 - y0)
        if along_x != horizontal:
            continue
        if horizontal:
            gap, a, lo, hi = abs(Y - (y0 + y1) / 2), X, x0, x1
        else:
            gap, a, lo, hi = abs(X - (x0 + x1) / 2), Y, y0, y1
        if gap <= NEAR_M and lo - END_M <= a <= hi + END_M:
            hits.append((round(gap, 3), m))
    return sorted(hits, key=lambda h: h[0])


def match(args):
    """labels の結果の落ちた梁の符号を、頁の通りの位置から図の座標に直し、その階の同じ向きの梁と照らす。
    梁が無い所は、同じ位置のほかの階の梁（符号・長さ・計算済みの型枠の㎡）を見込みとして出す（AI は使わない・製品のコードは frames だけ）"""
    sys.path.insert(0, "/app")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import hashlib
    from wall_build_check import frame_rows, read_dump, _num
    from src.services.member_schedule_service import normalize_symbol
    from src.services.page_frames import page_frames

    data = read_dump(Path(args.dump), args.project)
    pdf_sha = hashlib.sha256(Path(args.pdf).read_bytes()).hexdigest()
    drawing = next(d for d in data["drawings"] if d.get("content_sha256") == pdf_sha)
    frames = page_frames(frame_rows(data["members"])).get(drawing["id"]) or {}
    names = {f["id"]: f["name"] for f in data["floors"]}
    beams_of: dict[str, list] = collections.defaultdict(list)
    for m in data["members"]:
        if m.get("is_deleted") == "t" or m["type"] not in BEAM_TYPES:
            continue
        v = [_num(m.get(k)) for k in ("pos_x", "pos_y", "width", "depth")]
        if any(x is None for x in v):
            continue
        x, y, w, d = v
        beams_of[m["floor_id"]].append({"id": m["id"], "floor": names.get(m["floor_id"]), "symbol": normalize_symbol(m.get("name") or ""),
                                        "type": m["type"], "box": (x - w / 2, x + w / 2, y - d / 2, y + d / 2),
                                        "length_m": round(max(w, d), 3), "area_m2": _num(m.get("formwork_area"))})
    labels_in = json.loads(Path(args.labels).read_text(encoding="utf-8"))
    rows, totals = [], collections.Counter()
    for page, block in sorted(labels_in["pages"].items(), key=lambda kv: int(kv[0])):
        frame = frames.get(int(page)) or {}
        to_x, to_y = _inverse_map(frame, "x"), _inverse_map(frame, "y")
        floor_id = str(frame.get("floor_id") or "")
        for r in block["rows"]:
            if r["candidate"] or not (set(r["schedule_types"]) & BEAM_TYPES):
                continue
            row = {"page": int(page), "floor": names.get(floor_id), "text": r["text"], "symbol": r["symbol"],
                   "types": r["schedule_types"], "value": r["value"], "x": r["x"], "y": r["y"]}
            if to_x is None or to_y is None or not floor_id:
                row["result"] = "no_frame"
                rows.append(row)
                totals[row["result"]] += 1
                continue
            point = (to_x(r["x"]), to_y(r["y"]))
            bw, bh = r.get("bbox_w"), r.get("bbox_h")
            horizontal = True if bw is None else bw >= bh
            row.update({"model_x": round(point[0], 3), "model_y": round(point[1], 3), "horizontal": horizontal})
            here = _beam_hits(point, horizontal, beams_of.get(floor_id, []))
            same = [h for h in here if h[1]["symbol"] == r["symbol"]]
            if same:
                row["result"] = "present_same"
                row["beam"] = {k: same[0][1][k] for k in ("symbol", "length_m", "area_m2")} | {"gap_m": same[0][0]}
            elif here:
                row["result"] = "present_other"
                row["beam"] = {k: here[0][1][k] for k in ("symbol", "length_m", "area_m2")} | {"gap_m": here[0][0]}
            else:
                row["result"] = "missing"
                others = []
                for fid, beams in beams_of.items():
                    if fid == floor_id:
                        continue
                    for gap, m in _beam_hits(point, horizontal, beams)[:1]:
                        others.append({"floor": m["floor"], "symbol": m["symbol"], "gap_m": gap,
                                       "length_m": m["length_m"], "area_m2": m["area_m2"]})
                row["other_floors"] = sorted(others, key=lambda o: (o["symbol"] != r["symbol"], o["gap_m"]))
                pick = row["other_floors"][0] if row["other_floors"] else None
                row["estimate_m2"] = pick["area_m2"] if pick else None
                row["estimate_from"] = f'{pick["floor"]} {pick["symbol"]}' if pick else None
                if row["estimate_m2"] is not None:
                    totals["missing_m2"] += row["estimate_m2"]
            totals[row["result"]] += 1
            rows.append(row)
    totals["missing_m2"] = round(totals.get("missing_m2", 0.0), 2)
    out = {"inputs": {"dump": Path(args.dump).name, "labels": Path(args.labels).name, "pdf_sha256": pdf_sha,
                      "near_m": NEAR_M, "end_m": END_M}, "totals": dict(totals), "rows": rows}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out["totals"], ensure_ascii=False))


CROSS_M = 2.0         # crossref: 落ちた梁の語から壁の線までの離れの上限（NEAR_M に壁の帯と梁の芯の寄り 0.5m を足す・棚だけの決め）


def crossref(args):
    """物差しが無い区間（classify の行）ごとに、match で「その階に梁が無い」と分かった括弧付きの梁の語が、
    区間の壁の階の伏図（下＝床の梁）か上の階の伏図（上＝天井の梁）で、区間に沿って載っているかを数える
    （JSON だけ・製品のコードも図面も使わない。2026-11-20 第 37 回。絵で 1 件ずつ見る前のふるい）"""
    rows = {f"{r['floor']}|{r['line']}|{r['bay']}": r for r in json.loads(Path(args.collect).read_text(encoding="utf-8"))["rows"]}
    kinds = json.loads(Path(args.classify).read_text(encoding="utf-8"))["rows"]
    missing = [m for m in json.loads(Path(args.match).read_text(encoding="utf-8"))["rows"] if m.get("result") == "missing"]
    out, used = [], set()
    summary = collections.defaultdict(lambda: {"bays": 0, "m2": 0.0, "hit_bays": 0, "hit_m2": 0.0})
    for k in kinds:
        name = f"{k['floor']}|{k['line']}|{k['bay']}"
        sec = (rows.get(name) or {}).get("section") or {}
        hits = []
        if sec.get("line") is not None:
            lo, hi = sorted((float(sec["start"]), float(sec["end"])))
            along_x = sec["axis"] == "x"     # 壁が x の向きに延びる（線は y の値）
            for i, m in enumerate(missing):
                side = "below" if m["page"] == k["pages"].get("here") else "above" if m["page"] == k["pages"].get("up") else None
                if side is None or m["horizontal"] != along_x:
                    continue
                across, along = (m["model_y"], m["model_x"]) if along_x else (m["model_x"], m["model_y"])
                gap = abs(across - float(sec["line"]))
                if gap <= CROSS_M and lo - END_M <= along <= hi + END_M:
                    hits.append({"side": side, "text": m["text"], "floor": m["floor"], "gap_m": round(gap, 3),
                                 "estimate_m2": m.get("estimate_m2"), "estimate_from": m.get("estimate_from")})
                    used.add(i)
        s = summary[k["group"]]
        s["bays"] += 1
        s["m2"] += k["m2_max"] or 0.0
        if hits:
            s["hit_bays"] += 1
            s["hit_m2"] += k["m2_max"] or 0.0
        out.append({"bay": name, "group": k["group"], "code": k["code"], "m2_max": k["m2_max"], "hits": hits})
    result = {"inputs": {"collect": Path(args.collect).name, "classify": Path(args.classify).name,
                         "match": Path(args.match).name, "cross_m": CROSS_M, "end_m": END_M},
              "summary": {g: {kk: round(v, 1) if isinstance(v, float) else v for kk, v in s.items()} for g, s in sorted(summary.items())},
              "missing_words": len(missing), "missing_words_on_bays": len(used), "rows": out}
    text = json.dumps(result, ensure_ascii=False, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(json.dumps({"summary": result["summary"], "missing_words": len(missing), "on_bays": len(used)}, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("crop")
    s.add_argument("--dump", required=True)
    s.add_argument("--project", required=True)
    s.add_argument("--pdf", required=True)
    s.add_argument("--result", required=True, help="collect の結果")
    s.add_argument("--select", nargs="*", help="階|通り|区間（例 1F|YA5|XA11-XA12）。無ければ全部")
    s.add_argument("--dpi", type=int, default=100)
    s.add_argument("--pad", type=float, default=0.45, help="厚さの向きに切り出す幅（区間の長さに対する割合）")
    s.add_argument("--out", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--dump", required=True)
    c.add_argument("--project", required=True)
    c.add_argument("--pdf", required=True)
    c.add_argument("--drafts", required=True)
    c.add_argument("--out", required=True)
    lb = sub.add_parser("labels")
    lb.add_argument("--dump", required=True)
    lb.add_argument("--project", required=True)
    lb.add_argument("--pdf", required=True)
    lb.add_argument("--pages", type=int, nargs="+", required=True)
    lb.add_argument("--out", required=True)
    mt = sub.add_parser("match")
    mt.add_argument("--dump", required=True)
    mt.add_argument("--project", required=True)
    mt.add_argument("--pdf", required=True)
    mt.add_argument("--labels", required=True, help="labels の結果")
    mt.add_argument("--out", required=True)
    k = sub.add_parser("classify")
    k.add_argument("result")
    k.add_argument("--out")
    x = sub.add_parser("crossref")
    x.add_argument("--collect", required=True, help="collect の結果（区間の位置）")
    x.add_argument("--classify", required=True, help="classify の結果（① ② ③ ④ の分け）")
    x.add_argument("--match", required=True, help="match の結果（落ちた括弧付きの梁の語の位置）")
    x.add_argument("--out")
    args = p.parse_args()
    if args.cmd == "crossref":
        crossref(args)
        return
    if args.cmd == "collect":
        collect(args)
    elif args.cmd == "crop":
        crop(args)
    elif args.cmd == "labels":
        labels(args)
    elif args.cmd == "match":
        match(args)
    else:
        classify(args)


THIN_M = 0.02         # すき間がこれ未満＝読んだ位置の誤差の継ぎ目（接する幅 2.25mm を少し超える物。意図したすき間は 20mm 以上）
END_GAP_M = 0.5       # 区間の端にこれ未満の切れ端＝部材の端が柱の面まで届かない
STEP_M = 0.005        # 面の高さの違いがこれ以上＝段差
FACE_TYPES = {"SLB", "GIR", "BEM", "FGB", "FND", "UPS"}


def _face_members(row, z, upper, elevation):
    """面の高さ z（絶対）を作る部材（区間の周りの部材のうち、上は下端・下は天端が z の物）"""
    out = []
    for m in row.get("members") or []:
        if m["type"] not in FACE_TYPES or m["gap_mm"] > 0.0:
            continue
        face = elevation + (m["bottom_mm"] if upper else m["top_mm"]) / 1000.0
        if abs(face - z) <= 0.001:
            out.append(m)
    return out


def _parallel(row, upper, story_m):
    """壁に沿う横の部材（区間の 9 割以上に並ぶ）で、面の高さが物差しに使える範囲の物（離れの近い順）"""
    got = []
    for m in row.get("members") or []:
        if m["type"] not in FACE_TYPES or m["along"] < 0.9:
            continue
        if upper and story_m and (story_m * 1000 - 2500) <= m["bottom_mm"] <= story_m * 1000 + 500:
            got.append(m)
        if not upper and -3000 <= m["top_mm"] <= 1500:
            got.append(m)
    return sorted(got, key=lambda m: m["gap_mm"])


def judge(row, elevation):
    """1 行の結論 (分け, 細目, 根拠)。分け: ①記号はあるのにソフトが読んでいない ②部材自体が読めていない
    ③図面にも本当に無い ④その他"""
    code = row["code"]
    here, up = row.get("text_here") or {}, row.get("text_up") or {}
    if code == "unmatched":
        if row.get("section") is None:
            return "④", "通りが取込の対応に無い", {"same_line_keys": row.get("same_line_keys")}
        walls = row.get("wall_symbols_here") or []
        if walls:
            return "②", "伏図に壁の符号があるが帯が読めていない", {"wall_symbols": sorted({w["text"] for w in walls})}
        return "③", "伏図の区間の周りに壁の符号が無く帯も無い（伏図に壁が描かれず軸組図にだけある見込み・絵で 2 区間を確かめた）", {
            "same_line_keys": row.get("same_line_keys"), "symbols": sorted({h["text"] for h in here.get("symbols", [])})}
    if code in ("no_bottom", "no_top"):
        upper = code == "no_top"
        near = _parallel(row, upper, row.get("story_m"))
        if near:
            m = near[0]
            return "④", "部材は記号どおりの高さで区間に沿ってあるが、壁の線から厚さの向きに離れる（寄りの食い違い）", {
                "member": f'{m["type"]} {m["name"]} {m["floor"]}', "gap_mm": m["gap_mm"], "across_mm": m["across_mm"],
                "grid_from_wall_mm": row.get("grid_from_wall_mm"), "level_assumed": m["level"]["assumed"]}
        syms = (up if upper else here).get("symbols") or []
        if syms:
            return "②", "区間に沿う部材が 3m 以内に無い（周りの伏図に符号はある。直交の梁の符号の恐れ・絵の確かめが要る）", {
                "symbols": sorted({h["text"] for h in syms})}
        if (up if upper else here).get("void"):
            return "③", "伏図に吹抜け・階段などの文字がある", {"void": [h["text"] for h in (up if upper else here)["void"]]}
        return "④", "区間に沿う部材も符号も無い", {}
    if code == "short_column":
        short = (row.get("build") or {}).get("short") or []
        return "①", "柱の下端の既定（階の床）と、梁の天端の記号（FL-10）の差だけ柱が短い", {"short": short}
    # 高さが変わる
    upper = code == "uneven_top"
    build = row.get("build") or {}
    levels = [l for l in build.get("levels") or [] if l["z"] is not None]
    none_share = sum(l["share"] for l in build.get("levels") or [] if l["z"] is None)
    gaps = [g for g in build.get("gaps") or [] if not g["thin"]]
    length = (row.get("section") or {}).get("length_m") or 0.0
    big = [l for l in levels if l["share"] >= 0.05]
    zs = sorted({round(l["z"], 3) for l in big})
    if len(zs) >= 2 and zs[-1] - zs[0] >= STEP_M:
        parts = {z: _face_members(row, z, upper, elevation) for z in zs}
        assumed = sorted({f'{m["type"]} {m["name"]}' for ms in parts.values() for m in ms if m["level"]["assumed"]})
        detail = {"levels_mm": [round((z - elevation) * 1000, 1) for z in zs],
                  "parts": {round((z - elevation) * 1000, 1): sorted({f'{m["type"]} {m["name"]}' + ("（既定）" if m["level"]["assumed"] else "")
                                                                     for m in ms}) for z, ms in parts.items()}}
        low_types = {m["type"] for m in parts[zs[0]]}
        high_types = {m["type"] for m in parts[zs[-1]]}
        if upper and low_types and low_types <= {"GIR", "BEM"} and high_types == {"SLB"}:
            # 上の面が梁の下端と床板の下端に分かれる＝壁の厚さの一部だけが梁の下（高さの記号の問題でない）
            return "④", "壁の厚さの一部だけが梁の下（残りは床板の下）＝壁と梁の寄りの食い違い", detail
        if assumed:
            return "①", "面の高さが変わり、その一方が既定の高さの部材（記号を読んでいない疑い）", {**detail, "assumed": assumed}
        return "③", "記号どおりの高さの部材どうしの段差", detail
    if none_share > 0.5:
        near = _parallel(row, upper, row.get("story_m"))
        if near:
            m = near[0]
            return "④", "区間の大半で部材が壁の線から離れる（寄りの食い違い）", {
                "member": f'{m["type"]} {m["name"]} {m["floor"]}', "gap_mm": m["gap_mm"], "none_share": round(none_share, 3)}
        return "②", "区間の大半に部材が無い", {"none_share": round(none_share, 3)}
    if gaps and max(g["length"] for g in gaps) < THIN_M:
        return "④", "継ぎ目のすき間（2.25mm〜20mm・読んだ位置の誤差）", {"gaps_mm": [round(g["length"] * 1000, 1) for g in gaps]}
    if gaps and all(g["length"] < END_GAP_M and (g["from"] < 0.01 or g["from"] + g["length"] > length - 0.01 or True)
                    for g in gaps):
        return "④", "部材の端が柱の面まで届かない（区間の端の 20〜500mm の切れ端）", {
            "gaps_mm": [[round(g["from"] * 1000), round(g["length"] * 1000, 1)] for g in gaps]}
    return "④", "そのほかの高さの変わり", {"levels": build.get("levels"), "gaps": gaps}


ELEVATION_OF = {"基礎": -0.4, "1F": 0.0, "2F": 5.0, "3F": 9.5, "4F": 14.0, "RF": 18.5}


def classify(args):
    data = json.loads(Path(args.result).read_text(encoding="utf-8"))
    elevations = data.get("elevations") or ELEVATION_OF
    out_rows, table = [], collections.defaultdict(lambda: {"count": 0, "m2": 0.0})
    for row in data["rows"]:
        group, why, detail = judge(row, elevations[row["floor"]])
        length = (row.get("section") or {}).get("length_m")
        m2 = round(length * row["story_m"], 1) if length and row.get("story_m") else None
        here, up = row.get("text_here") or {}, row.get("text_up") or {}
        out_rows.append({"floor": row["floor"], "line": row["line"], "bay": row["bay"], "code": row["code"],
                         "group": group, "why": why, "m2_max": m2, "detail": detail,
                         "pages": row["pages"],
                         "height_text_here": [h["text"] for h in here.get("height", [])],
                         "height_text_up": [h["text"] for h in up.get("height", [])]})
        for k in (group, f"{group} {why}", f"{row['code']} → {group}"):
            table[k]["count"] += 1
            table[k]["m2"] = round(table[k]["m2"] + (m2 or 0.0), 1)
    summary = dict(sorted(table.items()))
    report = {"inputs": data["inputs"], "summary": summary, "rows": out_rows}
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
