"""読取のハーネス v2 の S0 を図面に流し、図ごとの縮尺と決まらなかった図の数を出す（板 T-V2-S0 の (3)・AI なし）。

使い方（使い捨ての容器の中・網なし）:
  python3 run_s0.py [--mock normal | --replay <親ディレクトリ>] [--answers <JSON>] [--split 図の検出] [--synonyms <育った辞書>] <出力の置き場> <名札>=<PDF> [<名札>=<PDF> ...]
出力: <置き場>/<名札>/summary.json（数）・questions.json（人への問い）・records.jsonl（D16 の記録）・
      s0-truth-*.json.gz（唯一の正）。正解（期待値）は読まない。
"""
import json
import sys
import time
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, "/app")
from src.services.harness_v2 import pipeline  # noqa: E402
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
    mock = replay = answer_file = None
    for flag in ("--mock", "--replay", "--answers"):
        if flag in args:
            i = args.index(flag)
            value = args[i + 1]
            del args[i:i + 2]
            if flag == "--mock":
                mock = value
            elif flag == "--replay":
                replay = Path(value)
            else:
                answer_file = Path(value)
    if mock and replay:
        raise ValueError("--mock と --replay は一緒に使えません")
    out = Path(args[0])
    sources = [(label, Path(path)) for label, path in (item.split("=", 1) for item in args[1:])]
    submitted = pipeline.read_json(answer_file) if answer_file else {}
    replace = any(response.get("差し替え") for group in submitted.values() for response in group.values())
    transfers = []
    page_answers = []
    if replace:
        baseline = s0.run_inputs([(path.name, path.read_bytes()) for _, path in sources], splitter=splitter, **options)
        sources, page_answers, transfers = pipeline.replace_intake_inputs(sources, baseline, submitted)
        rejected = {q["番号"]: q["受けなかった答え"] for item in baseline["items"] for q in item["questions"]
                    if q.get("受けなかった答え")}
    else:
        rejected = {}
    contents = [(label, path.name, path.read_bytes()) for label, path in sources]
    # 0-1: 入力の一式を 1 度で受け付ける（同じ指紋は 1 つにまとめる・監査 T-V2-S0c-A 10）
    started = time.time()
    dirs = [out / label for label, _name, _content in contents]
    for target in dirs:
        target.mkdir(parents=True, exist_ok=True)
    connections = {}

    def roles_for(index, entry, content):
        label, name, _ = contents[index]
        provider = pipeline.stage_provider(mock, replay / label / "ai_calls.json" if replay else None,
                                           source_sha=entry["sha256"])
        if not provider:
            return {}
        sizes = pipeline.input_sizes(name, content)
        ai = stack.enter_context(pipeline.PipelineAI(provider, pipeline.page_renderer(content, sizes), sizes))
        connections[index] = ai
        port = ai.for_stage("S0")
        return {"reviewer": port, "text_reader": port}

    with ExitStack() as stack:
        ran = s0.run_inputs([(name, content) for _label, name, content in contents], out_dirs=dirs,
                            splitter=splitter, roles_for=roles_for, page_answers=page_answers, **options)

    rows = []
    manifest = []
    for index, ((label, name, content), target, item) in enumerate(zip(contents, dirs, ran["items"])):
        result = item["result"]
        for q in item["questions"]:
            if q["番号"] in rejected:
                q["受けなかった答え"] = rejected[q["番号"]]
        for owner, question, record in transfers:
            if owner == label:
                if not any(q["番号"] == question["番号"] for q in item["questions"]):
                    item["questions"].append(question)
                if not any(r.get("問いの番号") == question["番号"] for r in item["records"]):
                    item["records"].append(s0.complete_record(record)[0])
        if result is None:                         # 先の入力と同じ中身（受付でまとめた）。流さず、まとめた先を書く
            summary = {"file": name, "same_as": item["same_as"]}
        else:
            if result.get("truth"):
                local_answers = {key: ans for key, ans in submitted.get(label, {}).items() if not ans.get("差し替え")}
                if local_answers:
                    updated = pipeline._intake(result["truth"], content, None, None, local_answers, received=item)
                    item.update({"records": updated["records"], "questions": updated["questions"]})
                    result["summary"]["gate"] = updated["gate"]
                    result["saved"] = s0.save_truth(updated["truth"], target)
                if index in connections:
                    pipeline.save_stage_receipts(target, "S0", connections[index],
                                                 {**item, "gate": result["truth"]["gate"]}, result["truth"]["source_sha256"])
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
        if result and result.get("saved"):
            manifest.append({"名札": label, "原図": str(sources[index][1].resolve()),
                             "受付": str(Path(result["saved"]["path"]).resolve()),
                             "原本の指紋": result["truth"]["source_sha256"]})
        rows.append({"label": label, **{k: v for k, v in summary.items() if k != "scales"}})
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    pipeline.save_json(out / "inputs.json", manifest)
    return 0


if __name__ == "__main__":
    sys.exit(main())
