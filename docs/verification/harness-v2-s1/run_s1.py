"""読取のハーネス v2 の S1 を図面に流し、頁ごとの役目と階・人に回る頁を出す（板 T-V2-S1 の (3)・AI なし）。

使い方（使い捨ての容器の中・網なし）:
  python3 run_s1.py <出力の置き場> <名札>=<PDF>=<S0 の唯一の正 .json.gz> [...]
  python3 run_s1.py --ai <出力の置き場> ...   # Q2（判断する役）・Q12（審査役）を実際の AI で呼ぶ（隔離の容器・網あり・
                                             #   キーは env-file・実額は <名札>/ai_calls.json。続けて 2 回失敗で止める）
  --mock normal                              # 代役で判断と審査を流す（外部通信なし）。
  --replay <前の出力の置き場>                 # <名札>/ai_calls.json から、問い番号・資料・指示文が一致する答えを再生する。
  --min-ratio 0.95 --max-open 20             # 出口の門の割合の下限と件数の上限（既定は s1.EXIT_MIN_RATIO・EXIT_MAX_OPEN）
  --synonyms <前の出力の置き場>/<名札>/synonyms.json   # 前の流しで育った辞書（AI の候補・人が確かめた確定）を置き場の
                                             #   辞書に重ねて使う（監査 T-V2-S1-A 9）
  --answers <答えの JSON>                     # 人の答え {名札: {問いの番号: {選んだ, 文字, 指した, 理由}}}（D59・inputs.json の型）。
                                             # 答えで S1 を流し直す。確かめの通らない答えは何も変えず summary.json の answers に理由つき
  --who <答えた人>                           # 答えた人の名前（既定「人」）
  python3 run_s1.py --confirm <synonyms.json> <図名の言い回し> <役目> [<確かめた人>]   # 人の答えを育った辞書に書き戻す
頁の大きさと読まない頁（画像だけ）は S0 の唯一の正から取る。出力: <置き場>/<名札>/summary.json・pages.json・
questions.json・records.jsonl・synonyms.json（育った辞書）・
no_scale_removed.json（1-3b で縮尺不要を外した図・理由つき）。正解（期待値）は読まない。渡した答え方に応じて Q2・Q12・Q16 の照会を処理する。
"""
import hashlib
import json
import sys
import time
from contextlib import nullcontext
from pathlib import Path

sys.path.insert(0, "/app")
from src.services.harness_v2 import pipeline  # noqa: E402
from src.services.harness_v2 import s0_intake as s0  # noqa: E402
from src.services.harness_v2 import ai_roles  # noqa: E402
from src.services.harness_v2 import s1_page_roles as s1  # noqa: E402
from src.services.watches.drawing_words import document_words  # noqa: E402


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--confirm"]:
        path, phrase, role = Path(args[1]), args[2], args[3]
        row = s1.confirm_synonym_file(path, phrase, role, who=args[4] if len(args) > 4 else "人")
        print(json.dumps({"confirmed": row} if row else {"error": f"言い回し「{phrase}」の行が辞書に無い"}, ensure_ascii=False))
        return 0 if row else 2
    use_ai = "--ai" in args
    args = [a for a in args if a != "--ai"]
    limits = {"exit_min_ratio": s1.EXIT_MIN_RATIO, "exit_max_open": s1.EXIT_MAX_OPEN}
    for flag, key, cast in (("--min-ratio", "exit_min_ratio", float), ("--max-open", "exit_max_open", int)):
        if flag in args:
            i = args.index(flag)
            limits[key] = cast(args[i + 1])
            del args[i:i + 2]
    mock = None
    if "--mock" in args:
        i = args.index("--mock")
        mock = args[i + 1]
        del args[i:i + 2]
    replay = None
    if "--replay" in args:
        i = args.index("--replay")
        replay = Path(args[i + 1])
        del args[i:i + 2]
    learned = None
    if "--synonyms" in args:
        i = args.index("--synonyms")
        learned = Path(args[i + 1])
        del args[i:i + 2]
    human: dict[str, dict] = {}
    if "--answers" in args:
        i = args.index("--answers")
        human = json.loads(Path(args[i + 1]).read_text(encoding="utf-8"))
        del args[i:i + 2]
    who = "人"
    if "--who" in args:
        i = args.index("--who")
        who = args[i + 1]
        del args[i:i + 2]
    if sum(bool(option) for option in (use_ai, replay, mock)) > 1:
        print(json.dumps({"error": "--ai、--mock、--replay は一つだけ指定してください"}, ensure_ascii=False), flush=True)
        return 2
    if use_ai:
        from src.services.harness_v2.provider import HarnessAnthropicService
        service = HarnessAnthropicService()
        ledger = pipeline.PipelineAI.spend_ledger(ai_roles.AiLedger().cap)   # 流し全体で 1 つ（続けての失敗と実額の上限は案件をまたいで数える）
        service.spend = ledger
        if not service.is_ready:
            print(json.dumps({"error": "AI のキーが無い"}, ensure_ascii=False), flush=True)
            return 2
    out = Path(args[0])
    for item in args[1:]:
        label, pdf, truth_path = item.split("=", 2)
        started = time.time()
        truth = s0.load_truth(Path(truth_path))
        sha = truth["source_sha256"]
        sizes = {p["page"]: tuple(p["size_pt"]) for p in truth["pages"]}
        skip = [p["page"] for p in truth["pages"] if p.get("unread") or p.get("error")]
        pdf_bytes = Path(pdf).read_bytes()
        if hashlib.sha256(pdf_bytes).hexdigest() != sha:
            raise ValueError("原図と受付の指紋が一致しません")
        words = document_words(pdf_bytes, len(truth["pages"]))
        words = {p: words.get(p, []) for p in sizes}
        provider = pipeline.stage_provider(mock, replay / label / "ai_calls.json" if replay else None, source_sha=sha)
        if use_ai:
            async def provider(question, attempt, image, system, user, **options):
                return await service.analyze_with_prompt(image, system, user, question_type=question.base, **options)
        context = (pipeline.PipelineAI(provider, pipeline.page_renderer(pdf_bytes, sizes), sizes,
                                       ledger=ledger if use_ai else None)
                   if provider else nullcontext())
        synonyms = s1.merge_synonyms(s1.load_synonyms(), s1.load_synonyms(learned)) if learned else None
        submitted = human.get(label) or {}
        raw_pages = pipeline._raw_pages(truth, pdf_bytes) if any(a.get("指した") for a in submitted.values()) else None
        with context as ai:
            port = ai.for_stage("S1", previous_reviews=pipeline.review_files(S0=Path(truth_path).parent)) if ai else None
            result = s1.run_pages(Path(pdf).name, sha, words, sizes, skip_pages=skip, judge=port, reviewer=port,
                                  synonyms=synonyms, s0_numbers={p: f"S0-{sha[:12]}-p{p}-kind" for p in sizes},
                                  s0_truth=truth, raw_pages=raw_pages, answers=submitted, who=who, **limits)
        target = out / label
        target.mkdir(parents=True, exist_ok=True)
        if ai:
            pipeline.save_stage_receipts(target, "S1", ai, result, sha)
        summary = {**result["summary"], "seconds": round(time.time() - started, 1), "s0_truth": Path(truth_path).name}
        if learned:
            summary["synonyms_from"] = str(learned)
        if replay:
            summary["replay"] = str(replay / label / "ai_calls.json")
        (target / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        (target / "pages.json").write_text(json.dumps(result["pages"], ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        (target / "questions.json").write_text(json.dumps(result["questions"], ensure_ascii=False, indent=1), encoding="utf-8")
        (target / "no_scale_removed.json").write_text(json.dumps(result["no_scale_removed"], ensure_ascii=False, indent=1,
                                                                 default=str), encoding="utf-8")   # 1-3b の出口
        s1.save_synonyms(result["synonyms"], target / "synonyms.json")
        pipeline.save_json(target / "rechecked_figures.json", result.get("図の再検算") or {})
        pipeline.save_json(target / "gate.json", result["gate"])
        with (target / "records.jsonl").open("w", encoding="utf-8") as handle:
            for record in result["records"]:
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        print(json.dumps({"label": label, **summary}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
