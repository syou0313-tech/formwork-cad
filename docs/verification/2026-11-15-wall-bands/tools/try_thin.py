"""細い群の帯（thinner_lines）を候補にした時の得と誤りを数えるための結果を書く（読むだけ・網なしの使い捨ての中で）。
出力: <out>-base.json（今の帯）と <out>-thin.json（今の帯＋細い群の帯）。棚の採点の道具の入力の形"""
import json, sys
from pathlib import Path
sys.path.insert(0, "/app")
import src.services.wall_bands as WB  # noqa: E402
WB.MAX_EXCLUDED_SAMPLES = 100000
from src.services.watches.drawing_words import document_words  # noqa: E402
mode, pdf, schedules, key, out = sys.argv[1:6]
schedule = WB.schedule_from_rows(json.loads(Path(schedules).read_text(encoding="utf-8"))[key])
import subprocess
info = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
page_count = int(next(line.split()[-1] for line in info.splitlines() if line.startswith("Pages:")))
words = document_words(Path(pdf).read_bytes(), page_count)
results = {}
if mode == "frames":
    frames = {int(p): f for p, f in json.loads(Path(sys.argv[6]).read_text(encoding="utf-8"))[sys.argv[7]].items()}
    pages = [int(p) for p in sys.argv[8].split(",")]
    for page in pages:
        results[page] = WB.read_page_wall_bands(Path(pdf), page, words.get(page), schedule, frame=frames.get(page))
else:  # hints
    hints = json.loads(Path(sys.argv[6]).read_text(encoding="utf-8"))
    pages = [int(p) for p in sys.argv[7].split(",")]
    for page in pages:
        results[page] = WB.read_page_wall_bands(Path(pdf), page, words.get(page), schedule, hints.get(str(page)))
base, thin = {}, {}
for page, r in results.items():
    entry = r.get("excluded", {}).get("thinner_lines") or {"count": 0, "length_mm": 0, "samples": []}
    print(page, r["status"], "bands", len(r["bands"]), "second", (r.get("measures", {}).get("weight") or {}).get("second"),
          "thin", entry["count"], round(entry["length_mm"] / 1000, 1), "m", "classes", (r.get("measures", {}).get("weight") or {}).get("classes"))
    base[str(page)] = r
    thin[str(page)] = {**r, "bands": r["bands"] + entry["samples"]}
Path(out + "-base.json").write_text(json.dumps({"pages": base}, ensure_ascii=False), encoding="utf-8")
Path(out + "-thin.json").write_text(json.dumps({"pages": thin}, ensure_ascii=False), encoding="utf-8")
