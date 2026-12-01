"""原図から一棟を部材の形まで流し、門ごとの結果を保存する。"""

import argparse
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from src.services.harness_v2 import gates, pipeline


def _printable(measure):
    keys = ("試行", "段の記録に入った答え", "送信できない")
    return {
        **{k: v for k, v in measure.items() if k != "内訳"},
        **{
            key: {qid: v[key] for qid, v in measure["内訳"].items() if v[key]}
            for key in keys
        },
    }


def _step(args):
    submitted = pipeline.read_json(args.answers) if args.answers else {}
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
        from src.services.anthropic_service import AnthropicService
        from src.services.harness_v2.pipeline_ai import PipelineAI

        settings.ANTHROPIC_MODEL_FLASH = args.model
        settings.ANTHROPIC_MAX_OUTPUT_TOKENS = args.output_tokens
        service = AnthropicService()
        if not service.is_ready:
            raise ValueError("提供元から答えを取る設定がありません")
        budget = args.out / "費用台帳.json"

        def checkpoint(state):
            pipeline.save_json(budget, state)

        ledger = PipelineAI.spend_ledger(args.cap_usd, checkpoint=checkpoint)
        service.spend = ledger
        if budget.exists():
            state = pipeline.read_json(budget)
            ledger.spent = Decimal(state["実額の米ドル"])
            ledger.uncertain = Decimal(state["実額不明分の予約額"]) + Decimal(
                state["予約中の米ドル"]
            )
            ledger.failures_in_row = state["続けての失敗"]
            ledger.stopped = state["止めた理由"]

        async def send(question, attempt, image, system, user, **kwargs):
            return await service.analyze_with_prompt(image, system, user, **kwargs)

        options.update(transport=send, ledger=ledger)
    try:
        measure = pipeline.run_stage(
            args.stage,
            args.pdf,
            None if args.intake == Path("-") else args.intake,
            args.out,
            **options,
        )
    finally:
        if args.live:
            checkpoint({**ledger.summary(), "続けての失敗": ledger.failures_in_row})
    print(json.dumps(_printable(measure), ensure_ascii=False), flush=True)
    return int(measure["門"] == gates.STOP)


def main():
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
    parser.add_argument("--stage", choices=pipeline.STAGES, help="この段だけを実行する")
    args = parser.parse_args()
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
            *sys.argv[1:],
            "--stage",
            stage,
        ]
        result = subprocess.run(command, check=False)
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
        measurements.append(pipeline.read_json(args.out / f"{stage}-測定.json"))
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
