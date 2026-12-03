"""開発用の回答だけで実図面一棟を流す。段の処理と実寸の検算は既存の入口を使う。"""

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Lock
from unittest.mock import patch

from src.services.harness_v2 import gates, pipeline
from src.services.harness_v2.pipeline_ai import MockAnswers
from src.services.harness_v2.mock_answers_text import DrawingTextAnswers

DEVELOPMENT = "開発用の代役・翔さんは未確認"
STAGES = pipeline.STAGES


class AnswerMock(MockAnswers):
    def __init__(self, roles):
        super().__init__()
        self.roles = roles

    async def __call__(self, q, attempt, image, system, user, **kwargs):
        answer = self.roles.get(q.number) if q.qid == "Q2" else None
        if answer is None:
            return await super().__call__(q, attempt, image, system, user, **kwargs)
        return {
            "success": True,
            "raw_response": json.dumps(answer, ensure_ascii=False),
            **answer,
        }


@contextmanager
def count_conditions(stage, counts):
    """段の判断を変えず、照会が起きなかった時にも分母を残す。"""
    lock = Lock()

    def add(deltas):
        with lock:
            counts.update(deltas)

    with ExitStack() as contexts:
        if stage == "S2":
            notes = pipeline.s2.notes
            read = notes.read_legend
            ask = notes._ask

            def measure_legend(samples, observations, *args, **kwargs):
                add(
                    {
                        "Q15 凡例の見本": len(samples),
                        "Q15 観測した線": len(observations),
                    }
                )
                return read(samples, observations, *args, **kwargs)

            def measure_note(qid, source, *args, **kwargs):
                if qid == "Q15":
                    reason = source.get("理由") or (
                        "凡例に無い線"
                        if source["種類"] not in source["凡例"]
                        else "リストで裏づけられない梁の符号"
                    )
                    add({f"Q15 {reason}": 1})
                return ask(qid, source, *args, **kwargs)

            contexts.enter_context(patch.object(notes, "read_legend", measure_legend))
            contexts.enter_context(patch.object(notes, "_ask", measure_note))
        if stage == "S4":
            match = pipeline.s4.match_symbol
            ask = pipeline.s4.ask_q7

            def measure_match(mark, *args, **kwargs):
                choices, reason = match(mark, *args, **kwargs)
                if mark["種類"] in pipeline.s4.BEAMS:
                    add({f"Q7 照合後の候補が {len(choices)} 組": 1})
                return choices, reason

            def measure_q7(*args, **kwargs):
                add({"Q7 判断役への入口": 1})
                return ask(*args, **kwargs)

            contexts.enter_context(
                patch.object(pipeline.s4, "match_symbol", measure_match)
            )
            contexts.enter_context(patch.object(pipeline.s4, "ask_q7", measure_q7))
        if stage == "S5":
            group = pipeline.s5._group_supports

            def measure_support(drafts, beams, answers, judge, **options):
                deltas = Counter({"Q8 支え候補": len(drafts)})
                for draft in drafts:
                    if draft["種類"]:
                        deltas["Q8 種類を図とリストで判定できた候補"] += 1
                    elif len(draft["交点"]) != 1:
                        deltas["Q8 交点が 1 つに決まらない候補"] += 1
                    elif f"Q-{draft['番号']}" in answers:
                        deltas["Q8 人の回答がある候補"] += 1
                    else:
                        deltas["Q8 種類未定で交点が 1 つの候補"] += 1
                add(deltas)
                return group(drafts, beams, answers, judge, **options)

            contexts.enter_context(
                patch.object(pipeline.s5, "_group_supports", measure_support)
            )
        yield


def _run_one(args):
    fixture = pipeline.read_json(args.answers) if args.answers else {}
    if (
        fixture
        and hashlib.sha256(args.pdf.read_bytes()).hexdigest() != fixture["原本の指紋"]
    ):
        raise ValueError("開発用の回答と原本の指紋が一致しません")
    human = {
        number: row["答え"]
        for number, row in fixture.get("人への問い", {}).items()
        if row["答え"]
    }
    roles = {
        number: row["答え"] for number, row in fixture.get("AI への問い", {}).items()
    }
    conditions = Counter()
    with count_conditions(args.stage, conditions):
        measured = pipeline.run_stage(
            args.stage,
            args.pdf,
            None if args.from_pdf else args.intake,
            args.out,
            answers=human,
            transport=DrawingTextAnswers(AnswerMock(roles)) if args.stage == "S3" else AnswerMock(roles),
        )
    if args.stage in {"S2", "S4", "S5"}:
        pipeline.save_json(args.out / f"{args.stage}-照会条件.json", conditions)
    print(
        args.stage, measured["門"], measured["決まった"], measured["全部"], flush=True
    )
    return int(measured["門"] == gates.STOP)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("intake", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--answers", type=Path)
    span = parser.add_mutually_exclusive_group()
    span.add_argument("--stage", choices=STAGES, help="この段だけを実行する")
    span.add_argument("--through", choices=STAGES, default=STAGES[-1], help="受付からこの段まで実行する")
    parser.add_argument("--from-pdf", action="store_true", help="受付の写しを使わず原図から取り出す")
    args = parser.parse_args()
    if args.out.resolve() == args.intake.resolve().parent:
        parser.error("受付と出力は別の場所に置いてください")
    args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.stage:
        return _run_one(args)
    base_command = [sys.executable, str(Path(__file__).resolve()), str(args.pdf), str(args.intake), str(args.out)]
    if args.answers:
        base_command.extend(["--answers", str(args.answers)])
    if args.from_pdf:
        base_command.append("--from-pdf")
    measurements = []
    for stage in STAGES[:STAGES.index(args.through) + 1]:
        result = subprocess.run(
            [
                "bash",
                str(Path.home() / ".claude/autorun/heavy-yield.sh"),
                *base_command,
                "--stage",
                stage,
            ],
            check=False,
        )
        if result.returncode:
            break
        measurements.append(pipeline.read_json(args.out / f"{stage}-測定.json"))
    pipeline.save_json(
        args.out / "通し.json",
        {
            "段ごとの測定": measurements,
            "止まった段": stage if result.returncode else None,
            "終了値": result.returncode,
        },
    )
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
