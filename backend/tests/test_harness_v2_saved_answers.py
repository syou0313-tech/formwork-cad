"""接続済み案件では、元の人の回答との衝突を保存前に止める。"""

from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from src.api import reading_v2_view as view
from src.config import settings
from src.services.harness_v2 import answer_loop, rerun, rerun_source, saved_run


@pytest.fixture
def connected(tmp_path, monkeypatch):
    out = tmp_path / "original"
    out.mkdir()
    replay = rerun_source.replay_dir(out)
    replay.mkdir()
    work = tmp_path / "work"
    monkeypatch.setattr(settings, "READING_V2_SAVED_RUN", str(out))
    monkeypatch.setattr(settings, "READING_V2_SAVED_WORK", str(work))
    task_id = uuid4()
    current = work / str(task_id) / "run-second" / "results"
    current.mkdir(parents=True)
    answers = answer_loop.answers_path(out)
    pilot = {"drawing_id": str(uuid4()), "filename": "test.pdf", "sha256": "f" * 64}
    question = {"番号": "Q1", "段": "S3", "入力の型": "I3", "問いの文": "断面を確認してください",
                "状態": "開いている", "候補": ["採る", "書き直す"], "受ける形": {"選んだ": "候補の一つ"}}
    summary = {"版": 3, "原本の指紋": pilot["sha256"], "問い": [question], "数": {"開いている問い": 1}}
    source = {"通しの出力先": str(current), "再生元": str(replay)}
    saved = {"generation": "run-second", "inputs": {}, "reports": {"revision": 3, "notice": "社内用"}}
    task = SimpleNamespace(id=task_id, result={"pilot": pilot, "view_summary": summary,
                                               rerun.SOURCE_KEY: source, saved_run.KEY: saved})
    monkeypatch.setattr(view, "_current", AsyncMock(return_value=(task, pilot, summary)))
    db = AsyncMock()

    def prepare(existing):
        answer_loop.write_json(answers, existing)
        source["今までの人の答え"] = str(answers)
        saved["inputs"][str(answers)] = sha256(answers.read_bytes()).hexdigest()

    async def submit():
        body = view.Answer(fingerprint=pilot["sha256"], revision=3, answer="採る")
        return await view.save_answer(uuid4(), "Q1", body, db, uuid4(), SimpleNamespace(id=uuid4()))

    return SimpleNamespace(task=task, question=question, db=db, prepare=prepare, submit=submit,
                           answers=answers, source=source)


@pytest.mark.asyncio
@pytest.mark.parametrize("number", ["Q1", "Q2"])
async def test_conflict_keeps_revision_and_question_open(connected, number):
    connected.question["束ねた問い"] = ["Q2"]
    connected.prepare({number: {"選んだ": "書き直す"}})
    before = deepcopy(connected.task.result)
    with pytest.raises(HTTPException) as error:
        await connected.submit()
    assert error.value.status_code == 422 and "既存の答え" in error.value.detail
    assert connected.task.result == before
    connected.db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["変更", "リンク", "参照先", "不正な形式"])
async def test_reject_unverified_original_answers(connected, problem):
    connected.prepare([] if problem == "不正な形式" else {})
    path = connected.answers
    if problem == "変更":
        answer_loop.write_json(path, {"Q1": {"選んだ": "採る"}})
    elif problem == "リンク":
        other = path.rename(path.with_suffix(".other"))
        path.symlink_to(other)
    elif problem == "参照先":
        connected.source["今までの人の答え"] = str(path.with_suffix(".other"))
    before = deepcopy(connected.task.result)
    with pytest.raises(HTTPException) as error:
        await connected.submit()
    assert error.value.status_code == 409 and error.value.detail == saved_run.INVALID
    assert connected.task.result == before
    connected.db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("existing", [None, {}, {"Q1": {"選んだ": "採る", "付加情報": "保持"}},
                                      {"Q3": {"選んだ": "書き直す"}}])
async def test_compatible_answer_can_be_saved(connected, existing):
    if existing is not None:
        connected.prepare(existing)
    response = await connected.submit()
    assert response["版"] == 4 and response["問い"][0]["状態"] == "回答済み"
    assert not response["社内帳票"]["取得可能"]
    entry = connected.task.result["view_answers"][0]
    assert entry["通しの答え"] == (existing or {}).get("Q1", {"選んだ": "採る"})
    connected.db.commit.assert_awaited_once()
