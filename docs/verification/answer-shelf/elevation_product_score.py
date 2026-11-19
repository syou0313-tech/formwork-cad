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

使い方:
  docker run --rm --network none -v <worktree>/backend:/app:ro -v <この置き場>:/work -v <図面の置き場>:/pdf:ro -w /work \\
    --entrypoint python formwork-cad-backend:latest elevation_product_score.py read /pdf/<図面>.pdf 43 44 45 46 47 --out /work/<結果>.json
  python3 -I elevation_product_score.py score <結果>.json <答えの置き場>/walls-2f-elevations.json [--floor 2FL] [--out 採点.json]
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
    report = {"summary": summary, "rows": rows, "unsure": unsure, "outside": outside}
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    for r in rows:
        if not r["kind_ok"]:
            print("  合わない", r["line"], r["bay"], "答え", r["kind"], "製品", r["product_kinds"] or "（無し）",
                  "" if r["line_read"] else "（通りを読めない）")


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
    args = parser.parse_args()
    (read if args.step == "read" else score)(args)


if __name__ == "__main__":
    main()
