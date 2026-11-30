"""読取のハーネス v2 の S1 を図面に流し、頁ごとの役目と階・人に回る頁を出す（板 T-V2-S1 の (3)・AI なし）。

使い方（使い捨ての容器の中・網なし）:
  python3 run_s1.py <出力の置き場> <名札>=<PDF>=<S0 の唯一の正 .json.gz> [...]
  python3 run_s1.py --ai <出力の置き場> ...   # Q2（判断する役）・Q12（審査役）を実際の AI で呼ぶ（隔離の容器・網あり・
                                             #   キーは env-file・実額は <名札>/ai_calls.json。続けて 2 回失敗で止める）
  --replay <前の出力の置き場>                # 前の --ai の流しの <名札>/ai_calls.json の Q2 の答えを頁ごとに再生する（AI を呼ばない・
                                             #   費用 0。確かめの直しの効きを測る。Q12 は表が変わるので再生しない）
  --min-ratio 0.95 --max-open 20             # 出口の門の割合の下限と件数の上限（既定は s1.EXIT_MIN_RATIO・EXIT_MAX_OPEN）
  --synonyms <前の出力の置き場>/<名札>/synonyms.json   # 前の流しで育った辞書（AI の候補・人が確かめた確定）を置き場の
                                             #   辞書に重ねて使う（監査 T-V2-S1-A 9）
  --answers <答えの JSON>                     # 人の答え {名札: {問いの番号: {選んだ, 文字, 指した, 理由}}}（D59・inputs.json の型）。
                                             # 答えで S1 を流し直す。確かめの通らない答えは何も変えず summary.json の answers に理由つき
  --who <答えた人>                           # 答えた人の名前（既定「人」）
  python3 run_s1.py --confirm <synonyms.json> <図名の言い回し> <役目> [<確かめた人>]   # 人の答えを育った辞書に書き戻す
頁の大きさと読まない頁（画像だけ）は S0 の唯一の正から取る。出力: <置き場>/<名札>/summary.json・pages.json・
questions.json・records.jsonl・synonyms.json（育った辞書）・
no_scale_removed.json（1-3b で縮尺不要を外した図・理由つき）。正解（期待値）は読まない。--ai が無ければ Q2・Q12 は呼ばない。
"""
import gzip
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/app")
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
    if use_ai and replay:
        print(json.dumps({"error": "--ai と --replay は一緒に使わない"}, ensure_ascii=False), flush=True)
        return 2
    if use_ai:
        from src.services.anthropic_service import AnthropicService
        service = AnthropicService()
        ledger = ai_roles.AiLedger()   # 流し全体で 1 つ（続けての失敗と実額の上限は案件をまたいで数える）
        service.spend = ledger
        if not service.is_ready:
            print(json.dumps({"error": "AI のキーが無い"}, ensure_ascii=False), flush=True)
            return 2
    out = Path(args[0])
    for item in args[1:]:
        label, pdf, truth_path = item.split("=", 2)
        started = time.time()
        truth = json.loads(gzip.decompress(Path(truth_path).read_bytes()))
        sha = truth["source_sha256"]
        sizes = {p["page"]: tuple(p["size_pt"]) for p in truth["pages"]}
        skip = [p["page"] for p in truth["pages"] if p.get("unread") or p.get("error")]
        words = document_words(Path(pdf).read_bytes(), len(truth["pages"]))
        words = {p: words.get(p, []) for p in sizes}
        judge = reviewer = None
        first_call = 0
        if use_ai:
            pdf_bytes = Path(pdf).read_bytes()
            first_call = len(ledger.calls)
            render = lambda page, data=pdf_bytes: ai_roles.render_pdf_page(data, sizes[page])(page)  # noqa: E731
            judge = ai_roles.make_judge(service, ledger, render, sizes)
            reviewer = ai_roles.make_reviewer(service, ledger)
        elif replay:
            calls = json.loads((replay / label / "ai_calls.json").read_text(encoding="utf-8"))
            # 型・頁・試行ごと（前の版の台帳は Q2 の 1 回目だけ。問い直し・読み直しの答えが無ければ「不明」＝人へ）
            answers = {(c["型"], int(c["頁"]), int(c.get("試行") or 1)): c["答え"] for c in calls
                       if c.get("型") in ("Q2", "Q11") and c.get("頁") is not None and c.get("成功")}
            judge = lambda request, answers=answers: answers.get(  # noqa: E731
                (request.get("型", "Q2"), int(request["頁"]), int(request.get("試行") or 1))) or {
                "役目": "不明", "図名の文字": "", "根拠": "再生する答えが無い"}
        synonyms = s1.merge_synonyms(s1.load_synonyms(), s1.load_synonyms(learned)) if learned else None
        result = s1.run_pages(Path(pdf).name, sha, words, sizes, skip_pages=skip, judge=judge, reviewer=reviewer, synonyms=synonyms,
                              s0_numbers={p: f"S0-{sha[:12]}-p{p}-kind" for p in sizes}, s0_truth=truth,
                              answers=human.get(label), who=who, **limits)
        target = out / label
        target.mkdir(parents=True, exist_ok=True)
        summary = {**result["summary"], "seconds": round(time.time() - started, 1), "s0_truth": Path(truth_path).name}
        if learned:
            summary["synonyms_from"] = str(learned)
        if replay:
            summary["replay"] = str(replay / label / "ai_calls.json")
        if use_ai:
            calls = ledger.calls[first_call:]
            spent = sum(float(c["米ドル"]) for c in calls if c.get("米ドル") is not None)
            summary["ai"] = {"model": service.model_pro_name, "calls": len(calls),
                             "ok": sum(1 for c in calls if c["成功"]), "usd": round(spent, 4),
                             "usd_unknown": sum(1 for c in calls if not c.get("呼ばなかった") and c.get("米ドル") is None),
                             "stopped": ledger.stopped}
        (target / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        (target / "pages.json").write_text(json.dumps(result["pages"], ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        (target / "questions.json").write_text(json.dumps(result["questions"], ensure_ascii=False, indent=1), encoding="utf-8")
        (target / "no_scale_removed.json").write_text(json.dumps(result["no_scale_removed"], ensure_ascii=False, indent=1,
                                                                 default=str), encoding="utf-8")   # 1-3b の出口
        s1.save_synonyms(result["synonyms"], target / "synonyms.json")
        if use_ai:
            (target / "ai_calls.json").write_text(json.dumps(ledger.calls[first_call:], ensure_ascii=False, indent=1,
                                                             default=str), encoding="utf-8")
        with (target / "records.jsonl").open("w", encoding="utf-8") as handle:
            for record in result["records"]:
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        print(json.dumps({"label": label, **summary}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
