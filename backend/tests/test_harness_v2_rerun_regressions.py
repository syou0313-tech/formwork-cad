"""保存済み回答の復元と、再実行の失敗理由を合成レコードで確かめる。"""

import json
from hashlib import sha256

import pytest

from src.services.harness_v2 import rerun, rerun_source, s1_page_roles
from src.services.harness_v2.pipeline_view import STAGES
from src.services.harness_v2.view_answers import convert_view_answers

PDF = b"%PDF-1.4 synthetic-rerun-regression"
FINGERPRINT = sha256(PDF).hexdigest()


def _question(number, stage, form, choices, label):
    return {"番号": number, "段": stage, "入力の型": form, "候補": choices,
            "問いの文": label, "状態": "回答済み"}


@pytest.mark.parametrize("choice", ["どれでもない", "別の図（図名を教える）"])
def test_legacy_free_text_retains_the_choice_and_text_for_the_stage_receiver(choice):
    number = "Q-S1-synthetic-untitled"
    fields = {"選んだ": choice, "文字": "基礎伏図"}
    question = _question(number, "S1", "I3", ["図「断面」の一部", choice], "図名の確認")
    restored = rerun.answers_from_entries([{"番号": number, "入力": fields}])

    converted = convert_view_answers({"問い": [question]}, restored)
    assert converted["直せなかった答え"] == []
    assert converted["流し直す段"] == "S1"
    checked = s1_page_roles.check_answer(
        {**question, "問い": question["問いの文"]}, converted["答え"][number])
    assert checked["選んだ"] == choice
    assert checked["文字"] == fields["文字"]


def test_legacy_review_keeps_the_reason_when_preparing_the_rerun():
    number = "Q-S8-synthetic-review"
    fields = {"選んだ": "直す", "理由": "図面の寸法と異なる"}
    question = _question(number, "S8", "I6", ["直す", "このままでよい"], "図面との照合")
    restored = rerun.answers_from_entries([{"番号": number, "入力": fields}])

    converted = convert_view_answers({"問い": [question]}, restored)
    assert converted["直せなかった答え"] == []
    assert converted["流し直す段"] == "S8"
    assert converted["答え"][number] == fields


def test_restoring_legacy_fields_does_not_accept_unsupported_free_text():
    number = "Q-S5-synthetic-kind"
    fields = {"選んだ": "どれでもない", "文字": "壁柱"}
    question = _question(number, "S5", "I3", ["柱", "どれでもない"], "この四角は何ですか")
    restored = rerun.answers_from_entries([{"番号": number, "入力": fields}])

    converted = convert_view_answers({"問い": [question]}, restored)
    assert converted["答え"] == {}
    assert converted["流し直す段"] is None
    assert "候補" in converted["直せなかった答え"][0]["理由"]


def test_legacy_single_fields_and_accepted_answers_keep_their_existing_behavior():
    entries = [
        {"番号": "number", "入力": {"文字": "100"}},
        {"番号": "choice", "入力": {"選んだ": "柱", "文字": None}},
        {"番号": "accepted", "入力": {"選んだ": "直す", "理由": "照合済み"},
         "流し直し": {"結果": rerun.ACCEPTED}},
    ]
    assert rerun.answers_from_entries(entries) == {"number": "100", "choice": "柱"}


def _run(folder):
    folder.mkdir(parents=True)
    for stage in STAGES:
        (folder / f"{stage}.json").write_text(json.dumps({
            "原本の指紋": FINGERPRINT, "答える相手": "指定の提供元",
            "質問の記録": [], "records": [], "questions": [],
        }, ensure_ascii=False), encoding="utf-8")
    return folder


def test_attach_failure_keeps_server_paths_out_of_the_screen_reason(tmp_path):
    out = _run(tmp_path / "run")
    blocked = tmp_path / "private-server-storage"
    blocked.write_text("not a directory", encoding="utf-8")
    result = rerun_source.attach(
        {"pilot": {}, rerun.SOURCE_KEY: {"通しの出力先": "/old"}},
        out, FINGERPRINT, replay=blocked / "replay")

    assert rerun.SOURCE_KEY not in result
    assert result["pilot"] == {}
    assert str(blocked) not in result[rerun.SOURCE_SKIPPED]
    assert "FileExistsError" in result[rerun.SOURCE_SKIPPED]


def test_rerun_failure_keeps_server_paths_out_of_the_screen_reason(tmp_path):
    out = _run(tmp_path / "run")
    replay = _run(tmp_path / "replay")
    missing = tmp_path / "private-server-storage" / "missing-answers.json"
    source = {"通しの出力先": str(out), "再生元": str(replay),
              "今までの人の答え": str(missing)}

    def never_run(*args, **kwargs):
        raise AssertionError("An unreadable answer file must stop before executing stages")

    outcome = rerun.execute(
        {"版": 1, "問い": []}, {}, source, PDF, FINGERPRINT, loop=never_run)
    assert outcome["状態"] == rerun.FAILED
    assert outcome["view_summary"] is None
    assert str(missing) not in outcome["理由"]
    assert "FileNotFoundError" in outcome["理由"]
