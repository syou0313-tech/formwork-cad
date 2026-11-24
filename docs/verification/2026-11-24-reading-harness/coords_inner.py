"""段 0 の 3（位置の答え方）: 製品の読取（AIVisionService.read_plan_layout・read_plan_labels）を、位置の答え方だけ変えて読ませる。

  python coords_inner.py ask <計画.json>   … [{"arm": "<名前>@<layout|labels>@<ratio|fitratio|pixel>", "model", "run"}]
  ratio    … 製品のまま（200dpi の絵・0〜1 の割合）
  fitratio … API が縮めない大きさへ手元で縮めた絵・0〜1 の割合（絵と答え方を分けるための比べ）
  pixel    … 縮めた絵・絶対の画素（指示の「座標:」の 1 行と、符号の一覧の x・y だけを置き換える。ほかの文は製品のまま）
答えは /out/<arm>.<model>.<run>.json。費用の上限・2 回失敗で止めるのは ask_inner.py と同じ。
"""
import asyncio
import json
import sys
import time
from pathlib import Path
from uuid import uuid4  # noqa: F401

sys.path.insert(0, "/tool")
import ask_inner as base  # noqa: E402
from src.services.ai_vision_service import AIVisionService  # noqa: E402

IN, OUT = base.IN, base.OUT
OLD = "座標: 画像の左上が (0,0)、右下が (1,1)"
CAP = float(sys.argv[3]) if len(sys.argv) > 3 else 9.0


async def one(item):
    name, task, style = item["arm"].split("@")
    meta = json.loads((IN / f"{name}.json").read_text())
    w, h = meta["fit"]
    image = (IN / f"{name}.{'full' if style == 'ratio' else 'fit'}.png").read_bytes()
    service = AIVisionService(model_pro=item["model"])
    real = service.gemini.analyze_with_prompt
    seen = {}

    async def call(**kw):
        if style == "pixel":
            assert OLD in kw["system_prompt"]
            kw["system_prompt"] = kw["system_prompt"].replace(
                OLD, f"座標: 画像の絶対の画素（整数）。画像は横 {w}×縦 {h} 画素で、左上が (0,0)、右下が ({w},{h})")
        seen["system"] = kw["system_prompt"]
        return await real(**kw)
    service.gemini.analyze_with_prompt = call
    if task == "layout":
        return await service.read_plan_layout(image)
    labels = [dict(label) for label in meta["labels"]]
    for label in labels:
        if style == "pixel":
            label["x"], label["y"] = round(label["x"] * w), round(label["y"] * h)
        else:
            label["x"], label["y"] = round(label["x"], 4), round(label["y"], 4)
    return await service.read_plan_labels(image, labels)


async def main(plan):
    spent, failed = 0.0, 0
    for item in plan:
        path = OUT / f"{item['arm']}.{item['model']}.{item['run']}.json"
        if path.exists():
            continue
        base.USAGE.clear()
        started = time.monotonic()
        result = await one(item)
        result.pop("raw_response", None)
        used = sum(base.cost(u) for u in base.USAGE)
        spent += used
        ok = bool(result.get("success"))
        path.with_suffix(".json" if ok else ".failed.json").write_text(json.dumps(
            {**item, "result": result, "usage": list(base.USAGE), "usd": round(used, 4), "wall_s": round(time.monotonic() - started, 1)},
            ensure_ascii=False))
        failed = 0 if ok else failed + 1
        print(item["arm"], item["model"], item["run"], "成功" if ok else f"失敗 {result.get('error_code')}", f"{used:.3f}米ドル",
              f"{time.monotonic() - started:.0f}秒", flush=True)
        if failed >= 2:
            print("2 回続けて失敗したので止める"); return 2
        if spent >= CAP:
            print("費用の上限で止める"); return 3
    print(f"合計 {spent:.3f} 米ドル")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(json.loads(Path(sys.argv[2]).read_text()))))
