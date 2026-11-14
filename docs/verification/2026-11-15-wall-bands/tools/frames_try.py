"""page_frames を書き出した行に当てて、頁ごとの対応を見る（網なしの使い捨てコンテナの中で）"""
import json, sys
sys.path.insert(0, "/app")
from src.services.page_frames import page_frames
data = json.load(open(sys.argv[1]))
frames = page_frames(data["rows"])
for drawing, pages in frames.items():
    for page, f in sorted(pages.items()):
        fx, fy = f.get("fit_x") or {}, f.get("fit_y") or {}
        print(drawing[:8], page, f.get("source"), "members", f["members"], "points", f["points"], "floors", f["floors"],
              "labels", len(f.get("x") or {}), len(f.get("y") or {}), "dropped", f.get("dropped_labels"),
              "fx", {k: round(v, 4) for k, v in fx.items()}, "fy", {k: round(v, 4) for k, v in fy.items()})
json.dump({d: {str(p): f for p, f in pages.items()} for d, pages in frames.items()}, open(sys.argv[2], "w"), ensure_ascii=False)
