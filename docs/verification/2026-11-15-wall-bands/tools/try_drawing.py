"""製品の図面の文字を読む処理（read_drawing）を、取込の対応と頁の仕分けつきで図面 1 つに当てる（読むだけ・網なしの使い捨ての中で）"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, "/app")
from src.services.watches.drawing_words import read_drawing  # noqa: E402
from src.services.wall_bands import schedule_from_rows  # noqa: E402
pdf, schedules, key, frames_path, drawing_id, out = sys.argv[1:7]
roles = json.loads(sys.argv[7]) if len(sys.argv) > 7 and sys.argv[7] != "-" else None
import subprocess
info = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
page_count = int(next(line.split()[-1] for line in info.splitlines() if line.startswith("Pages:")))
schedule = schedule_from_rows(json.loads(Path(schedules).read_text(encoding="utf-8"))[key])
frames = {}
if frames_path != "-":
    raw = json.loads(Path(frames_path).read_text(encoding="utf-8")).get(drawing_id) or {}
    frames = {int(page): frame for page, frame in raw.items()}
started = time.monotonic()
record = read_drawing(Path(pdf).read_bytes(), page_count, schedule, frames, roles)
seconds = round(time.monotonic() - started, 1)
Path(out).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
print("seconds", seconds, "bytes", len(json.dumps(record, ensure_ascii=False)), "skipped", record.get("wall_pages_skipped"))
for page, entry in sorted(record["pages"].items(), key=lambda kv: int(kv[0])):
    wb = entry.get("wall_bands")
    if not wb:
        continue
    m = wb.get("measures", {})
    print(page, wb["status"], (wb.get("reason") or "")[:160], "bands", len(wb.get("bands") or []), "len", wb.get("total_length_mm"),
          "excluded", wb.get("excluded"), "scale", m.get("scale"), "frame", m.get("frame"), "check", m.get("grid_check"))
