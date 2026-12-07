"""原図から一棟を帳票まで流し、門ごとの結果を保存する。"""

import argparse
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from src.services.harness_v2 import gates, pipeline, pipeline_s8, pipeline_s11
from src.services.harness_v2.pipeline_stream import stage_io


def _printable(measure):
    keys = ("試行", "段の記録に入った答え", "送信できない")
    return {
        **{k: v for k, v in measure.items() if k != "内訳"},
        **{
            key: {qid: v[key] for qid, v in measure["内訳"].items() if v[key]}
            for key in keys
        },
    }


def _stage_status(measure):
    if measure["門"] == gates.STOP:
        return 1
    missing = {kind: counts["形が通った答え"] - counts["段の記録に入った答え"]
               for kind, counts in measure["内訳"].items()
               if counts["段の記録に入った答え"] < counts["形が通った答え"]}
    if missing:
        print("受領した答えの行き先が不足", json.dumps(missing, ensure_ascii=False), flush=True)
        return 2
    return 0


def _step(args):
    submitted = pipeline.read_json(args.answers) if args.answers else {}
    if not args.live and args.intake == Path("-") and isinstance(submitted, dict) and "原本の指紋" in submitted:
        with stage_io():
            measure = pipeline_s11.measure_stage(args.stage, args.pdf, args.out, answers=args.answers,
                                                 mock=args.mock, replay=args.replay, model=args.model,
                                                 output_tokens=args.output_tokens)
        pipeline.save_json(pipeline_s8.step_path(args.out, args.stage), measure)
        print(args.stage, measure["門"], measure["決まった"], measure["全部"], flush=True)
        return _stage_status(measure)
    if not isinstance(submitted, dict) or any(
        not isinstance(a, dict) for a in submitted.values()
    ):
        raise ValueError("人の答えは問いの番号と答えの欄を持つ辞書で指定してください")
    options = {
        "answers": submitted,
        "replay": args.replay,
        "mock": args.mock,
        "output_tokens": args.output_tokens,
        "model": args.model,
    }
    if args.live:
        from src.config import settings
        from src.services.harness_v2.provider import HarnessAnthropicService
        from src.services.harness_v2.attempt_journal import AttemptJournal
        from src.services.harness_v2.pipeline_ai import PipelineAI

        settings.ANTHROPIC_MODEL_FLASH = args.model
        settings.ANTHROPIC_MAX_OUTPUT_TOKENS = args.output_tokens
        service = HarnessAnthropicService()
        if not service.is_ready:
            raise ValueError("提供元から答えを取る設定がありません")
        budget = args.out / "費用台帳.json"

        def checkpoint(state):
            pipeline.save_json(budget, state)

        journal = AttemptJournal(args.out / "途中の試行.sqlite3")
        ledger = PipelineAI.spend_ledger(args.cap_usd, checkpoint=checkpoint, journal=journal)
        service.spend = ledger
        state = journal.load()
        if state is None and budget.exists():
            state = pipeline.read_json(budget)
        if state is not None:
            ledger.restore(state)

        async def send(question, attempt, image, system, user, **kwargs):
            return await service.analyze_with_prompt(image, system, user, question_type=question.base, **kwargs)

        options.update(transport=send, ledger=ledger)
    try:
        with stage_io():
            measure = pipeline.run_stage(
                args.stage, args.pdf, None if args.intake == Path("-") else args.intake,
                args.out, **options,
            )
        if args.stage == "S11":
            measure["帳票の検証"] = pipeline_s11.inspect_reports(args.out, measure)
            pipeline.save_json(args.out / "S11-測定.json", measure)
    finally:
        if args.live:
            ledger.persist()
    print(json.dumps(_printable(measure), ensure_ascii=False), flush=True)
    status = _stage_status(measure)
    if args.stage == "S11" and status == 0:
        _write_rerun_source(args)
    return status


def _write_rerun_source(args):
    """最後の段まで流れた出力先に、画面の流し直しの元（代役なら使えない理由）を書く。

    画面の流し直し自身（再生元がこの出力先の凍らせた答え）の時は、使っている再生元を作り直さない。
    """
    import hashlib

    from src.services.harness_v2 import rerun_source

    if args.replay and args.replay.resolve() == rerun_source.replay_dir(args.out).resolve():
        return
    with args.pdf.open("rb") as stream:
        fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
    body = rerun_source.write_descriptor(args.out, fingerprint)
    print("流し直しの元", json.dumps(body, ensure_ascii=False), flush=True)


def main(argv=None, *, single_stage=None):
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument(
        "intake", type=Path, help="受付の保存先。原図から受付を流す時は -"
    )
    parser.add_argument("out", type=Path)
    parser.add_argument("--answers", type=Path)
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--mock", choices=("normal", "malformed", "unknown"), default="normal"
    )
    source.add_argument("--replay", type=Path)
    source.add_argument("--live", action="store_true")
    parser.add_argument("--cap-usd", type=Decimal)
    parser.add_argument("--model", default=pipeline.MODEL)
    parser.add_argument("--output-tokens", type=int, default=pipeline.OUTPUT_TOKENS)
    parser.add_argument(
        "--yield-script",
        type=Path,
        default=Path.home() / ".claude/autorun/heavy-yield.sh",
    )
    if single_stage is None:
        parser.add_argument("--stage", choices=pipeline.STAGES, help="この段だけを実行する")
    else:
        parser.set_defaults(stage=single_stage)
    args = parser.parse_args(argv)
    if args.output_tokens <= 0:
        parser.error("出力トークンの上限には正の整数を指定してください")
    if args.live and (
        args.cap_usd is None or not args.cap_usd.is_finite() or args.cap_usd <= 0
    ):
        parser.error("実際に送る場合は正の --cap-usd が必要です")
    if args.intake != Path("-") and args.out.resolve() == args.intake.parent.resolve():
        parser.error("受付の保存場所と出力先は分けてください")
    if args.replay and args.out.resolve() == args.replay.resolve():
        parser.error("再生する答えの保存場所と出力先は分けてください")
    args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.stage:
        return _step(args)

    stages = []
    measurements = []
    for stage in pipeline.STAGES:
        command = [
            "bash",
            str(args.yield_script),
            sys.executable,
            str(Path(__file__).resolve()),
            *argv,
            "--stage",
            stage,
        ]
        # A failed retry can leave an older measurement in either path.
        paths = (pipeline_s8.step_path(args.out, stage), args.out / f"{stage}-測定.json")
        previous = {path: path.stat().st_ctime_ns for path in paths if path.exists()}
        result = subprocess.run(command, check=False)
        for path in paths:
            if path.exists() and path.stat().st_ctime_ns != previous.get(path):
                measurements.append(pipeline.read_json(path))
                break
        if result.returncode:
            pipeline.save_json(
                args.out / "通し.json",
                {
                    "流れた段": stages,
                    "止まった段": stage,
                    "終了値": result.returncode,
                    "段ごとの測定": measurements,
                },
            )
            return result.returncode
        stages.append(stage)
    pipeline.save_json(
        args.out / "通し.json",
        {
            "流れた段": stages,
            "止まった段": None,
            "終了値": 0,
            "段ごとの測定": measurements,
        },
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
