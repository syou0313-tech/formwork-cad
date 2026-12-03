"""原図一棟を受付から社内向け・提出用帳票の発行判定まで流す。"""

import argparse
import sys
from pathlib import Path

from src.services.harness_v2 import gates, pipeline, pipeline_s8


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--answers", type=Path, help="問い番号で渡す人の回答または原図に対応した開発用回答")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--mock", choices=("normal", "malformed", "unknown"), default="normal")
    source.add_argument("--replay", type=Path, help="同じ原図で記録した応答の保存先")
    parser.add_argument("--stage", choices=pipeline.STAGES, help="重い処理の鍵を取って一段だけ実行する時に指定")
    args = parser.parse_args()
    if args.replay and args.replay.resolve() == args.out.resolve():
        parser.error("再生元と出力先は分けてください")
    args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.stage:
        from src.services.harness_v2.pipeline_s11 import measure_stage
        from src.services.harness_v2.pipeline_stream import stage_io

        with stage_io():
            measured = measure_stage(args.stage, args.pdf, args.out, answers=args.answers,
                                     mock=args.mock, replay=args.replay)
        pipeline.save_json(pipeline_s8.step_path(args.out, args.stage), measured)
        print(args.stage, measured["門"], measured["決まった"], measured["全部"], flush=True)
        return pipeline_s8.GATE_STOP if measured["門"] == gates.STOP else 0

    command = [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]]
    return pipeline_s8.run_building(command, args.out, Path.home() / ".claude/autorun/heavy-yield.sh",
                                   stages=pipeline.STAGES)


if __name__ == "__main__":
    sys.exit(main())
