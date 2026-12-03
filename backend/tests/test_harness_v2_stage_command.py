"""段を一つ指定する入口で、人の答え・代役の答え・帳票を共通の道に渡す。"""

import json
import runpy
import sys
from pathlib import Path

import pytest
from reportlab.pdfgen import canvas

from src.services.harness_v2 import gates, pipeline


COMMAND = Path(__file__).resolve().parents[2] / "docs/verification/harness-v2-s3/run_stage.py"


def command(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", [str(COMMAND), *map(str, argv)])
    return runpy.run_path(str(COMMAND))["main"]()


@pytest.mark.parametrize("stage", pipeline.STAGES[7:])
def test_later_stage_number_forwards_answers_and_provider_and_reports_gate(tmp_path, monkeypatch, stage):
    calls = []
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"Q-input": {"文字": "原図の字"}}))
    out = tmp_path / "result"
    pdf = tmp_path / "fixture.pdf"

    def measure(actual_stage, original, intake, destination, **kwargs):
        calls.append((actual_stage, original, intake, destination, kwargs))
        return {"段": stage, "門": gates.STOP, "内訳": {}, "計算と帳票の測定": {
            "帳票のファイル": {}, "帳票の発行行": 0,
        }}

    monkeypatch.setattr(pipeline, "run_stage", measure)
    assert command(monkeypatch, stage, pdf, "-", out, "--answers", answers, "--mock", "unknown") == 1
    (actual, original, intake, destination, options), = calls
    assert (actual, original, intake, destination) == (stage, pdf, None, out)
    assert options["answers"] == {"Q-input": {"文字": "原図の字"}}
    assert options["mock"] == "unknown" and options["replay"] is None
    if stage == "S11":
        assert pipeline.read_json(out / "S11-測定.json")["帳票の検証"]["状態"] == "発行保留"


def test_individual_stage_commands_share_saved_stages_through_report(tmp_path, monkeypatch):
    pdf = tmp_path / "synthetic.pdf"
    drawing = canvas.Canvas(str(pdf))
    drawing.line(20, 50, 200, 50)
    drawing.drawString(40, 40, "S=1/100")
    drawing.showPage()
    drawing.save()
    out = tmp_path / "stages"
    for stage in pipeline.STAGES:
        assert command(monkeypatch, stage, pdf, "-", out, "--mock", "normal") == 0
        measured = pipeline.read_json(out / f"{stage}-測定.json")
        assert measured["段"] == stage
    assert measured["帳票の検証"]["状態"] == "発行確認"
    assert set(measured["帳票の検証"]["帳票"]) == {"社内向け", "提出用"}


def test_named_stage_retains_per_stage_paths_and_ai_response_alias(monkeypatch, tmp_path):
    main = runpy.run_path(str(COMMAND))["main"]
    observed = []

    def local_measure(args, **options):
        observed.append((args, options))
        return 0

    monkeypatch.setitem(main.__globals__, "measure", local_measure)
    argv = ["shapes", "test.pdf", "truth.json", "roles", str(tmp_path / "out"),
            "--foundation", "foundation", "--lists", "lists", "--symbols", "symbols",
            "--supports", "supports", "--ai-responses", "ai_calls.json"]
    assert main(argv) == 0
    (args, options), = observed
    assert (args.roles, args.supports, args.replay) == tuple(map(Path, ("roles", "supports", "ai_calls.json")))
    assert options == {"answers": None, "previous_gate": None}
