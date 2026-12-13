"""画面の流し直し用の子プロセス。再生だけを受け付け、外部送信や代役には切り替えない。"""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from . import gates, pipeline, pipeline_s11, pipeline_view, replay_origin
from .pipeline_stream import stage_io


def measure_step(stage, pdf, intake, out, **options):
    """通しの検証用コマンドと同じ処理で一段を実行し、最終段では帳票の実物も照合する。"""
    with stage_io():
        measure = pipeline.run_stage(stage, pdf, intake, out, **options)
    if stage == "S11":
        measure["帳票の検証"] = pipeline_s11.inspect_reports(out, measure)
        pipeline.save_json(out / "S11-測定.json", measure)
    return measure


def stage_status(measure):
    if measure["門"] == gates.STOP:
        return 1
    missing = {kind: counts["形が通った答え"] - counts["段の記録に入った答え"]
               for kind, counts in measure["内訳"].items()
               if counts["段の記録に入った答え"] < counts["形が通った答え"]}
    if missing:
        print("受領した答えの行き先が不足", json.dumps(missing, ensure_ascii=False), flush=True)
        return 2
    return 0


def source_revision():
    """配布された読取処理のソースを識別する。Git の履歴や前回のまとめの版には依存しない。"""
    digest = sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(path.name.encode("utf-8") + b"\0" + sha256(path.read_bytes()).digest())
    return "harness-v2-python-sha256:" + digest.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    step = commands.add_parser("step")
    step.add_argument("pdf", type=Path)
    step.add_argument("out", type=Path)
    step.add_argument("--stage", required=True, choices=pipeline.STAGES)
    step.add_argument("--answers", required=True, type=Path)
    step.add_argument("--replay", required=True, type=Path)
    view = commands.add_parser("view")
    view.add_argument("out", type=Path)
    view.add_argument("destination", type=Path)
    args = parser.parse_args(argv)
    if args.command == "view":
        pipeline_view.make_view(args.out, args.destination, source_revision())
        return 0

    if args.replay.resolve() == args.out.resolve():
        raise ValueError("再生する答えの保存場所と出力先は分けてください")
    replay_origin.trace(args.replay, args.stage)
    answers = pipeline.read_json(args.answers)
    if not isinstance(answers, dict) or any(not isinstance(a, dict) for a in answers.values()):
        raise ValueError("人の答えは問いの番号と答えの欄を持つ辞書で指定してください")
    measure = measure_step(args.stage, args.pdf, None, args.out, answers=answers, replay=args.replay)
    return stage_status(measure)


if __name__ == "__main__":
    raise SystemExit(main())
