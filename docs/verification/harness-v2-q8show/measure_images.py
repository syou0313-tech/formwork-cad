"""第0〜4段を流した非公開の出力先を使い、代役に渡る第5段の画像と文字を数える。"""

import argparse
import io
import json
import runpy
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

from src.services.harness_v2.pipeline_ai import MockAnswers


def has_red_frame(image, crop):
    """実画素で、赤い3画素幅の上下左右の辺が全長にわたりそろうか調べる。"""
    red, green, blue = image.convert("RGB").split()
    diff = ImageChops.lighter(ImageChops.invert(red), ImageChops.lighter(green, blue))
    mask = diff.point(lambda value: 255 if value == 0 else 0)
    if crop.box_pt is None or len(crop.marks) != 1:
        return False
    x0, y0, x1, y1 = crop.box_pt
    sx, sy = image.width / (x1 - x0), image.height / (y1 - y0)
    a, b, c, d = crop.marks[0]
    target = ((a - x0) * sx, (b - y0) * sy, (c - x0) * sx, (d - y0) * sy)
    # 描画時の端数を1画素まで許す。離れた原図の赤い線・文字を含めない。
    expansion = (-8, -8, 8, 8)
    local = tuple(round(point) + margin for point, margin in zip(target, expansion))
    bounds = mask.crop(local).getbbox()
    if bounds is None:
        return False
    x = bounds[0] + local[0]
    y = bounds[1] + local[1]
    right = bounds[2] + local[0]
    bottom = bounds[3] + local[1]
    gaps = (target[0] - x, target[1] - y, right - 1 - target[2], bottom - 1 - target[3])
    if not all(3 <= gap <= 6 for gap in gaps):
        return False
    stroke = 3
    if min(right - x, bottom - y) <= 2 * stroke:
        return False
    edges = (
        (x, y, right, y + stroke),
        (x, bottom - stroke, right, bottom),
        (x, y, x + stroke, bottom),
        (right - stroke, y, right, bottom),
    )
    return all(mask.crop(edge).getextrema() == (255, 255) for edge in edges)


def inspect_payload(raw_image, user, crops):
    shown_json = user.partition("\n見せる文字・線の情報\n")[2]
    try:
        shown, _ = json.JSONDecoder().raw_decode(shown_json)
    except ValueError:
        shown = {}
    if not isinstance(shown, dict):
        shown = {}
    box_mm = shown.get("赤い枠の大きさ_mm")
    sizes = shown.get("リストにある断面の寸法_mm")
    matched = shown.get("寸法が合うリストの部材")
    valid_box = (
        isinstance(box_mm, list) and len(box_mm) == 2
        and all(type(n) is int and n > 0 for n in box_mm)
    )
    fields = (valid_box, isinstance(matched, list), isinstance(sizes, dict))
    if raw_image is None:
        return 0, False, *fields
    with Image.open(io.BytesIO(raw_image)) as image:
        frame = len(crops) == 1 and has_red_frame(image, crops[0])
        return max(image.size), frame, *fields


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("answers", type=Path)
    parser.add_argument("summary", type=Path)
    args = parser.parse_args()
    if (args.out / "S5.json").exists():
        parser.error("保存した答えを再利用しないように、第4段までの出力先を指定してください")
    calls = []
    original = MockAnswers.__call__

    async def observe(self, question, attempt, image, system, user, **kwargs):
        if question.base == "Q8":
            crops = question.reread_crops if question.qid == "Q11" else question.crops
            calls.append((question.qid, *inspect_payload(image, user, crops)))
        return await original(self, question, attempt, image, system, user, **kwargs)

    runner = Path(__file__).resolve().parents[1] / "harness-v2-e2e" / "run_all.py"
    run = runpy.run_path(str(runner))["main"]
    with patch.object(MockAnswers, "__call__", observe):
        status = run([
            str(args.pdf), "-", str(args.out), "--answers", str(args.answers),
            "--mock", "normal", "--stage", "S5",
        ])

    stage = json.loads((args.out / "S5-通し照会.json").read_text())
    gate = json.loads((args.out / "S5.json").read_text())["gate"]
    sent = stage["内訳"]["Q8"]
    lengths = [row[1] for row in calls]
    n = len(calls)
    result = {
        "第5段の終了値": status,
        "門": stage["門"],
        "決まった": stage["決まった"],
        "全部": stage["全部"],
        "後で詰める": stage["後で詰める"],
        "上流がずれる原因": stage["上流がずれる原因"],
        "候補の照会条件ごとの件数": gate["Q8 の照会条件"],
        "Q8の依頼": sent["依頼"],
        "Q8の送信前の保留": sent["送信できない"],
        "Q8の応答が段の記録に入った件数": sent["段の記録に入った答え"],
        "Q8の照合採用": sent["段が照合して採用"],
        "画像": n,
        "うち読み直し": sum(row[0] == "Q11" for row in calls),
        "長い辺の最小_画素": min(lengths, default=None),
        "長い辺の最大_画素": max(lengths, default=None),
        "規定の長い辺": sum(900 <= length <= 1100 for length in lengths),
        "赤い枠が入った画像": sum(row[2] for row in calls),
        "候補の実寸を渡した件数": sum(row[3] for row in calls),
        "合うリストの部材を渡した件数": sum(row[4] for row in calls),
        "種類ごとの断面の寸法を渡した件数": sum(row[5] for row in calls),
    }
    args.summary.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    checked = n > 0 and all(900 <= row[1] <= 1100 and all(row[2:]) for row in calls)
    accounted = (
        sent["送信できない"] == 0
        and sum(row[0] == "Q8" for row in calls) == sent["試行"]
        and sent["依頼"] == gate["Q8 の照会条件"].get("照会", 0)
    )
    return status or int(not (checked and accounted))


if __name__ == "__main__":
    raise SystemExit(main())
