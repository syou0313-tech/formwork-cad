"""読取のハーネス v2 の S1 を図面に流し、頁ごとの役目と階・人に回る頁を出す（板 T-V2-S1 の (3)・AI なし）。

使い方（使い捨ての容器の中・網なし）:
  python3 run_s1.py <出力の置き場> <名札>=<PDF>=<S0 の唯一の正 .json.gz> [...]
頁の大きさと読まない頁（画像だけ）は S0 の唯一の正から取る。出力: <置き場>/<名札>/summary.json・pages.json・
questions.json・records.jsonl・synonyms.json（育った辞書）。正解（期待値）は読まない。Q2・Q12 は呼ばない。
"""
import gzip
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")
from src.services.harness_v2 import s1_page_roles as s1  # noqa: E402
from src.services.watches.drawing_words import document_words  # noqa: E402


def main() -> int:
    out = Path(sys.argv[1])
    for item in sys.argv[2:]:
        label, pdf, truth_path = item.split("=", 2)
        started = time.time()
        truth = json.loads(gzip.decompress(Path(truth_path).read_bytes()))
        sha = truth["source_sha256"]
        sizes = {p["page"]: tuple(p["size_pt"]) for p in truth["pages"]}
        skip = [p["page"] for p in truth["pages"] if p.get("unread") or p.get("error")]
        words = document_words(Path(pdf).read_bytes(), len(truth["pages"]))
        words = {p: words.get(p, []) for p in sizes}
        result = s1.run_pages(Path(pdf).name, sha, words, sizes, skip_pages=skip,
                              s0_numbers={p: f"S0-{sha[:12]}-p{p}-kind" for p in sizes}, s0_truth=truth)
        target = out / label
        target.mkdir(parents=True, exist_ok=True)
        summary = {**result["summary"], "seconds": round(time.time() - started, 1), "s0_truth": Path(truth_path).name}
        (target / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        (target / "pages.json").write_text(json.dumps(result["pages"], ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        (target / "questions.json").write_text(json.dumps(result["questions"], ensure_ascii=False, indent=1), encoding="utf-8")
        (target / "synonyms.json").write_text(json.dumps(result["synonyms"], ensure_ascii=False, indent=1), encoding="utf-8")
        with (target / "records.jsonl").open("w", encoding="utf-8") as handle:
            for record in result["records"]:
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        print(json.dumps({"label": label, **summary}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
