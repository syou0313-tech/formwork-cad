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

from src.services.harness_v2 import gates, pipeline, pipeline_ai, s6_stage
from src.services.harness_v2.pipeline_ai import MockAnswers

DEVELOPMENT = "開発用の代役・翔さんは未確認"
NATIVE_SHAPES = "S6" in pipeline.STAGES
STAGES = pipeline.STAGES if NATIVE_SHAPES else (*pipeline.STAGES, "S6")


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


def with_boundaries(original, boundaries):
    """題なしの一括選択では示せない範囲を、既存の境目を指す入力に渡す。"""

    def split_page(page, row, name, tag, db):
        split = original(page, row, name, tag, db)
        for source in list(split["questions"]):
            boundary = boundaries.get(source["番号"])
            if boundary is None:
                continue
            target = set(boundary["差し替える図"])
            matched = [
                figure for figure in split["figures"] if figure.get("s0") in target
            ]
            if len(matched) != 1 or len(target) != 1:
                raise ValueError("指した範囲に対応する元の図が一致しません")
            number = boundary["問い"]
            question = pipeline.s1.question(
                number,
                "図の分け方",
                f"p{page['page']}",
                "主伏図の境目を示してください",
                f"元の問い {source['番号']} のうち、原図で切り分けた主伏図を再検算する",
                candidates=["分かれている（境目を示す）"],
                stops="この図",
                form="I2",
            )
            question["頁"] = page["page"]
            matched[0].update(
                {
                    "答え待ち": number,
                    "読む": False,
                    "図名": boundary["図名"],
                    "図名の出どころ": DEVELOPMENT,
                    "役目": boundary["役目"],
                    "役目の出どころ": DEVELOPMENT,
                }
            )
            split["questions"].append(question)
        return split

    return split_page


def _roles_with_boundaries(args, original, boundaries):
    def run(*values, **options):
        if boundaries and options.get("raw_pages") is None:
            options["raw_pages"] = pipeline._raw_pages(
                options["s0_truth"],
                args.pdf.read_bytes(),
                sorted({boundary["頁"] for boundary in boundaries.values()}),
            )
        with patch.object(
            pipeline.s1,
            "split_figures",
            with_boundaries(pipeline.s1.split_figures, boundaries),
        ):
            return original(*values, **options, who=DEVELOPMENT)

    return run


def _run_shapes(stage, truth, content, intake, before, ai, answers, previous_gate):
    """部材の形が通しの入口に入る前の版でも、同じ段を呼ぶ。"""
    port = ai.for_stage(stage)
    prior = list(
        {r["番号"]: r for name in STAGES[:-1] for r in before[name]["records"]}.values()
    )
    result = s6_stage.run_stage(
        truth,
        *(before[name] for name in STAGES[1:-1]),
        pipeline._raw_pages(truth, content),
        meanings=before["S3"]["意味の辞書"],
        judge=port,
        reviewer=port,
        answers=answers,
        previous_gate=previous_gate,
        prior_records=prior,
    )
    for key, index in (("決まった", 0), ("全部", 1)):
        result["gate"][key] = sum(
            result["gate"][name][index] for name in s6_stage.METRICS
        )
    return result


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

            def measure_support(drafts, beams, answers, judge):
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
                return group(drafts, beams, answers, judge)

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
    boundaries = fixture.get("図の切り直し", {})
    conditions = Counter()
    with ExitStack() as contexts:
        if args.stage == "S1":
            contexts.enter_context(
                patch.object(
                    pipeline.s1,
                    "run_pages",
                    _roles_with_boundaries(args, pipeline.s1.run_pages, boundaries),
                )
            )
        if args.stage == "S6" and not NATIVE_SHAPES:
            contexts.enter_context(patch.object(pipeline, "STAGES", STAGES))
            contexts.enter_context(patch.object(pipeline, "_execute", _run_shapes))
            contexts.enter_context(
                patch.dict(pipeline_ai.STAGE_NAMES, {"S6": "部材の形"})
            )
            contexts.enter_context(patch.dict(pipeline_ai.REVIEW_STEPS, {"S6": "6-門"}))
            contexts.enter_context(
                patch.dict(pipeline_ai.NATIVE_TYPES, {"S6": {"Q9", "Q12", "Q14"}})
            )
        contexts.enter_context(count_conditions(args.stage, conditions))
        measured = pipeline.run_stage(
            args.stage,
            args.pdf,
            args.intake,
            args.out,
            answers=human,
            transport=AnswerMock(roles),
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
    parser.add_argument("--stage", choices=STAGES, help="この段だけを実行する")
    args = parser.parse_args()
    if args.out.resolve() == args.intake.resolve().parent:
        parser.error("受付と出力は別の場所に置いてください")
    args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.stage:
        return _run_one(args)
    measurements = []
    for stage in STAGES:
        result = subprocess.run(
            [
                "bash",
                str(Path.home() / ".claude/autorun/heavy-yield.sh"),
                sys.executable,
                str(Path(__file__).resolve()),
                *sys.argv[1:],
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
