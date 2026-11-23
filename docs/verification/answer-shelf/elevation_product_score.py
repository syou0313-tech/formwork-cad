"""製品の軸組図の読み（backend/src/services/elevation_walls.py）を、人が軸組図を読んだ答えと突き合わせる（答えの棚の道具・2026-11-20）。

2 つの段:
- read: 製品の読みを図面の頁に当て、結果の JSON を書く（製品のコードを呼ぶので、backend のイメージの使い捨てのコンテナで流す。
  語は製品の取込と同じ形〈頁に対する割合・頁の回転を入れ替える〉に pdftotext から作る）
- score: 結果の JSON と答え（walls-*-elevations.json）を突き合わせる（製品のコードを使わない）

数え方（score）:
- 答えの壁（通り・区間・種類。「要確認」は分母から外して別に数える）を、製品がその通りの軸組図・その階・その区間に網掛けの組を
  1 つ以上出していれば「見つけた」。区間の向き（XA13-XA12 と XA12-XA13）は問わない
- 種類の照合は棚だけの決め（製品はまだ種類を決めない・描き方の知識 37）: 組の下端が階の線から 300mm 以内＝下に付く、
  上端が階の高さ −1,500mm 以上＝上に付く。両方＝全高・下だけ＝腰壁・上だけ＝垂壁・どちらでもない＝中ほど。
  区間の組の種類のどれかが答えの種類と同じなら「種類も合う」
- 答えの無い区間に製品が出した組は「答えの外」（人が答えの not_walls と絵で分ける材料。数と一覧）
- 製品が読めなかった通り（軸組図が見つからない・階の線が無い）は「通りを読めない」
- 寸法の照合（2026-11-20 第 27 回・種類も合う区間だけ）: 腰壁・垂壁の高さ＝種類の合う組の上端 − 下端の一番大きな物を、
  答えの height_mm（腰壁で無い時は答えの kinds の既定 650）と比べる。一部だけの壁（答えの partial_mm）は、種類の合う組の
  通りに沿った幅（最も右の to_mm − 最も左の from_mm）と比べる。差の分布（50mm 以内・150mm 以内・それより大きい）と、
  大きい物の一覧を出す。網掛けの線は壁の外形の中に引かれるので、高さは外形に近く、幅は線の間隔の分だけ短く出る

- drafts（2026-11-20 第 30 回・計画の追記 2026-11-19 の 3 の 2 段目の (4)）: 製品の下書き（`elevation_walls.wall_answer_drafts`）を
  人の答えと突き合わせる。区間の物差し（上の部材の下端・柱の面の間）は製品の `wall_answer_sync.bay_faces`（答えから壁を
  作るのと同じ段取りに全高の答えを仮に置く）で、計算後の DB の写しの部材から作る（製品のコードを呼ぶので使い捨てのコンテナで）。
  答えは `wall_build_check.answers_for_plan` で製品の答えの形にする（要確認は外す・腰壁の高さが無い区間は 650・同じ区間の
  腰壁と垂壁は koshi_tare）。数えるのは: 下書きになった・種類も合う・腰壁の高さ（koshi_mm）と垂壁の高さ（tare_mm）の差・
  聞く理由ごと（no_faces は物差しを作れなかった理由ごと）・下書きの行が無い（その区間に網掛けも線も無い）。答えの外の
  下書き（要確認の区間・答えの無い区間）は種類ごとに数える（気づきすぎの材料）

使い方:
  docker run --rm --network none -v <worktree>/backend:/app:ro -v <この置き場>:/work -v <図面の置き場>:/pdf:ro -w /work \\
    --entrypoint python formwork-cad-backend:latest elevation_product_score.py read /pdf/<図面>.pdf 43 44 45 46 47 --out /work/<結果>.json
  python3 -I elevation_product_score.py score <結果>.json <答えの置き場>/walls-2f-elevations.json [--floor 2FL] [--out 採点.json]
  答えの無い案件（照合用のほかの案件）: drafts --dump <写し> --project <案件> --pdf <図面> --out <結果>.json（頁:答え を付けない）
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

LOW_MM = 300        # 下に付くとみなす、組の下端と階の線の差
HIGH_MM = 1500      # 上に付くとみなす、組の上端と上の階の線の差（上の梁の成と床板の厚さの分）
SILL_MM = 650       # 腰壁の高さの答えが無い時の既定（岐阜の答えの kinds「床から 650」。棚だけの決め）
NEAR_MM, FAR_MM = 50, 150   # 寸法の差の分け目


def page_words(pdf, page):
    """製品の document_words と同じ形の語（{"text", "bbox_2d"}・頁に対する割合・回転した頁は幅と高さを入れ替える）"""
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "w.html"
        subprocess.run(["pdftotext", "-bbox-layout", "-enc", "UTF-8", "-f", str(page), "-l", str(page), pdf, str(out)],
                       check=True, timeout=300)
        document = ET.fromstring(out.read_bytes())
    info = subprocess.run(["pdfinfo", "-f", str(page), "-l", str(page), pdf], capture_output=True, text=True,
                          check=True, timeout=120).stdout
    node = next(n for n in document.iter() if n.tag.rsplit("}", 1)[-1] == "page")
    width, height = float(node.attrib["width"]), float(node.attrib["height"])
    rotation = re.search(r"^Page\s+%d\s+rot:\s+(-?\d+)" % page, info, re.MULTILINE)
    if rotation and int(rotation.group(1)) % 180 == 90:
        width, height = height, width
    return [{"text": "".join(n.itertext()).strip(),
             "bbox_2d": [float(n.attrib["xMin"]) / width, float(n.attrib["yMin"]) / height,
                         float(n.attrib["xMax"]) / width, float(n.attrib["yMax"]) / height]}
            for n in node.iter() if n.tag.rsplit("}", 1)[-1] == "word" and "".join(n.itertext()).strip()]


def read(args):
    sys.path.insert(0, "/app")
    from src.services.elevation_walls import read_page_elevation_walls   # 製品の読み（コンテナの中だけ）

    out = {str(page): read_page_elevation_walls(Path(args.pdf), page, page_words(args.pdf, page)) for page in args.pages}
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for page, result in out.items():
        print(page, result["status"], result.get("reason") or "", "軸組図", len(result["elevations"]),
              "外した題", len(result["skipped"]), "範囲の外の網掛け", result.get("hatch_outside"))


def kind_of(piece, height):
    low = piece["bottom_mm"] <= LOW_MM
    high = piece["top_mm"] >= height - HIGH_MM
    return {(True, True): "全高", (True, False): "腰壁", (False, True): "垂壁"}.get((low, high), "中ほど")


def measure(wall, same_kind):
    """種類の合う組から、答えと比べる高さ・幅（mm）を出す。比べる答えの無い物は None"""
    out = {"height_answer": None, "height_mm": None, "partial_answer": None, "partial_mm": None}
    if not same_kind:
        return out
    if wall["kind"] in ("腰壁", "垂壁"):
        answer = wall.get("height_mm") or (SILL_MM if wall["kind"] == "腰壁" else None)
        if answer:
            out["height_answer"] = answer
            out["height_mm"] = max(p["top_mm"] - p["bottom_mm"] for p in same_kind)
    if wall.get("partial_mm"):
        out["partial_answer"] = wall["partial_mm"]
        out["partial_mm"] = max(p["to_mm"] for p in same_kind) - min(p["from_mm"] for p in same_kind)
    return out


def size_summary(rows, what):
    diffs = [r[what + "_mm"] - r[what + "_answer"] for r in rows if r.get(what + "_answer") is not None]
    return {"compared": len(diffs), "near": sum(abs(d) <= NEAR_MM for d in diffs),
            "mid": sum(NEAR_MM < abs(d) <= FAR_MM for d in diffs), "far": sum(abs(d) > FAR_MM for d in diffs),
            "median_diff": sorted(diffs)[len(diffs) // 2] if diffs else None}


def _bay(text):
    return tuple(sorted(text.split("-")))


def score(args):
    product = json.loads(Path(args.result).read_text(encoding="utf-8"))
    answer = json.loads(Path(args.answers).read_text(encoding="utf-8"))
    floor = args.floor or re.match(r"(\w+?)（", answer["story"]).group(1).replace("F", "FL")
    pieces, lines_read = {}, set()
    for page, result in product.items():
        for elevation in result.get("elevations") or []:
            for story in elevation["stories"]:
                if story["floor"] != floor:
                    continue
                lines_read.add(elevation["name"])
                for piece in story["pieces"]:
                    key = (elevation["name"], _bay(piece["bay"]))
                    pieces.setdefault(key, []).append({**piece, "kind": kind_of(piece, story["height_mm"]), "page": page})
    rows, unsure = [], []
    for wall in answer["walls"]:
        for bay in wall["bays"]:
            key = (wall["line"], _bay(bay))
            found = pieces.get(key, [])
            row = {"line": wall["line"], "bay": bay, "kind": wall["kind"], "line_read": wall["line"] in lines_read,
                   "found": bool(found), "kind_ok": any(p["kind"] == wall["kind"] for p in found),
                   "product_kinds": sorted({p["kind"] for p in found})}
            row.update(measure(wall, [p for p in found if p["kind"] == wall["kind"]]))
            (unsure if wall.get("confidence") == "要確認" else rows).append(row)
    answered = {(r["line"], _bay(r["bay"])) for r in rows + unsure}
    outside = [{"line": line, "bay": "-".join(bay), "kinds": sorted({p["kind"] for p in found}),
                "pieces": [[p["from_mm"], p["to_mm"], p["bottom_mm"], p["top_mm"]] for p in found]}
               for (line, bay), found in sorted(pieces.items()) if (line, bay) not in answered]
    summary = {"floor": floor, "answers": len(rows), "found": sum(r["found"] for r in rows),
               "kind_ok": sum(r["kind_ok"] for r in rows), "lines_not_read": sorted({r["line"] for r in rows if not r["line_read"]}),
               "unsure": len(unsure), "unsure_found": sum(r["found"] for r in unsure),
               "outside_answers": len(outside),
               "by_kind": {k: [sum(1 for r in rows if r["kind"] == k), sum(r["found"] for r in rows if r["kind"] == k),
                               sum(r["kind_ok"] for r in rows if r["kind"] == k)] for k in sorted({r["kind"] for r in rows})}}
    summary["sizes"] = {what: size_summary(rows, what) for what in ("height", "partial")}
    report = {"summary": summary, "rows": rows, "unsure": unsure, "outside": outside}
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    for r in rows:
        if not r["kind_ok"]:
            print("  合わない", r["line"], r["bay"], "答え", r["kind"], "製品", r["product_kinds"] or "（無し）",
                  "" if r["line_read"] else "（通りを読めない）")
    for what, label in (("height", "高さ"), ("partial", "幅")):
        for r in rows:
            if r.get(what + "_answer") is not None and abs(r[what + "_mm"] - r[what + "_answer"]) > FAR_MM:
                print("  " + label + "の差", r["line"], r["bay"], r["kind"], "答え", r[what + "_answer"], "製品", r[what + "_mm"])


def _height_rows(pairs):
    diffs = [got - want for got, want in pairs]
    return {"compared": len(diffs), "near": sum(abs(d) <= NEAR_MM for d in diffs),
            "mid": sum(NEAR_MM < abs(d) <= FAR_MM for d in diffs), "far": sum(abs(d) > FAR_MM for d in diffs),
            "median_diff": sorted(diffs)[len(diffs) // 2] if diffs else None}


def drafts(args):
    """製品の下書きを人の答えと突き合わせる（使い捨てのコンテナの中だけ・DB へ書かない）"""
    import collections
    import hashlib

    sys.path.insert(0, "/app")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from wall_build_check import answers_for_plan, frame_rows, member_rows, read_dump, reason_rows, _num
    from src.services.elevation_walls import READER_VERSION, wall_answer_drafts
    from src.services.page_frames import page_frames
    from src.services.wall_answer_sync import bay_faces
    from src.services.wall_answers import answer_key
    from src.services.wall_bands import schedule_from_rows
    from src.services.wall_sections import column_shifts
    from src.services.watches.drawing_words import read_drawing
    from src.services.watches.pickup import page_roles_count

    dump_path = Path(args.dump)
    data = read_dump(dump_path, args.project)
    pdf = Path(args.pdf).read_bytes()
    pdf_sha = hashlib.sha256(pdf).hexdigest()
    drawing = next((d for d in data["drawings"] if d.get("content_sha256") == pdf_sha), None)
    if drawing is None:      # 指紋の列が空の古い写し（公開環境の退避 2026-11-12）は、置き場のファイル名＝図面の番号で突き合わせる
        drawing = next(d for d in data["drawings"] if d["id"] == Path(args.pdf).stem)
    frames = page_frames(frame_rows(data["members"])).get(drawing["id"]) or {}
    schedule = schedule_from_rows([{"symbol": r["symbol"], "member_type": r["member_type"], "width": _num(r["width"])}
                                   for r in data["schedules"]])
    record = read_drawing(pdf, int(drawing["page_count"]), schedule, frames,
                          json.loads(drawing["page_roles"]) if drawing.get("page_roles") else None)
    elevation_records = {int(p): e["elevation_walls"] for p, e in (record.get("pages") or {}).items()
                         if isinstance(e, dict) and e.get("elevation_walls")}
    elevations = {f["id"]: float(f["elevation"]) for f in data["floors"]}
    members = member_rows(data["members"])
    shifts = column_shifts(reason_rows(data["column_reasons"]))

    floor_ids, answers, answered_any, unsure_keys, notes = {}, {}, set(), set(), {}
    for spec in args.specs:
        page_text, answer_name = spec.split(":")
        answer = json.loads((Path(args.answers) / answer_name).read_text(encoding="utf-8"))
        frame = frames.get(int(page_text)) or {}
        if frame.get("source") != "import_grid":
            print("取込の対応の無い頁", page_text)
            continue
        name = re.match(r"(\w+?)（", answer["story"]).group(1).replace("F", "FL")
        floor_id = str(frame["floor_id"])
        floor_ids[name] = floor_id
        got, _skipped = answers_for_plan(answer, floor_id, SILL_MM)
        answers[name] = got
        for wall in answer["walls"]:
            for bay in wall["bays"]:
                key = answer_key(floor_id, wall["line"], *bay.split("-"))
                answered_any.add(key)
                if wall.get("partial_mm"):
                    notes[key] = wall.get("note") or ""
                if wall.get("confidence") == "要確認":
                    unsure_keys.add(key)

    first = wall_answer_drafts(elevation_records, {})            # 区間の一覧（物差しなし）
    if not args.specs:
        # 答えの無い案件（照合用のほかの案件の気づきすぎの確かめ・2026-11-20 第 31 回）: 読めた軸組図の頁と、
        # 物差しを作る前の区間の行を階・結果ごとに数えるだけ（物差しは階の対応が要るので作らない）
        rows_by = collections.Counter(f'{r["floor"]}:{r["draft"]["kind"] if r["draft"] else "ask:" + r["ask"]["code"]}'
                                      for r in first)
        summary = {"inputs": {"dump": dump_path.name, "dump_sha256": hashlib.sha256(dump_path.read_bytes()).hexdigest(),
                              "pdf_sha256": pdf_sha, "reader_version": READER_VERSION,
                              "page_count": int(drawing["page_count"]),
                              "page_roles": json.loads(drawing["page_roles"]) if drawing.get("page_roles") else None,
                              "elevation_pages": sorted(elevation_records)},
                   "rows": len(first), "rows_by": dict(sorted(rows_by.items())),
                   # 拾いこぼしの見張りの頁の数え（製品の page_roles_count・今の図面の文字の記録で）
                   "pickup_pages": page_roles_count([{**drawing, "page_count": int(drawing["page_count"]),
                                                      "page_roles": json.loads(drawing["page_roles"])
                                                      if drawing.get("page_roles") else None}],
                                                    {str(drawing["id"]): record})}
        Path(args.out).write_text(json.dumps({"summary": summary, "rows": first}, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=1))
        return
    keys = {answer_key(floor_ids[r["floor"]], r["line"], r["start"], r["end"]): r for r in first if r["floor"] in floor_ids}
    for name, got in answers.items():
        keys.update({k: None for k in got if k not in keys})
    faces, face_asks = bay_faces(sorted(keys), elevations=elevations, members=members, shifts=shifts,
                                 records={drawing["id"]: record}, frames={drawing["id"]: frames})
    name_of = {v: k for k, v in floor_ids.items()}

    def by_name(key):
        floor_id, line, a, b = key.split("|")
        return (name_of[floor_id], line, a, b)

    rows = wall_answer_drafts(elevation_records, {by_name(k): v for k, v in faces.items()})
    row_of = {answer_key(floor_ids[r["floor"]], r["line"], r["start"], r["end"]): r for r in rows if r["floor"] in floor_ids}

    out_rows, summary = [], {"inputs": {"dump": dump_path.name, "dump_sha256": hashlib.sha256(dump_path.read_bytes()).hexdigest(),
                                        "pdf_sha256": pdf_sha, "reader_version": READER_VERSION,
                                        "elevation_pages": sorted(elevation_records)},
                             "faces": {"keys": len(keys), "made": len(faces),
                                       "asks": dict(sorted(collections.Counter(face_asks.values()).items()))},
                             "floors": {}}
    for name, got in answers.items():
        floor_id = floor_ids[name]
        counts = collections.Counter()
        asks, koshi, tare, wrong = collections.Counter(), [], [], collections.Counter()
        part, part_lengths = collections.Counter(), []
        for key, want in sorted(got.items()):
            row = row_of.get(key)
            item = {"key": key, "answer": {k: want.get(k) for k in ("kind", "koshi_mm", "tare_mm", "length_mm")}}
            if want.get("length_mm") is not None:
                # 一部だけの壁の答え（2026-11-23 第 83 回）: 下書きの範囲（長さ・どちらの端から）を答えの幅と文の端と比べる。
                # 答えの端は文の「◯◯ 側」（区間の端の通りの名前）だけを読む（棚だけの読み・無ければ「端が文に無い」）
                ends = [m for m in re.findall(r"([XY][A-Z]*\d+)\s*側", notes.get(key, "")) if m in key.split("|")[2:]]
                want_end = ends[0] if len(set(ends)) == 1 else None
                item["answer_end"] = want_end
                part["answers"] += 1
                draft = row["draft"] if row else None
                if row is None:
                    part["no_row"] += 1
                elif draft is None:
                    part["ask:" + row["ask"]["code"]] += 1
                elif draft.get("length_mm") is None:
                    part["draft_whole_bay"] += 1          # 網掛けは区間いっぱいに見えた（答えは一部だけ）
                else:
                    part["range_draft"] += 1
                    part_lengths.append((draft["length_mm"], want["length_mm"]))
                    part["offset_0" if draft.get("offset_mm") == 0 else "offset_more"] += 1
                    part["end_" + ("unknown" if want_end is None else "ok" if draft["range_from"] == want_end
                                   else "wrong")] += 1
            if row is None:
                counts["no_row"] += 1
                item["result"] = "no_row"
            elif row["draft"] is None:
                code = row["ask"]["code"]
                if code == "no_faces":
                    code = "no_faces:" + face_asks.get(key, "?")
                asks[code] += 1
                item.update(result="ask", code=code, reason=row["ask"]["reason"])
            else:
                draft = row["draft"]
                counts["draft"] += 1
                item.update(result="draft", draft=draft, faces=vars(faces[key]) if key in faces else None)
                if draft["kind"] == want["kind"]:
                    counts["kind_ok"] += 1
                    if want.get("koshi_mm") is not None:
                        koshi.append((draft["koshi_mm"], want["koshi_mm"]))
                    if want.get("tare_mm") is not None:
                        tare.append((draft["tare_mm"], want["tare_mm"]))
                else:
                    wrong[f'{want["kind"]}→{draft["kind"]}'] += 1
            out_rows.append(item)
        outside = collections.Counter()
        for key, row in row_of.items():
            if not key.startswith(floor_id + "|") or key in got:
                continue
            where = "unsure" if key in unsure_keys else ("other_answer" if key in answered_any else "no_answer")
            outside[f'{where}:{row["draft"]["kind"] if row["draft"] else "ask:" + row["ask"]["code"]}'] += 1
            out_rows.append({"key": key, "result": "outside", "where": where, "draft": row["draft"], "ask": row["ask"]})
        summary["floors"][name] = {"answers": len(got), "draft": counts["draft"], "kind_ok": counts["kind_ok"],
                                   "kind_wrong": dict(sorted(wrong.items())), "no_row": counts["no_row"],
                                   "asks": dict(sorted(asks.items())),
                                   "koshi_mm": _height_rows(koshi), "tare_mm": _height_rows(tare),
                                   "part": dict(sorted(part.items())), "part_length_mm": _height_rows(part_lengths),
                                   "outside": dict(sorted(outside.items()))}
    Path(args.out).write_text(json.dumps({"summary": summary, "rows": out_rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="step", required=True)
    r = sub.add_parser("read")
    r.add_argument("pdf")
    r.add_argument("pages", type=int, nargs="+")
    r.add_argument("--out", required=True)
    s = sub.add_parser("score")
    s.add_argument("result")
    s.add_argument("answers")
    s.add_argument("--floor")
    s.add_argument("--out")
    d = sub.add_parser("drafts")
    d.add_argument("--dump", required=True)
    d.add_argument("--project", required=True)
    d.add_argument("--pdf", required=True)
    d.add_argument("--answers")
    d.add_argument("specs", nargs="*", help="伏図の頁:答え（例 39:walls-2f-elevations.json。頁の取込の対応で階を決める）。"
                                            "無ければ答えの無い案件として、読めた軸組図の頁と区間の行だけを数える")
    d.add_argument("--out", required=True)
    args = parser.parse_args()
    {"read": read, "score": score, "drafts": drafts}[args.step](args)


if __name__ == "__main__":
    main()
