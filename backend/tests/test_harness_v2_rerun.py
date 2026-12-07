"""画面の答え → 流し直し → 新しいまとめ の一巡を、外部の AI を呼ばずに確かめる。

流し直しの任務（run_rerun_task）は、DB と段の実行を偽の物に差し替えて通しで流す。
AI の答えは保存済みの答え（再生）からだけ取り、無い問いに来たら「AI の答えが無い」で止めて前のまとめを保つ。
"""

import json
from contextlib import asynccontextmanager
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from PIL import Image

from src.db.models import BackgroundTask
from src.services.harness_v2 import answer_loop, rerun
from src.services.harness_v2.pipeline_ai import NO_RECORDED_ANSWER, PipelineAI, RecordedAnswers
from src.services.harness_v2.question_payload import Question
from src.tasks import reading_v2_pilot_tasks as tasks

PDF = b"%PDF-1.4 rerun"
FINGERPRINT = sha256(PDF).hexdigest()
ACCEPT, KEEP, CONFIRM = "Q-S0-p1-scale-aa", "Q-S0-p2-scale-bb", "Q-S0-p3-scale-cc"


def _question(number, state="回答済み", stage="S0"):
    return {"番号": number, "段": stage, "問いの文": "縮尺を教えてください", "理由": "縮尺が読めない",
            "入力の型": "I1", "候補": [], "状態": state, "答え": None, "見せる図": None, "答えると決まる行": []}


def _summary():
    questions = [_question(ACCEPT), _question(KEEP), _question(CONFIRM)]
    return {"版": 3, "原本の指紋": FINGERPRINT, "作った版": "old", "作った時刻": "t", "進み": [], "行": [],
            "問い": questions, "数": {"開いている問い": 0, "多すぎる": None}}


def _made():
    """作り直したまとめ。ACCEPT は閉じて消え、KEEP は開いたまま、CONFIRM は直した内容の確認待ち、新しい問いが 1 つ。"""
    questions = [_question(KEEP, "開いている"), _question(CONFIRM, "人の確認待ち"),
                 _question("Q-S1-new-dd", "開いている", "S1")]
    return {"版": 1, "原本の指紋": FINGERPRINT, "作った版": "new", "作った時刻": "t2", "進み": [], "行": [],
            "問い": questions, "数": {"開いている問い": 3, "多すぎる": None}}


def _entries():
    return [{"番号": n, "原本の指紋": FINGERPRINT, "版": 3, "入力": {"文字": "100"}} for n in (ACCEPT, KEEP, CONFIRM)]


def _write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _miss_receipts():
    """再生の記録が空の時、実際の受け口が残す質問の記録（外部へは送らない）。"""
    def render(page):
        return Image.new("RGB", (100, 100))

    render.region = lambda page, box, pixels: Image.new("RGB", (pixels, pixels))
    question = Question("Q12", "Q12-S0-gate", "受付", "全体", shown={"段の名前": "受付"})
    with PipelineAI(RecordedAnswers([]), render, {1: (100, 100)}) as ai:
        ai.submit(question).result(timeout=5)
        return list(ai.receipts.values())


def _fake_loop(case, calls):
    """段を流す代わりに、段の記録とまとめを書く。case で成功・段の失敗・AI の答えが無い を選ぶ。"""
    def loop(pdf, out, summary, answers, *, base, replay, view_out):
        calls.append({"replay": replay, "answers": dict(answers), "pdf": pdf.read_bytes()})
        if case == "ai_missing":
            _write(out / "S0.json", {"質問の記録": _miss_receipts(), "questions": []})
            return {"終了値": 3, "流し直す段": "S0", "直せなかった答え": [],
                    "流した段": [{"段": "S0", "終了値": 1}], "理由": "S0 が終了値 1 で止まりました"}
        if case == "stage_failed":
            return {"終了値": 3, "流し直す段": "S0", "直せなかった答え": [],
                    "流した段": [{"段": "S0", "終了値": 2}], "理由": "S0 が終了値 2 で止まりました"}
        _write(out / "S0.json", {"質問の記録": [], "答えで閉じた問い": [ACCEPT],
                                 "questions": [{**_question(ACCEPT), "状態": "閉じた"}]})
        view_out.mkdir(parents=True, exist_ok=True)
        _write(view_out / answer_loop.VIEW_FILE, _made())
        return {"終了値": 0, "流し直す段": "S0", "直せなかった答え": [], "流した段": [{"段": "S0", "終了値": 0}]}
    return loop


def _real_replay(folder, origin="指定の提供元", **extra):
    """本物の提供元から受けた答えの再生元（全部の段・質問の記録は空）。"""
    from src.services.harness_v2.pipeline_view import STAGES

    folder.mkdir(parents=True, exist_ok=True)
    for stage in STAGES:
        _write(folder / f"{stage}.json", {"原本の指紋": FINGERPRINT, "答える相手": origin, "質問の記録": [], **extra})
    return folder


@pytest.fixture
def source(tmp_path):
    (tmp_path / "out").mkdir()
    _real_replay(tmp_path / "replay")
    return {"通しの出力先": str(tmp_path / "out"), "再生元": str(tmp_path / "replay"), "今までの人の答え": None}


# ---- 外部の AI を呼ばない ----------------------------------------------------------

def test_an_empty_replay_records_the_missing_answer_and_the_rerun_finds_it(tmp_path):
    receipts = _miss_receipts()
    replies = [a.get("応答") for r in receipts for a in r["試行"]]
    assert replies and all(r == {"success": False, "error_code": NO_RECORDED_ANSWER} for r in replies)
    _write(tmp_path / "S0.json", {"質問の記録": receipts})
    assert rerun.replay_misses(tmp_path, ["S0", "S1"]) == ["Q12-S0-gate"]


def test_every_stage_command_replays_and_none_goes_live(tmp_path, source, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    commands = []

    def build_view(out, view_out):
        _write(Path(view_out) / answer_loop.VIEW_FILE, _made())
        return 0

    outcome = rerun.execute(_summary(), {ACCEPT: "100"}, source, PDF, FINGERPRINT,
                            run_command=lambda c: commands.append(c) or 0, build_view=build_view, heavy_lock=None,
                            through="S2")
    assert outcome["状態"] == rerun.DONE
    assert [c[c.index("--stage") + 1] for c in commands] == ["S0", "S1", "S2"]
    assert all(c[c.index("--replay") + 1] == source["再生元"] and "--live" not in c for c in commands)


def test_without_a_replay_source_nothing_runs(source):
    calls = []
    result = {"view_answers": _entries(), rerun.SOURCE_KEY: {**source, "再生元": None}}
    with pytest.raises(rerun.Refused) as refused:
        rerun.prepare(result, _summary())
    assert refused.value.status == 409 and refused.value.reason == rerun.NO_REPLAY
    outcome = rerun.execute(_summary(), {ACCEPT: "100"}, {**source, "再生元": None}, PDF, FINGERPRINT,
                            loop=_fake_loop("success", calls))
    assert outcome["状態"] == rerun.FAILED and outcome["理由"] == rerun.NO_REPLAY and calls == []


@pytest.mark.parametrize("code", [0, 3])
def test_missing_ai_answer_stops_with_that_reason_even_if_the_stage_exit_hides_it(source, code):
    def loop(pdf, out, summary, answers, **kw):
        _write(Path(out) / "S1.json", {"質問の記録": _miss_receipts()})
        Path(kw["view_out"]).mkdir(parents=True, exist_ok=True)
        _write(Path(kw["view_out"]) / answer_loop.VIEW_FILE, _made())
        return {"終了値": code, "流し直す段": "S1", "直せなかった答え": [],
                "流した段": [{"段": "S1", "終了値": 0}]}

    outcome = rerun.execute(_summary(), {ACCEPT: "100"}, source, PDF, FINGERPRINT, loop=loop)
    assert outcome["状態"] == rerun.FAILED and outcome["view_summary"] is None
    assert "AI の答えが無い" in outcome["理由"] and "Q12-S0-gate" in outcome["理由"]
    assert outcome["AI の答えが無い問い"] == ["Q12-S0-gate"]


# ---- 成功した時の開閉・版・答えの行方 ----------------------------------------------------

def test_success_closes_accepted_keeps_rejected_open_with_reason_and_lists_new_questions(source):
    before = _summary()
    calls = []
    outcome = rerun.execute(before, {ACCEPT: "100", KEEP: "200", CONFIRM: "50"}, source, PDF, FINGERPRINT,
                            loop=_fake_loop("success", calls))
    assert calls[0]["replay"] == source["再生元"]
    assert outcome["状態"] == rerun.DONE
    fates = outcome["答えの行方"]
    assert fates[ACCEPT]["結果"] == rerun.ACCEPTED
    assert fates[KEEP] == {"結果": rerun.NOT_ACCEPTED, "理由": "流し直しで通しが答えを受けず、問いは開いたままです"}
    assert fates[CONFIRM]["結果"] == rerun.WAITING and "人の確認待ち" in fates[CONFIRM]["理由"]
    made = outcome["view_summary"]
    assert made["版"] == before["版"] + 1 and made["数"]["開いている問い"] == 3
    kept = {q["番号"]: q for q in made["問い"]}
    assert kept[KEEP]["状態"] == "開いている" and kept[KEEP]["前の答え"] == "200"
    assert kept[KEEP]["答えの扱い"]["結果"] == rerun.NOT_ACCEPTED
    assert "答えの扱い" not in kept["Q-S1-new-dd"]
    summary = outcome["結果"]
    assert [q["番号"] for q in summary["閉じた問い"]] == [ACCEPT]
    assert [q["番号"] for q in summary["開いたままの答え"]] == [KEEP]
    assert [q["番号"] for q in summary["確認待ちの答え"]] == [CONFIRM]
    assert summary["前の一覧に無かった問い"]["番号"] == ["Q-S1-new-dd"]
    assert (summary["開いている問い"]["前"], summary["開いている問い"]["後"]) == (0, 3)
    assert (summary["前の版"], summary["新しい版"]) == (3, 4)


def test_rejected_conversion_and_unverifiable_closure_are_not_reported_as_closed(source):
    def loop(pdf, out, summary, answers, *, view_out, **kw):
        view_out.mkdir(parents=True, exist_ok=True)
        _write(view_out / answer_loop.VIEW_FILE, {**_made(), "問い": []})
        return {"終了値": 1, "流し直す段": "S0", "流した段": [{"段": "S0", "終了値": 0}],
                "直せなかった答え": [{"番号": KEEP, "理由": "同じ番号の既存の答えと内容が異なります"}]}

    outcome = rerun.execute(_summary(), {ACCEPT: "100", KEEP: "200"}, source, PDF, FINGERPRINT, loop=loop)
    assert outcome["状態"] == rerun.DONE
    assert outcome["答えの行方"][KEEP]["結果"] == rerun.NOT_ACCEPTED
    assert "既存の答えと内容が異なります" in outcome["答えの行方"][KEEP]["理由"]
    # 段の記録が無く、閉じたと確かめられない答えは「受けた」にしない（次の流し直しで送り直す）。
    assert outcome["答えの行方"][ACCEPT]["結果"] == rerun.UNKNOWN


def test_accepted_answers_are_not_sent_again_but_other_answers_are():
    fates = {ACCEPT: {"結果": rerun.ACCEPTED, "理由": None},
             KEEP: {"結果": rerun.NOT_ACCEPTED, "理由": "r"}}
    marked = rerun.mark_entries(_entries(), fates, 4)
    assert marked[0]["流し直し"] == {"結果": rerun.ACCEPTED, "理由": None, "版": 4}
    assert "流し直し" not in marked[2]
    assert rerun.answers_from_entries(marked) == {KEEP: "100", CONFIRM: "100"}
    # 受けた記録は、後の流し直しで行方を書き換えない。
    again = rerun.mark_entries(marked, {ACCEPT: {"結果": rerun.UNKNOWN, "理由": "x"}}, 5)
    assert again[0]["流し直し"]["版"] == 4


# ---- 任務（背景の処理）を通しで ------------------------------------------------------

class FakeDB:
    def __init__(self, task, project):
        self.task, self.project = task, project
        self.commits = 0

    async def get(self, model, ident):
        return self.task if model is BackgroundTask else self.project

    async def scalars(self, statement):
        return SimpleNamespace(one=lambda: self.task, one_or_none=lambda: self.task)

    async def rollback(self):
        pass

    async def commit(self):
        self.commits += 1


@pytest.fixture
def worker(monkeypatch, source):
    org = uuid4()
    task = SimpleNamespace(id=uuid4(), organization_id=org, result={
        "pilot": {"drawing_id": str(uuid4()), "sha256": FINGERPRINT}, "view_summary": _summary(),
        "view_answers": _entries(), rerun.SOURCE_KEY: source,
        rerun.KEY: {"状態": rerun.RUNNING, "始めた時刻": rerun.now_text(), "流す段": "S0"}})
    db = FakeDB(task, SimpleNamespace(organization_id=org))

    @asynccontextmanager
    async def session():
        yield db

    monkeypatch.setattr(tasks, "create_async_engine", lambda *a, **k: SimpleNamespace(dispose=AsyncMock()))
    monkeypatch.setattr(tasks, "async_sessionmaker", lambda *a, **k: session)
    monkeypatch.setattr(tasks.ui_pilot, "enabled", lambda project: True)
    monkeypatch.setattr(tasks.DrawingService, "get_for_project", AsyncMock(return_value=SimpleNamespace()))
    monkeypatch.setattr(tasks.DrawingService, "validated_content", AsyncMock(return_value=(PDF, None)))
    calls = []

    def run(case, run_id=None, loop=None):
        monkeypatch.setattr(answer_loop, "run_answer_loop", loop or _fake_loop(case, calls))
        before = deepcopy(task.result)
        tasks.run_rerun_task(str(task.id), str(uuid4()), run_id)
        return before, task.result

    return SimpleNamespace(run=run, calls=calls, db=db, task=task)


def test_task_success_replaces_the_summary_and_the_next_round_skips_accepted_answers(worker):
    before, after = worker.run("success")
    state = after[rerun.KEY]
    assert state["状態"] == rerun.DONE and state["終えた時刻"] and state["理由"] is None
    assert after["view_summary"]["版"] == 4 and after["view_summary"]["作った版"] == "new"
    assert [q["番号"] for q in state["結果"]["閉じた問い"]] == [ACCEPT]
    assert worker.calls[0]["pdf"] == PDF and worker.db.commits == 2
    # 次の流し直しでは、受けた答えは送らず、開いたままの答えだけを送る（新しいまとめで変換できる）。
    answers, converted, _ = rerun.prepare(after, after["view_summary"])
    assert set(answers) == {KEEP, CONFIRM} and converted["直せなかった答え"] == []


@pytest.mark.parametrize("case", ["stage_failed", "ai_missing"])
def test_task_failure_keeps_the_previous_summary_and_answers(worker, case):
    before, after = worker.run(case)
    assert after["view_summary"] == before["view_summary"]
    assert after["view_answers"] == before["view_answers"]
    state = after[rerun.KEY]
    assert state["状態"] == rerun.FAILED and state["終えた時刻"]
    if case == "ai_missing":
        assert "AI の答えが無い" in state["理由"] and state["AI の答えが無い問い"] == ["Q12-S0-gate"]
    else:
        assert state["理由"] == "S0 が終了値 2 で止まりました"


def test_task_without_replay_source_fails_before_running_anything(worker):
    worker.task.result[rerun.SOURCE_KEY] = {**worker.task.result[rerun.SOURCE_KEY], "再生元": None}
    before, after = worker.run("success")
    assert worker.calls == [] and after["view_summary"] == before["view_summary"]
    assert after[rerun.KEY]["状態"] == rerun.FAILED and after[rerun.KEY]["理由"] == rerun.NO_REPLAY


# ---- 監査の直し: 未確認を「受けた」にしない ---------------------------------------------

def _fates_from(tmp_path, stage_files, answers):
    for stage, body in stage_files.items():
        _write(tmp_path / f"{stage}.json", body)
    return rerun.answer_fates(_summary(), {**_made(), "問い": []}, answers, [], tmp_path, list(stage_files))[0]


def test_a_question_without_state_or_reopened_in_a_later_stage_is_not_accepted(tmp_path):
    fates = _fates_from(tmp_path, {
        "S8": {"questions": [{"番号": "Q-a"}, {"番号": "Q-b", "項目": [{"番号": "Q-b1", "状態": "閉じた"}]}],
               "人の答え": {"Q-a": {"値": 1}, "Q-b": {"値": 1}}},
        "S10": {"questions": [{"番号": "Q-c", "状態": "閉じた"}], "答えで閉じた問い": ["Q-c"]},
        "S11": {"questions": [{"番号": "Q-c", "状態": "開いている"}]},
    }, {"Q-a": "1", "Q-b": "1", "Q-c": "1"})
    # 状態の無い問い・束ねた親は開いているとみなし、後の段で開いた問いは最後の段の状態で決める。
    assert {n: f["結果"] for n, f in fates.items()} == {"Q-a": rerun.NOT_ACCEPTED, "Q-b": rerun.NOT_ACCEPTED,
                                                        "Q-c": rerun.NOT_ACCEPTED}
    marked = rerun.mark_entries([{"番号": n, "入力": {"文字": "1"}} for n in fates], fates, 4)
    assert set(rerun.answers_from_entries(marked)) == {"Q-a", "Q-b", "Q-c"}


def test_closed_needs_an_answer_record_to_count_as_accepted(tmp_path):
    fates = _fates_from(tmp_path, {
        "S8": {"questions": [{"番号": "Q-none", "状態": "閉じた"}, {"番号": "Q-human", "状態": "閉じた"},
                             {"番号": "Q-list", "状態": "開いている"}],
               "人の答え": {"Q-human": {"値": 1}}},
        "S9": {"答えで閉じた問い": ["Q-list"]},
    }, {"Q-none": "1", "Q-human": "1", "Q-list": "1"})
    assert fates["Q-none"]["結果"] == rerun.UNKNOWN and "根拠" in fates["Q-none"]["理由"]
    assert fates["Q-human"]["結果"] == rerun.ACCEPTED
    assert fates["Q-list"]["結果"] == rerun.ACCEPTED  # 後の段の「答えで閉じた問い」で閉じた


# ---- 監査の直し: 代役で流した出力を再生元にしない -----------------------------------------

@pytest.mark.parametrize("kind", ["stage_origin", "s8_marker"])
def test_a_replay_made_by_the_stand_in_is_refused_before_running(source, kind):
    replay = Path(source["再生元"])
    if kind == "stage_origin":
        _write(replay / "S3.json", {"records": [], "答える相手": "代役:normal", "質問の記録": []})
    else:
        _write(replay / "S0.json", {"答える相手": "指定の提供元", "質問の記録": []})
        _write(replay / "S8-答える相手.json", {"代役": "normal", "頁の役目の答えの指紋": "x"})
    with pytest.raises(rerun.Refused) as refused:
        rerun.prepare({"view_answers": _entries(), rerun.SOURCE_KEY: source}, _summary())
    assert refused.value.status == 409 and "代役" in refused.value.reason
    calls = []
    outcome = rerun.execute(_summary(), {ACCEPT: "100"}, source, PDF, FINGERPRINT, loop=_fake_loop("success", calls))
    assert outcome["状態"] == rerun.FAILED and "代役" in outcome["理由"] and calls == []


def test_a_replay_of_real_answers_is_accepted(source, tmp_path):
    replay = Path(source["再生元"])
    original = _real_replay(tmp_path / "original")
    _write(replay / "S1.json", {"答える相手": "録った答え", "再生元": str(original), "質問の記録": []})
    assert rerun.standin_replay(replay) is None
    answers, _, _ = rerun.prepare({"view_answers": _entries(), rerun.SOURCE_KEY: source}, _summary())
    assert set(answers) == {ACCEPT, KEEP, CONFIRM}


def test_a_missing_replay_folder_stops_with_that_reason(source):
    calls = []
    outcome = rerun.execute(_summary(), {ACCEPT: "100"}, {**source, "再生元": "/nonexistent-replay"}, PDF,
                            FINGERPRINT, loop=_fake_loop("success", calls))
    assert outcome["状態"] == rerun.FAILED and outcome["理由"].startswith("流し直しの元が見つかりません（再生元") and calls == []


# ---- L1 の記録の形（入力・入力の形・通しの答え）と管理者宛ての問い -----------------------------

def test_field_answers_keep_their_shape_and_accepted_ones_are_not_sent_again(source):
    entries = [
        {"番号": ACCEPT, "入力": {"文字": "100"}, "入力の形": "一欄", "通しの答え": {"分母": 100}},
        {"番号": KEEP, "入力": {"選んだ": "直す", "理由": "寸法が違う"}, "入力の形": "欄", "通しの答え": {}},
    ]
    answers = rerun.answers_from_entries(entries)
    assert answers == {ACCEPT: "100", KEEP: {"選んだ": "直す", "理由": "寸法が違う"}}
    fates = {ACCEPT: {"結果": rerun.ACCEPTED, "理由": None}, KEEP: {"結果": rerun.NOT_ACCEPTED, "理由": "r"}}
    marked = rerun.mark_entries(entries, fates, 4)
    assert marked[1]["通しの答え"] == {} and marked[1]["入力の形"] == "欄"
    assert rerun.answers_from_entries(marked) == {KEEP: {"選んだ": "直す", "理由": "寸法が違う"}}
    made = rerun._annotate(_made(), answers, fates)
    kept = next(q for q in made["問い"] if q["番号"] == KEEP)
    assert kept["前の答え"] == {"選んだ": "直す", "理由": "寸法が違う"}


def test_admin_addressed_questions_are_counted_apart_from_answer_fates():
    before = _summary()
    before["問い"].append({**_question("Q-S10-gate-a", "開いている", "S10"), "宛て": "管理"})
    made = _made()
    made["問い"] += [{**_question("Q-S10-gate-a", "開いている", "S10"), "宛て": "管理"},
                     {**_question("Q-S10-gate-b", "開いている", "S10"), "宛て": "管理"}]
    fates = {ACCEPT: {"結果": rerun.ACCEPTED, "理由": None}}
    fresh = ["Q-S1-new-dd", "Q-S10-gate-b"]
    summary = rerun.result_summary(before, made, {ACCEPT: "100"}, fates, fresh)
    assert summary["管理者宛ての問い"]["前"] == 1 and summary["管理者宛ての問い"]["後"] == 2
    assert summary["前の一覧に無かった問い"]["件数"] == 2 and summary["前の一覧に無かった問い"]["うち管理者宛て"] == 1
    assert "管理者宛てを含む" in summary["開いている問い"]["数え方"]
    # 管理者宛ての問いは答えの行方には出ない（画面の保存で受けないので答えが無い）。
    assert all(n["番号"] == ACCEPT for n in summary["閉じた問い"])


# ---- L9: 流し直しの回（二重起動・古い回の書き戻し）と古いとみなす目安 ------------------------------

def test_stale_counts_from_when_the_worker_began_and_a_queued_run_is_not_restartable_early():
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)
    ago = lambda hours: (now - timedelta(hours=hours)).isoformat()  # noqa: E731
    state = lambda **kw: {rerun.KEY: {"状態": rerun.RUNNING, "回": "A", **kw}}  # noqa: E731
    # キュー待ち（処理を始めていない）は、受付から 4 時間たっても流し直し中（2 本目を始めさせない）。
    assert rerun.is_running(state(始めた時刻=ago(4), 処理を始めた時刻=None), now)
    assert not rerun.is_running(state(始めた時刻=ago(7), 処理を始めた時刻=None), now)
    # 処理を始めた後は、処理を始めた時刻から数える（受付が古くても、始めたばかりなら流し直し中）。
    assert rerun.is_running(state(始めた時刻=ago(10), 処理を始めた時刻=ago(3)), now)
    assert not rerun.is_running(state(始めた時刻=ago(10), 処理を始めた時刻=ago(4)), now)


def test_the_worker_marks_its_own_start_time(worker):
    worker.task.result[rerun.KEY]["回"] = "A"
    began = []

    def loop(pdf, out, summary, answers, **kw):
        began.append(worker.task.result[rerun.KEY]["処理を始めた時刻"])
        return _fake_loop("success", worker.calls)(pdf, out, summary, answers, **kw)

    _, after = worker.run("success", run_id="A", loop=loop)
    assert began[0] and after[rerun.KEY]["処理を始めた時刻"] == began[0]
    assert after[rerun.KEY]["状態"] == rerun.DONE and after[rerun.KEY]["回"] == "A"


def test_a_superseded_queued_run_neither_runs_nor_writes(worker):
    worker.task.result[rerun.KEY]["回"] = "B"
    before, after = worker.run("success", run_id="A")
    assert worker.calls == [] and after == before and worker.db.commits == 0


def test_an_old_run_does_not_write_back_over_a_newer_run(worker):
    worker.task.result[rerun.KEY]["回"] = "A"

    def loop(pdf, out, summary, answers, **kw):
        # 流している間に、古いとみなされて別の回（B）が受け付けられた。
        worker.task.result = {**worker.task.result, rerun.KEY: {**worker.task.result[rerun.KEY], "回": "B",
                                                                 "処理を始めた時刻": None}}
        return _fake_loop("success", worker.calls)(pdf, out, summary, answers, **kw)

    before, after = worker.run("success", run_id="A", loop=loop)
    assert after["view_summary"] == before["view_summary"] and after["view_answers"] == before["view_answers"]
    assert after[rerun.KEY]["回"] == "B" and after[rerun.KEY]["状態"] == rerun.RUNNING
    assert worker.db.commits == 1  # 処理を始めた時刻の 1 回だけ


def test_a_vanished_output_folder_is_reported_before_and_during_the_run(source):
    import shutil

    result = {"view_answers": _entries(), rerun.SOURCE_KEY: source}
    assert rerun.source_status(result) == {"使える": True, "理由": None}
    shutil.rmtree(source["通しの出力先"])
    status = rerun.source_status(result)
    assert not status["使える"] and status["理由"].startswith("流し直しの元が見つかりません（通しの出力先")
    with pytest.raises(rerun.Refused) as refused:
        rerun.prepare(result, _summary())
    assert refused.value.status == 409 and refused.value.reason == status["理由"]
    calls = []
    outcome = rerun.execute(_summary(), {ACCEPT: "100"}, source, PDF, FINGERPRINT, loop=_fake_loop("success", calls))
    assert outcome["理由"] == status["理由"] and calls == []



# ---- L9 監査の直し: 出どころを辿る・時間切れ・子を残さない ----------------------------------------

@pytest.mark.parametrize("case", ["standin_chain", "no_origin", "untraceable", "missing_stage"])
def test_replays_that_cannot_be_traced_to_the_provider_are_refused(source, tmp_path, case):
    replay = Path(source["再生元"])
    if case == "standin_chain":
        standin = _real_replay(tmp_path / "standin", origin="代役:normal")
        _real_replay(replay, origin="録った答え", 再生元=str(standin))
    elif case == "no_origin":
        _write(replay / "S4.json", {"原本の指紋": FINGERPRINT, "質問の記録": []})
    elif case == "untraceable":
        _write(replay / "S4.json", {"答える相手": "録った答え", "質問の記録": []})
    else:
        (replay / "S9.json").unlink()
    reason = rerun.standin_replay(replay)
    assert reason and reason.startswith("再生元の答えを本物の AI の答えと確かめられません")
    with pytest.raises(rerun.Refused) as refused:
        rerun.prepare({"view_answers": _entries(), rerun.SOURCE_KEY: source}, _summary())
    assert refused.value.reason == reason
    calls = []
    outcome = rerun.execute(_summary(), {ACCEPT: "100"}, source, PDF, FINGERPRINT, loop=_fake_loop("success", calls))
    assert outcome["理由"] == reason and calls == []


def test_the_reason_for_a_missing_folder_does_not_show_the_server_path(source):
    import shutil

    shutil.rmtree(source["通しの出力先"])
    reason = rerun.source_status({rerun.SOURCE_KEY: source})["理由"]
    assert reason.startswith("流し直しの元が見つかりません（通しの出力先がありません") and "/" not in reason


def test_the_rerun_task_has_its_own_soft_limit_below_the_hard_limit():
    assert tasks.run_rerun_task.soft_time_limit == rerun.TASK_LIMIT_SECONDS - 300
    assert tasks.run_rerun_task.time_limit == rerun.TASK_LIMIT_SECONDS


def test_a_timed_out_rerun_writes_back_a_failure_for_its_own_run(worker):
    from celery.exceptions import SoftTimeLimitExceeded

    worker.task.result[rerun.KEY]["回"] = "A"

    def loop(*args, **kwargs):
        raise SoftTimeLimitExceeded()

    before, after = worker.run("success", run_id="A", loop=loop)
    state = after[rerun.KEY]
    assert state["状態"] == rerun.FAILED and "時間の上限" in state["理由"] and state["終えた時刻"]
    assert after["view_summary"] == before["view_summary"]


def test_a_timed_out_stage_command_leaves_no_child_process(tmp_path):
    import signal
    import time

    from celery.exceptions import SoftTimeLimitExceeded

    pid_file = tmp_path / "child.pid"

    def alarm(*_):
        raise SoftTimeLimitExceeded()

    previous = signal.signal(signal.SIGALRM, alarm)
    signal.alarm(2)
    try:
        with pytest.raises(SoftTimeLimitExceeded):
            answer_loop.run_subprocess(["sh", "-c", f"sleep 60 & echo $! > {pid_file}; wait"])
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    child = int(pid_file.read_text())
    for _ in range(50):
        try:
            state = Path(f"/proc/{child}/stat").read_text().split()[2]
        except FileNotFoundError:
            state = None
        if state in (None, "Z"):
            break
        time.sleep(0.1)
    assert state in (None, "Z")  # 孫（sleep）までグループごと止まっている（片付け待ちの印だけ残る事がある）
