"""製品の頁の選び（wall_band_pages）で壁の帯を読む頁を決め、頁ごとに read_page_wall_bands の結果を丸ごと書く（読むだけ・網なし）。
MAX_BANDS を大きくして帯の切り捨てを無くす（前後の突き合わせのため）"""
import json, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/app")
import src.services.wall_bands as WB  # noqa: E402
WB.MAX_BANDS = 100000
from src.services.watches.drawing_words import document_words, page_record, wall_band_pages  # noqa: E402
pdf, schedules, key, frames_path, drawing_id, out = sys.argv[1:7]
info = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
page_count = int(next(l.split()[-1] for l in info.splitlines() if l.startswith("Pages:")))
schedule = WB.schedule_from_rows(json.loads(Path(schedules).read_text(encoding="utf-8"))[key])
raw = json.loads(Path(frames_path).read_text(encoding="utf-8")).get(drawing_id) or {}
frames = {int(p): f for p, f in raw.items()}
words_by_page = document_words(Path(pdf).read_bytes(), page_count)
records, unreadable, plans = {}, [], {}
for page in range(1, page_count + 1):
    words = words_by_page.get(page)
    rec = page_record(words)
    if rec is None:
        unreadable.append(page); continue
    if rec:
        records[str(page)] = rec
    if rec.get("plan_extras"):
        plans[page] = words
wall_pages, skipped = wall_band_pages(plans, records, frames, None, unreadable, page_count)
print("version", WB.READER_VERSION, "wall_pages", sorted(wall_pages), "skipped", skipped, flush=True)
results = {}
for page in sorted(wall_pages):
    t = time.monotonic()
    r = WB.read_page_wall_bands(Path(pdf), page, words_by_page.get(page), schedule, frame=frames.get(page))
    r.pop("segments", None)
    results[str(page)] = r
    print(page, r["status"], "bands", len(r.get("bands") or []), "sec", round(time.monotonic() - t, 1), flush=True)
Path(out).write_text(json.dumps({"version": WB.READER_VERSION, "wall_pages": sorted(wall_pages), "pages": results}, ensure_ascii=False), encoding="utf-8")
