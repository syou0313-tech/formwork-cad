"""隔離環境の処理担当の中で動かす探り（製品の AI 呼び出しをそのまま使い、質問の形だけを変える）。

今の取込は「図面 1 頁の全部材を、根拠つきの長い形で 1 回で答えさせる」。部材の多い伏図では応答が長くなりすぎる。
この探りは、PDF の文字の層から取り出した符号の一覧（番号・符号・位置）を先に渡し、
AI には「番号ごとに、種類・向き・両端の位置」だけを短い形で答えさせる。

使い方（外側の lean_probe.py が呼ぶ）: /app/uploads/probe/ の依頼（環境変数 PROBE_JOB のファイル）を読み、結果を同じ場所へ書く。
外へ送るのは、頁の画像と符号の一覧だけ。キーは製品の設定から読み、表示しない。
"""
import asyncio
import io
import json
import logging
import os
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

from src.services.anthropic_service import AnthropicService

logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                    format="[%(asctime)s: %(levelname)s/probe] %(message)s")

PROBE = Path("/app/uploads/probe")

SYSTEM = """あなたは日本の建築構造図（伏図）を読む構造技術者です。
渡された画像は伏図 1 枚（またはその一部）です。図面に書かれた部材の符号（梁・床板などの名前）は、
CAD の文字から取り出した一覧として別に渡します。一覧の各符号について、その符号が指している部材を
画像で確かめ、決められた短い形で答えてください。

座標: 画像の左上が (0,0)、右下が (1,1)。一覧の x, y は符号の文字の中心。r=1 は縦書き（90 度回した文字）。

答えは JSON だけ。形は次のとおり。
{"grid_x": [{"label": "XA13", "px": 0.208}],
 "grid_y": [{"label": "YA7", "py": 0.681}],
 "members": [{"i": 12, "t": "GIR", "d": "X", "a": [0.209, 0.681], "b": [0.259, 0.681]}]}

- grid_x: 縦に引かれた通り芯（左右に並ぶ）の記号と、その線の画像上の x。grid_y: 横に引かれた通り芯の記号と、その線の y。
- members: 一覧の番号 i ごとに 1 件。一覧に無い部材は足さない。
  - t: GIR=大梁（柱と柱をつなぐ梁。PC 梁も含む）／BEM=小梁（梁と梁をつなぐ梁）／CAN=片持ち梁・片持ち床板／
       SLB=床板／WAL=壁／STL=鉄骨の部材／OTH=その他の部材／NOT=部材の符号ではない（凡例・注記・別の小さな図の文字）
  - d: 梁・壁の延びる向き。X=左右、Y=上下。床板は null。
  - a, b: 梁・壁は両端（柱や梁に取り付く点）の位置。床板は、その床板の範囲の左上と右下。
- 図から読み取れないものは t を "UNK"、a と b を null にする。推測で埋めない。
- 説明の文は書かない。"""


def overlay(image_bytes, labels, members, path):
    """読んだ結果を図面に重ねた確認用の画像（梁=線、床板=枠）"""
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    width, height = image.size
    draw = ImageDraw.Draw(image)
    colors = {"GIR": (220, 30, 30), "BEM": (30, 90, 220), "CAN": (200, 0, 200), "SLB": (20, 150, 60),
              "WAL": (160, 100, 20), "STL": (120, 120, 120), "OTH": (0, 160, 160), "UNK": (255, 140, 0)}
    by_index = {label["i"]: label for label in labels}
    for member in members:
        a, b = member.get("a"), member.get("b")
        color = colors.get(member.get("t"), (0, 0, 0))
        label = by_index.get(member.get("i"))
        if isinstance(a, list) and isinstance(b, list) and len(a) == 2 and len(b) == 2:
            pa, pb = (a[0] * width, a[1] * height), (b[0] * width, b[1] * height)
            if member.get("t") == "SLB":
                draw.rectangle([min(pa[0], pb[0]), min(pa[1], pb[1]), max(pa[0], pb[0]), max(pa[1], pb[1])],
                               outline=color, width=3)
            else:
                draw.line([pa, pb], fill=color, width=5)
                for point in (pa, pb):
                    draw.ellipse([point[0] - 7, point[1] - 7, point[0] + 7, point[1] + 7], outline=color, width=3)
        if label:
            x, y = label["x"] * width, label["y"] * height
            draw.rectangle([x - 4, y - 4, x + 4, y + 4], outline=color, width=2)
    image.save(path, format="PNG")


async def main():
    job = json.loads((PROBE / os.environ.get("PROBE_JOB", "job.json")).read_text())
    image = (PROBE / job["image"]).read_bytes()
    labels = job["labels"]
    crop = job.get("crop")  # [x0, y0, x1, y1]（頁に対する割合）。一部だけ読ませる時
    if crop:
        with Image.open(io.BytesIO(image)) as page:
            w, h = page.size
            box = (int(crop[0] * w), int(crop[1] * h), int(crop[2] * w), int(crop[3] * h))
            buffer = io.BytesIO()
            page.crop(box).save(buffer, format="PNG")
            image = buffer.getvalue()
    user = ("符号の一覧（i=番号, s=符号, x,y=文字の中心, r=1 は縦書き）:\n"
            + json.dumps(labels, ensure_ascii=False, separators=(",", ":"))
            + "\nこの一覧の全部の番号について答えてください。")
    service = AnthropicService()
    started = time.monotonic()
    result = await service.analyze_with_prompt(image, SYSTEM, user, use_pro=job.get("use_pro", True))
    elapsed = round(time.monotonic() - started, 1)
    out = {"label": job["label"], "elapsed_seconds": elapsed, "success": bool(result.get("success")),
           "error_code": result.get("error_code"), "error": result.get("error"),
           "model": result.get("model_used"), "labels": len(labels),
           "grid_x": result.get("grid_x"), "grid_y": result.get("grid_y"), "members": result.get("members"),
           "raw_chars": len(result.get("raw_response") or "")}
    (PROBE / f"out-{job['label']}.json").write_text(json.dumps(out, ensure_ascii=False) + "\n")
    if out["success"] and isinstance(out["members"], list):
        overlay(image, labels, out["members"], PROBE / f"overlay-{job['label']}.png")
    print(json.dumps({k: out[k] for k in ("label", "elapsed_seconds", "success", "error_code", "model", "labels", "raw_chars")}
                     | {"members": len(out["members"] or [])}, ensure_ascii=False))


asyncio.run(main())
