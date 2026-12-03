"""Run and measure one drawing through the matching stage."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections import Counter

from . import pipeline
from .mock_answers_text import DrawingTextAnswers
from .pipeline_ai import MockAnswers
from .question_payload import QUESTION_IDS

STAGES = pipeline.STAGES[: pipeline.STAGES.index("S8") + 1]
GATE_STOP = 3
OPEN_STATES = {"開いている", "直す待ち", "人の確認待ち"}


def _read_answers(path, pdf):
    if path is None:
        return {}, {}
    document = pipeline.read_json(path)
    if not isinstance(document, dict):
        raise ValueError("回答は問い番号と答えの欄を持つ辞書で指定してください")
    if "原本の指紋" not in document:
        if any(not isinstance(value, dict) for value in document.values()):
            raise ValueError("各回答に答えの欄を指定してください")
        return document, {}
    with pdf.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != document["原本の指紋"]:
            raise ValueError("開発用の回答と原図の指紋が一致しません")
    human = {
        number: row["答え"]
        for number, row in document.get("人への問い", {}).items()
        if row["答え"]
    }
    roles = {
        number: row["答え"] for number, row in document.get("AI への問い", {}).items()
    }
    return human, roles


def _bind_provider(out, mock, replay, roles):
    # The existing pipeline stores custom transports under one source name.
    # Keep a different mock or different role fixture out of that receipt cache.
    if replay is None:
        role_bytes = json.dumps(roles, ensure_ascii=False, sort_keys=True).encode()
        source = {"代役": mock, "頁の役目の答えの指紋": hashlib.sha256(role_bytes).hexdigest()}
    else:
        source = {"再生元": str(replay.resolve())}
    path = out / "S8-答える相手.json"
    if path.exists():
        if pipeline.read_json(path) != source:
            raise ValueError("答える相手か開発用の役目を変える時は出力先を分けてください")
    elif (out / "S0.json").exists():
        raise ValueError("別の道具で保存した受付とは出力先を分けてください")
    else:
        pipeline.save_json(path, source)


def measure_stage(stage, pdf, out, *, answers=None, mock="normal", replay=None, **options):
    """Count actual stand-in invocations independently from persisted trial history."""
    human, roles = _read_answers(answers, pdf)
    _bind_provider(out, mock, replay, roles)
    calls = Counter()
    cropped_calls = Counter()
    fallback = MockAnswers(mock)
    if mock == "normal":
        fallback = DrawingTextAnswers(fallback)

    async def transport(question, attempt, image, system, user, **kwargs):
        calls[question.qid] += 1
        if image:
            cropped_calls[question.qid] += 1
        role = roles.get(question.number) if question.qid == "Q2" and mock == "normal" else None
        if role is not None:
            return {"success": True, "raw_response": json.dumps(role, ensure_ascii=False), **role}
        return await fallback(question, attempt, image, system, user, **kwargs)

    result = pipeline.run_stage(
        stage, pdf, None, out, answers=human, replay=replay,
        transport=None if replay else transport, **options,
    )
    saved = pipeline.read_json(out / f"{stage}.json")
    questions = {
        row["番号"]: row.get("状態", "開いている") for row in saved["questions"]
    }
    return {
        **result,
        "代役への呼び出し": {
            kind: calls[kind] for kind in sorted(QUESTION_IDS, key=lambda q: int(q[1:]))
        },
        "原図を切り出した呼び出し": dict(sorted(cropped_calls.items())),
        "人への問いの状態": questions,
        "未対応の人への問い": sum(state in OPEN_STATES for state in questions.values()),
        "上流がずれる原因": saved.get("gate", {}).get("上流がずれる原因", []),
    }


def open_question_count(measurements):
    states = {}
    for row in measurements:
        states.update(row.get("人への問いの状態", {}))
    return sum(state in OPEN_STATES for state in states.values())


def step_path(out, stage):
    return out / f"{stage}-通し照会.json"


def run_building(command, out, yield_script, *, stages=STAGES):
    """Give up the heavy-work slot between stages and keep measurements at a stopped gate."""
    summary = {"流れた段": [], "止まった段": None, "終了値": None, "段ごとの測定": []}
    target = out / f"{stages[-1]}-通し.json"
    pipeline.save_json(target, summary)
    for stage in stages:
        result = subprocess.run(
            ["bash", str(yield_script), *command, "--stage", stage],
            check=False,
        )
        if result.returncode in (0, GATE_STOP):
            summary["段ごとの測定"].append(pipeline.read_json(step_path(out, stage)))
            summary["未対応の人への問い（番号別）"] = open_question_count(summary["段ごとの測定"])
        if result.returncode:
            summary.update({"止まった段": stage, "終了値": result.returncode})
            pipeline.save_json(target, summary)
            return result.returncode
        summary["流れた段"].append(stage)
        pipeline.save_json(target, summary)
    summary["終了値"] = 0
    pipeline.save_json(target, summary)
    return 0
