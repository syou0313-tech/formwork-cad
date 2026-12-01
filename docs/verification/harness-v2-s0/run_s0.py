"""読取のハーネス v2 の S0 を図面に流し、図ごとの縮尺と決まらなかった図の数を出す（板 T-V2-S0 の (3)・AI なし）。

使い方（使い捨ての容器の中・網なし）:
  python3 run_s0.py [--split 図の検出] [--synonyms <育った辞書>] <出力の置き場> <名札>=<PDF> [<名札>=<PDF> ...]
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
    splitter = "0-4c"                          # 既定: 設計の順の分け方（s0_split.py・監査 T-V2-S0c-A 13）
    if "--split" in args:                      # --split 図の検出: 図の検出（figures.py）で分ける（選んだ時だけ）
        i = args.index("--split")
        splitter = args[i + 1]
        del args[i:i + 2]
    options = {}
    if "--synonyms" in args:                   # 育った辞書（人が確かめた言い回し・answer_no_scale が書く）を置き場の辞書に重ねて
        i = args.index("--synonyms")           # 0-4d の言い回しに使う（D41・監査 T-V2-S0c-A 14）
        from src.services.harness_v2 import s1_page_roles as s1
        options["no_scale_db"] = s1.merge_synonyms(s1.load_synonyms(), s1.load_synonyms(Path(args[i + 1])))
        del args[i:i + 2]
    out = Path(args[0])
    items = [item.split("=", 1) for item in args[1:]]
    contents = [(label, Path(path).name, Path(path).read_bytes()) for label, path in items]
    # 0-1: 入力の一式を 1 度で受け付ける（同じ指紋は 1 つにまとめる・監査 T-V2-S0c-A 10）
    started = time.time()
    dirs = [out / label for label, _name, _content in contents]
    for target in dirs:
        target.mkdir(parents=True, exist_ok=True)
    ran = s0.run_inputs([(name, content) for _label, name, content in contents], out_dirs=dirs, splitter=splitter, **options)
    rows = []
    for (label, name, _content), target, item in zip(contents, dirs, ran["items"]):
        result = item["result"]
        if result is None:                         # 先の入力と同じ中身（受付でまとめた）。流さず、まとめた先を書く
            summary = {"file": name, "same_as": item["same_as"]}
        else:
            summary = {**result["summary"], "seconds": round(time.time() - started, 1), "saved": result.get("saved")}
        (target / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        (target / "questions.json").write_text(json.dumps(item["questions"], ensure_ascii=False, indent=1), encoding="utf-8")
        with (target / "records.jsonl").open("w", encoding="utf-8") as handle:
            for record in item["records"]:
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        # 壊れたファイルと JWW は唯一の正を作らない（truth が無い）。図は 0 で、問い（I5）だけが残る
        pages = ((result or {}).get("truth") or {}).get("pages") or []
        figures = [{"page": p["page"], "number": f["number"], "kind": f["kind"], "title": f["title"],
                    "state": f["state"], "scale_on_page": f["scale_on_page"], "basis": f["basis"]}
                   for p in pages for f in p.get("figures", [])]
        (target / "figures.json").write_text(json.dumps(figures, ensure_ascii=False, indent=1), encoding="utf-8")
        rows.append({"label": label, **{k: v for k, v in summary.items() if k != "scales"}})
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
