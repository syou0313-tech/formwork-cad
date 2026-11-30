"""読取のハーネス v2 の S0 を図面に流し、図ごとの縮尺と決まらなかった図の数を出す（板 T-V2-S0 の (3)・AI なし）。

使い方（使い捨ての容器の中・網なし）:
  python3 run_s0.py [--split 0-4c] <出力の置き場> <名札>=<PDF> [<名札>=<PDF> ...]
出力: <置き場>/<名札>/summary.json（数）・questions.json（人への問い）・records.jsonl（D16 の記録）・
      s0-truth-*.json.gz（唯一の正）。正解（期待値）は読まない。
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")
from src.services.harness_v2 import s0_intake as s0  # noqa: E402


def main() -> int:
    args = sys.argv[1:]
    splitter = "図の検出"
    if "--split" in args:                      # --split 0-4c: 線と文字だけの図の分け方（s0_split.py）
        i = args.index("--split")
        splitter = args[i + 1]
        del args[i:i + 2]
    out = Path(args[0])
    rows = []
    for item in args[1:]:
        label, path = item.split("=", 1)
        content = Path(path).read_bytes()
        started = time.time()
        received = s0.receive([(Path(path).name, content)])
        entry = received["files"][0] if received["files"] else None
        target = out / label
        target.mkdir(parents=True, exist_ok=True)
        result = s0.run_document(Path(path).name, content, out_dir=target, entry=entry, splitter=splitter)
        summary = {**result["summary"], "seconds": round(time.time() - started, 1), "saved": result.get("saved")}
        (target / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        (target / "questions.json").write_text(json.dumps(received["questions"] + result["questions"],
                                                          ensure_ascii=False, indent=1), encoding="utf-8")
        with (target / "records.jsonl").open("w", encoding="utf-8") as handle:
            for record in received["records"] + result["records"]:
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        figures = [{"page": p["page"], "number": f["number"], "kind": f["kind"], "title": f["title"],
                    "state": f["state"], "scale_on_page": f["scale_on_page"], "basis": f["basis"]}
                   for p in result["truth"]["pages"] for f in p.get("figures", [])]
        (target / "figures.json").write_text(json.dumps(figures, ensure_ascii=False, indent=1), encoding="utf-8")
        rows.append({"label": label, **{k: v for k, v in summary.items() if k != "scales"}})
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
