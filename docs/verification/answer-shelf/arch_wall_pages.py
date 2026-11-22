"""意匠の平面図の頁に、製品の壁の帯の読み（backend/src/services/wall_bands.py）をそのまま当て、頁ごとの帯の量を測る
（答えの棚の道具・2026-11-22・意匠図の段 A の 1 まとまり目。読むだけ・網なし・AI を使わない）。

製品のコードは変えない。製品の読みを呼ぶので、backend を /app に読むだけで置いた使い捨てのコンテナで流す。
帯ごとに、近くの文字で 3 つに分ける（粗い分け方。種類を決める物ではない）:
- 「LGS の記号の近く」: 壁種別記号（L5a・L7b など。意匠図の凡例「L※ LGS壁（壁種別による）」）が帯の箱から --reach-mm の中
- 「RC の注記の近く」: 「RC」「ＲＣ」を含む語が近い（LGS の記号が近い時は LGS を先に取る）
- 「種類不明」: どちらも近くに無い（RC の壁か乾式かを図の文字から言えない）
記号は部屋の中にも書かれるので、平行に近い 2 つの壁の片方に付いた記号を両方に数え得る（LGS の側へ多めに倒れる）。

頁の種類は図枠の図名（製品の page_title）をそのまま出す。縮尺が決まらない頁は製品の理由（status・reason）をそのまま残す。

使い方（ホストの図面の置き場と符号表の JSON を読むだけで置く）:
  docker run --rm --network none --memory 3g --entrypoint python -v <作業ツリー>/backend:/app:ro \\
    -v <作業ツリー>/docs/verification/answer-shelf:/tool:ro -v <出力>:/work -v <図面の置き場>:/pdf:ro -w /work <backend の image> \\
    /tool/arch_wall_pages.py /pdf/<意匠図>.pdf <符号表.json> <鍵> 32-36,50-63 out.json [--reach-mm 600]
  符号表.json は wall_band_versions/dump_schedules.py で計算後の写しから作る（壁の厚さの窓に使う）。
"""
import argparse
import collections
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")
import src.services.wall_bands as WB  # noqa: E402
from src.services.drawing_text_reading import page_title  # noqa: E402
from src.services.watches.drawing_words import document_words  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from arch_wall_overlap import LGS_LABEL as LGS, equip_label_blocks  # noqa: E402  語の後ろに付く「垂れ壁L5a」も取る（2026-11-22 第 71 回）

RC = re.compile(r"RC|ＲＣ")


def pages_of(text):
    out = []
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        out.extend(range(int(lo), int(hi or lo) + 1))
    return out


def near(box, tokens, reach_x, reach_y):
    x0, y0, x1, y1 = box
    return any(x0 - reach_x <= x <= x1 + reach_x and y0 - reach_y <= y <= y1 + reach_y for x, y in tokens)


def summarize(result, words, reach_mm, words_mm=1500.0, equip_mm=3000.0):
    """帯を「LGS の記号の近く・RC の注記の近く・種類不明」に分け、本数と長さ（m）を厚さごとに数える。
    帯ごとに words_mm の中の語（同じ語は 1 つ・切り詰めない）を band["words"] に残す（設備の基礎の語・高さを
    arch_wall_overlap.py の仕分けで読む）。設備の注記の塊（「設備基礎」とその下の行の仕様）は equip_mm の中なら 1 つの文で足す
    （注記は基礎の脇に置かれ、語の 1 つずつは words_mm より離れることがある）"""
    scale = (result.get("measures") or {}).get("scale") or {}
    mm_per_pt = scale.get("mm_per_pt")
    size = result.get("size_pt")
    tokens_lgs, tokens_rc, tokens_all = [], [], []
    for word in words or []:
        text, box = str(word.get("text") or "").strip(), word.get("bbox_2d")
        if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        centre = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        tokens_all.append((text, centre))
        if LGS.search(text):
            tokens_lgs.append(centre)
        elif RC.search(text):
            tokens_rc.append(centre)
    blocks = equip_label_blocks(words)
    groups = collections.defaultdict(lambda: {"count": 0, "length_m": 0.0})
    if mm_per_pt and size:
        reach_x, reach_y = reach_mm / mm_per_pt / size[0], reach_mm / mm_per_pt / size[1]
        for band in result.get("bands") or []:
            kind = ("lgs_label" if near(band["box"], tokens_lgs, reach_x, reach_y)
                    else "rc_note" if near(band["box"], tokens_rc, reach_x, reach_y) else "unknown")
            band["near"] = kind            # 帯ごとの分け（arch_wall_overlap.py が構造の壁と重ねる時に使う）
            wx, wy = words_mm / mm_per_pt / size[0], words_mm / mm_per_pt / size[1]
            near_words = []
            for text, centre in tokens_all:
                if text not in near_words and near(band["box"], [centre], wx, wy):
                    near_words.append(text)
            ex, ey = equip_mm / mm_per_pt / size[0], equip_mm / mm_per_pt / size[1]
            for text, centre in blocks:
                if text not in near_words and near(band["box"], [centre], ex, ey):
                    near_words.append(text)
            band["words"] = near_words
            for key in (kind, f"{kind}:{band.get('thickness_mm')}"):
                groups[key]["count"] += 1
                groups[key]["length_m"] += band["length_mm"] / 1000.0
    for value in groups.values():
        value["length_m"] = round(value["length_m"], 1)
    return {"labels": {"lgs": len(tokens_lgs), "rc": len(tokens_rc)}, "groups": dict(sorted(groups.items()))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf")
    parser.add_argument("schedules")
    parser.add_argument("key")
    parser.add_argument("pages")
    parser.add_argument("out")
    parser.add_argument("--reach-mm", type=float, default=600.0)
    parser.add_argument("--words-mm", type=float, default=1500.0, help="帯ごとに残す近くの語の範囲")
    parser.add_argument("--equip-mm", type=float, default=3000.0, help="設備の注記の塊を帯に結ぶ範囲")
    args = parser.parse_args()
    WB.MAX_BANDS = 100000          # 帯の切り捨てを無くす（量を測るため）
    schedule = WB.schedule_from_rows(json.loads(Path(args.schedules).read_text(encoding="utf-8"))[args.key])
    info = subprocess.run(["pdfinfo", args.pdf], capture_output=True, text=True).stdout
    count = int(next(line.split()[-1] for line in info.splitlines() if line.startswith("Pages:")))
    words = document_words(Path(args.pdf).read_bytes(), count)
    pages = {}
    for page in pages_of(args.pages):
        started = time.monotonic()
        result = WB.read_page_wall_bands(Path(args.pdf), page, words.get(page), schedule)
        result.pop("segments", None)
        scale = (result.get("measures") or {}).get("scale") or {}
        summary = summarize(result, words.get(page), args.reach_mm, args.words_mm, args.equip_mm) if result["status"] == "ok" else None
        bands = result.get("bands") or []
        pages[str(page)] = {"title": page_title(words.get(page) or []), "status": result["status"],
                            "reason": result.get("reason"), "mm_per_pt": scale.get("mm_per_pt"),
                            "title_scales": scale.get("title_scales"), "bands": len(bands),
                            "length_m": round(sum(b["length_mm"] for b in bands) / 1000.0, 1), "summary": summary,
                            "seconds": round(time.monotonic() - started, 1), "result": result}
        groups = (summary or {}).get("groups") or {}
        print(page, pages[str(page)]["title"], result["status"], "bands", len(bands), "m", pages[str(page)]["length_m"],
              {k: v["length_m"] for k, v in groups.items() if ":" not in k}, flush=True)
    Path(args.out).write_text(json.dumps({"reader_version": WB.READER_VERSION, "reach_mm": args.reach_mm,
                                          "words_mm": args.words_mm, "equip_mm": args.equip_mm,
                                          "pages": pages}, ensure_ascii=False, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
