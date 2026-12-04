"""同じ第0〜3段の記録から第4段を通常の代役で実行し、図面を保存せず件数を比べる。"""

import argparse
import io
import json
import runpy
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from src.services.harness_v2 import pipeline, s4_stage
from src.services.harness_v2.pipeline_stream import read_rows, stage_io
from src.services.harness_v2.pipeline_ai import MockAnswers


def groups(sizes):
    counts = Counter(min(size, 3) for size in sizes)
    return {label: counts[i] for i, label in enumerate(("0", "1", "2", "3以上"))}


def defects(mark, spans):
    """符号中心を対の軸と法線に射影し、2本の線分の間にあるかを数える。"""
    short = wide = 0
    for span in spans:
        start, end = span["範囲"]
        short += end - start < 400
        vx, vy = span["向き"]
        x, y = mark["位置_mm"]
        along = x * vx + y * vy
        across = -x * vy + y * vx
        lo, hi = span["両側"]
        wide += span["幅_mm"] >= 1000 and start <= along <= end and lo <= across <= hi
    return len(spans), short, wide


def count_records(out):
    signs = {}
    spans = []
    sizes = []
    empty = waiting = asked = pending_lengths = 0
    with stage_io():
        saved = pipeline.read_json(out / "S4.json")
        for row in read_rows(saved, "records"):
            v = row["値"]
            if row["対象"] == "梁のスパン":
                spans.append((row["状態"], v.get("決めた道"), v.get("符号の札")))
                if row["状態"] == "仮" and v.get("決めた道") == "符号の札" and "内法の長さ_mm" in v:
                    pending_lengths += v["内法の長さ_mm"] is None
            if row["対象"] != "伏図の符号と位置":
                continue
            trace = v.get("線の絞り込み", {})
            signs[row["番号"]] = (v.get("種類"), trace.get("選んだ条件"),
                                  bool(trace.get("照会前の幅_mm")))
            if trace.get("判断役を呼ぶ条件を評価"):
                size = trace["照会前の対の数"]
                sizes.append(size)
                if size == 0:
                    empty += 1
                    waiting += row["状態"] != "確定" and bool(row["問いの番号"])
                    asked += bool(trace["判断役を呼ぶ条件に該当"])
    by_route = Counter(signs[sign] for state, method, sign in spans
                       if state == "仮" and method == "符号の札")
    return {
        "照会条件を評価した梁符号の候補数別（自動決定・未照会を含む）": groups(sizes),
        "候補0の符号": empty,
        "うち問いを持ち確認待ち": waiting,
        "うち照会": asked,
        "梁のスパン": len(spans),
        "うち符号の札で結んだ仮のスパン": sum(by_route.values()),
        "うち内法の長さが未確認のスパン": pending_lengths,
        "符号の札で結んだ仮のスパンの由来": [
            {"種類": kind, "選んだ条件": route, "リスト幅あり": width, "件数": n}
            for (kind, route, width), n in sorted(by_route.items())
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pdf", "out", "answers", "summary"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if (args.out / "S4.json").exists():
        parser.error("第4段を再利用できないよう、第3段までの出力先を指定してください")
    requests = []
    images = []
    marked = []
    ask = s4_stage.ask_q7
    reply = MockAnswers.__call__

    def observe_candidates(judge, mark, spans, *others, **options):
        requests.append(defects(mark, spans))
        return ask(judge, mark, spans, *others, **options)

    async def observe_image(self, question, attempt, image, system, user, **options):
        if question.base == "Q7":
            with Image.open(io.BytesIO(image)) as crop:
                images.append((question.qid, max(crop.size)))
                raw = user.partition("\n見せる文字・線の情報\n")[2]
                shown, _ = json.JSONDecoder().raw_decode(raw)
                if "候補" in shown:
                    # 色は依頼の見本から。製品が「印あり」とした値を数えない。
                    palette = ((230, 0, 0), (0, 90, 255), (0, 150, 0), (235, 130, 0),
                               (150, 0, 200), (0, 160, 170))
                    pixels = crop.convert("RGB")
                    counts = pixels.getcolors(maxcolors=65536)
                    colours = {rgb for _, rgb in counts} if counts else set(pixels.getdata())
                    size = len(shown["候補"])
                    marked.append((size, (255, 0, 200) in colours,
                                   1 <= size <= 6 and all(rgb in colours for rgb in palette[:size])))
        return await reply(self, question, attempt, image, system, user, **options)

    repo = Path(pipeline.__file__).resolve().parents[4]
    runner = repo / "docs/verification/harness-v2-e2e/run_all.py"
    run = runpy.run_path(str(runner))["main"]
    with patch.object(s4_stage, "ask_q7", observe_candidates), patch.object(MockAnswers, "__call__", observe_image):
        status = run([str(args.pdf), "-", str(args.out), "--answers", str(args.answers),
                      "--mock", "normal", "--stage", "S4"])

    stage = json.loads((args.out / "S4-通し照会.json").read_bytes())
    sent = stage["内訳"]["Q7"]
    result = {
        "第4段の終了値": status,
        "門": stage["門"],
        "決まった": stage["決まった"],
        "全部": stage["全部"],
        "後で詰める": stage["後で詰める"],
        "上流がずれる原因": stage["上流がずれる原因"],
        "Q7の依頼": sent["依頼"],
        "照会した符号の候補数別": groups(row[0] for row in requests),
        "候補対の数": sum(row[0] for row in requests),
        "候補の長さ400mm未満の対": sum(row[1] for row in requests),
        "符号中心をはさむ幅1000mm以上の対": sum(row[2] for row in requests),
        "代役に渡した画像の数": len(images),
        "うち読み直し": sum(qid == "Q11" for qid, _ in images),
        "画像の長辺画素の最小": min((length for _, length in images), default=None),
        "画像の長辺画素の最大": max((length for _, length in images), default=None),
        "新版の候補欄を渡した画像": len(marked),
        "うち桃色の画素がある画像": sum(pink for _, pink, _ in marked),
        "うち候補の色がすべて実画素にある画像": sum(all_colours for _, _, all_colours in marked),
        "送信前の保留": sent["送信できない"],
        "応答が段の記録に入った数": sent["段の記録に入った答え"],
        **count_records(args.out),
    }
    args.summary.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return status or int(len(requests) != sent["依頼"] or len(images) != sent["試行"])


if __name__ == "__main__":
    raise SystemExit(main())
