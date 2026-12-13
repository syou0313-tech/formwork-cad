"""図面の表示と回答保存を、合成した図面と処理記録で HTTP から確かめる。"""

import json
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from PIL import Image
from reportlab.pdfgen.canvas import Canvas

from src.api import reading_v2_pilot as pilot_api, reading_v2_view as view
from src.core.error_handlers import app_error_handler
from src.core.exceptions import AppError
from src.api.deps import get_current_org_id, get_db, require_member_role, require_project_editable


read_original = view._drawing_bytes


@pytest_asyncio.fixture
async def api(monkeypatch):
    # 1頁目は白紙。2頁目だけ、印の内側に黒い図形がある。
    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(400, 400), pageCompression=0)
    pdf.showPage()
    pdf.rect(116, 276, 8, 8, stroke=0, fill=1)
    pdf.save()
    pdf_bytes = buffer.getvalue()
    fingerprint = sha256(pdf_bytes).hexdigest()
    mark = [110, 110, 130, 130]
    summary = {
        "版": 1, "原本の指紋": fingerprint, "作った版": "f0f0f0f", "作った時刻": "2026-12-04 12:00:00",
        "進み": [],
        "行": [{
            "番号": "R1", "区分": "基礎梁", "符号": "FG1", "階": "基礎",
            "場所": {"頁": 2, "bbox_紙pt": mark}, "読んだ値": [], "拾い方": [],
            "数式": {"面積": None, "体積": None}, "状態": "不明",
            "決まらない理由": ["断面が決まらない"], "先に答える問い": ["Q1"],
        }],
        "問い": [{
            "番号": "Q1", "段": "S3", "問いの文": "この符号の断面を教えてください", "理由": "断面が決まらない",
            "入力の型": "I3", "候補": ["どれでもない（入力する）"],
            "見せる図": {"頁": 2, "範囲_紙pt": [80, 80, 180, 160], "印": [mark]},
            "答えると決まる行": ["R1"], "状態": "開いている", "答え": None,
        }],
        "数": {"開いている問い": 1, "区分ごとの行": {"基礎梁": 1}, "状態ごとの行": {"不明": 1},
              "面積": {"仮": 0, "確定": 0}, "行にしなかった記録": [], "多すぎる": None},
    }
    project_id, org_id, user_id = uuid4(), uuid4(), uuid4()
    pilot = {"drawing_id": str(uuid4()), "sha256": fingerprint, "revision": 1}
    task = SimpleNamespace(id=uuid4(), result={"pilot": pilot, "view_summary": summary, "progress": 100})
    db = AsyncMock()
    guard = AsyncMock(return_value=SimpleNamespace(id=project_id))
    candidate = AsyncMock(return_value=(task, pilot))
    read_pdf = AsyncMock(return_value=pdf_bytes)
    monkeypatch.setattr(view, "_project", guard)
    monkeypatch.setattr(view, "_candidate", candidate)
    monkeypatch.setattr(view, "_drawing_bytes", read_pdf)
    app = FastAPI()
    app.add_exception_handler(AppError, app_error_handler)
    app.include_router(view.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_org_id] = lambda: org_id
    app.dependency_overrides[require_member_role] = lambda: SimpleNamespace(id=user_id)
    # 承認済みの凍結は差し替えた _project（guard）が見る。入口の依存は DB を引くので外す。
    app.dependency_overrides[require_project_editable] = lambda: SimpleNamespace(id=project_id)
    base = f"/projects/{project_id}/reading-v2-view"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield SimpleNamespace(client=client, app=app, base=base, guard=guard, read_pdf=read_pdf,
                              candidate=candidate, db=db, task=task, project_id=project_id, org_id=org_id,
                              original=deepcopy(summary), stamp={"fingerprint": fingerprint, "revision": 1})


@pytest.mark.asyncio
async def test_summary_returns_the_display_record_only(api):
    response = await api.client.get(api.base)
    assert response.status_code == 200
    assert response.json() == api.original
    api.guard.assert_awaited_once()
    api.candidate.assert_awaited_once_with(api.db, api.org_id, api.project_id)


@pytest.mark.asyncio
async def test_summary_distinguishes_not_ready_from_invalid_drawing(api, monkeypatch):
    del api.task.result["view_summary"]
    response = await api.client.get(api.base)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "READING_SUMMARY_NOT_READY"

    api.task.result["view_summary"] = {**api.original, "原本の指紋": "wrong"}
    response = await api.client.get(api.base)
    assert response.status_code == 409
    assert "指紋が一致しません" in response.text
    assert "READING_SUMMARY_NOT_READY" not in response.text

    monkeypatch.setattr(view, "_candidate", pilot_api._candidate)
    monkeypatch.setattr(pilot_api, "_latest", AsyncMock(return_value=None))
    response = await api.client.get(api.base)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "READING_SUMMARY_NOT_READY"


@pytest.mark.parametrize("path", ["/rows/R1/crop", "/questions/Q1/crop"])
@pytest.mark.asyncio
async def test_crops_contain_original_drawing_and_mark(api, path):
    response = await api.client.get(api.base + path, params=api.stamp)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    with Image.open(BytesIO(response.content)) as image:
        assert image.format == "PNG"
        rgb = image.convert("RGB")
        pixels = rgb.getcolors(maxcolors=rgb.width * rgb.height)
        assert any(max(color) < 50 for _, color in pixels), "指定の頁の黒い図形が必要"
        assert any(max(color) - min(color) > 60 for _, color in pixels), "対象を囲む色つきの印が必要"
        if path.startswith("/questions"):
            assert rgb.width / rgb.height == pytest.approx(100 / 80, abs=0.03)
            # 枠 (110,110)-(130,130) は切り出し (80,80)-(180,160) のこの位置。
            colored = [(x, y) for y in range(rgb.height) for x in range(rgb.width)
                       if max(rgb.getpixel((x, y))) - min(rgb.getpixel((x, y))) > 60]
            for axis, size, near, far in ((0, rgb.width, .30, .50), (1, rgb.height, .375, .625)):
                positions = [point[axis] / size for point in colored]
                assert min(positions) == pytest.approx(near, abs=.04)
                assert max(positions) == pytest.approx(far, abs=.04)
    api.guard.assert_awaited_once()


@pytest.mark.asyncio
async def test_save_then_reopen_and_reject_stale_replay(api):
    payload = {**api.stamp, "answer": "400×650"}
    response = await api.client.post(api.base + "/questions/Q1/answer", json=payload)
    assert response.status_code == 200
    updated = response.json()
    assert updated["版"] == 2
    assert updated["問い"][0]["答え"] == payload["answer"]
    assert updated["数"]["開いている問い"] == 0
    assert updated["行"] == api.original["行"]
    assert updated["数"]["面積"] == api.original["数"]["面積"]
    assert api.task.result["progress"] == 100
    api.guard.assert_awaited_once_with(api.db, api.project_id, api.org_id, write=True)
    assert (await api.client.get(api.base)).json() == updated
    stale = await api.client.post(api.base + "/questions/Q1/answer", json={**payload, "answer": "変更"})
    assert stale.status_code == 409
    api.db.commit.assert_awaited_once()


@pytest.mark.parametrize("changed", [{"fingerprint": "f" * 64}, {"revision": 2}])
@pytest.mark.asyncio
async def test_reject_other_drawing_or_revision_without_writing(api, changed):
    stamp = {**api.stamp, **changed}
    response = await api.client.post(api.base + "/questions/Q1/answer", json={**stamp, "answer": "400 × 650"})
    assert response.status_code == 409
    crop = await api.client.get(api.base + "/questions/Q1/crop", params=stamp)
    assert crop.status_code == 409
    api.read_pdf.assert_not_awaited()
    assert api.task.result["view_summary"] == api.original
    api.db.commit.assert_not_awaited()


@pytest.mark.parametrize("path", ["/rows/Q1/crop", "/questions/R1/crop"])
@pytest.mark.asyncio
async def test_foreign_record_number_does_not_select_another_kind(api, path):
    response = await api.client.get(api.base + path, params=api.stamp)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_disabled_project_or_other_organization_cannot_access_records(api):
    # 共通の案件・組織照合が拒否した時、どの経路も記録や原本を読まない。
    api.guard.side_effect = HTTPException(404)
    answer = {**api.stamp, "answer": "400 × 650"}
    requests = [
        await api.client.get(api.base),
        await api.client.get(api.base + "/rows/R1/crop", params=api.stamp),
        await api.client.post(api.base + "/questions/Q1/answer", json=answer),
    ]
    assert [response.status_code for response in requests] == [404, 404, 404]
    assert all(call.args[:3] == (api.db, api.project_id, api.org_id) for call in api.guard.await_args_list)
    api.candidate.assert_not_awaited()
    api.read_pdf.assert_not_awaited()
    api.db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_read_only_user_cannot_write(api):
    def deny_write():
        raise HTTPException(403)

    api.app.dependency_overrides[require_member_role] = deny_write
    response = await api.client.post(api.base + "/questions/Q1/answer", json={**api.stamp, "answer": "断面 A"})
    assert response.status_code == 403
    api.db.commit.assert_not_awaited()


@pytest.mark.parametrize(("field", "value"), [("answer", "  "), ("question_id", "missing")])
@pytest.mark.asyncio
async def test_invalid_answers_preserve_record(api, field, value):
    question_id = value if field == "question_id" else "Q1"
    answer = value if field == "answer" else "断面 A"
    response = await api.client.post(api.base + f"/questions/{question_id}/answer", json={**api.stamp, "answer": answer})
    assert response.status_code == (404 if field == "question_id" else 422)
    assert api.task.result["view_summary"] == api.original
    api.db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_open_count_includes_confirmation_and_correction_waits(api):
    summary = api.task.result["view_summary"]
    question = summary["問い"][0]
    question.update({"状態": "直す待ち", "段": "S5", "問いの文": "この四角は何ですか", "候補": ["柱", "杭"]})
    summary["問い"].append({**question, "番号": "Q2", "状態": "人の確認待ち"})
    summary["数"]["開いている問い"] = 2
    url = api.base + "/questions/Q1/answer"
    assert (await api.client.post(url, json={**api.stamp, "answer": "壁"})).status_code == 422
    result = await api.client.post(url, json={**api.stamp, "answer": "杭"})
    assert result.status_code == 200
    assert result.json()["数"]["開いている問い"] == 1
    receipt, = api.task.result["view_answers"]
    assert receipt["入力"] == {"選んだ": "杭"} and receipt["通しの答え"] == {"選んだ": "杭"}
    assert receipt["版"] == api.stamp["revision"]
    assert receipt["原本の指紋"] == api.stamp["fingerprint"]


@pytest.mark.asyncio
async def test_saved_grid_answers_keep_hidden_counts_and_reopen_consistently(api):
    urls = [_grid_question(api)]
    summary = api.task.result["view_summary"]
    for i in range(2, 5):
        question = {**summary["問い"][1], "番号": f"Q-S2-p1-grid-unsupported-{i}"}
        summary["問い"].append(question)
        urls.append(api.base + f"/questions/{question['番号']}/answer")
    # 5件を表示。上限で7件、後回しで2件、上流待ちで1件は一覧に載らない。
    counts = summary["数"]
    counts.update(開いている問い=15, 束ねる前の開いている問い=15, 今答えられる問い=14,
                  上流の答え待ち=1, 人に見せる問い=5, 今答えられる段ごとの件数={"S2": 11, "S3": 3},
                  問いの文ごとの件数=[{"段": "S2", "問いの文": summary["問い"][1]["問いの文"],
                                 "件数": 11, "一覧に入れた件数": 4}],
                  絞り方={"今答えられる問い": 14, "一覧の問いが受け持つ問い": 5, "後に回した問い": 2,
                       "同じ文の上限で一覧に入れなかった問い": 7, "上流の答え待ちで一覧に入れなかった問い": 1})
    forms = "今答えられる問いの段・型・状態ごとの件数"
    counts[forms] = [{"段": stage, "入力の型": "I3", "状態": "開いている", "件数": total}
                     for stage, total in counts["今答えられる段ごとの件数"].items()]
    for index, url in enumerate(urls, 1):
        response = await api.client.post(url, json={**api.stamp, "revision": index, "fields": {"選んだ": "使わない"}})
        assert response.status_code == 200
        reply = response.json()
        assert (await api.client.get(api.base)).json() == reply
        updated = reply["数"]
        assert updated["開いている問い"] == updated["束ねる前の開いている問い"] == 15 - index
        assert updated["今答えられる問い"] == 14 - index
        assert updated["上流の答え待ち"] == 1
        assert updated["人に見せる問い"] == len(reply["問い"]) == 5
        assert updated["問いの文ごとの件数"] == counts["問いの文ごとの件数"]
        assert updated["今答えられる段ごとの件数"] == {"S2": 11 - index, "S3": 3}
        assert [row["件数"] for row in updated[forms]] == [11 - index, 3]
        assert updated["絞り方"] == {**counts["絞り方"], "今答えられる問い": 14 - index,
                                "一覧の問いが受け持つ問い": 5 - index}
    assert counts["開いている問い"] == 15 and counts[forms][0]["件数"] == 11


@pytest.mark.asyncio
@pytest.mark.parametrize("extra,open_count", [
    ({"束ねた問い": ["Q2", "Q3"]}, 4),
    ({"受け持つ問いの件数": 3}, 2),
    ({"受け持つ問いの件数": 3, "束ねた問い": ["Q2"]}, 3),
])
async def test_saved_answer_counts_representatives_and_individual_questions_separately(api, extra, open_count):
    summary = api.task.result["view_summary"]
    summary["問い"][0].update(extra)
    summary["数"].update(開いている問い=open_count, 束ねる前の開いている問い=4, 今答えられる問い=3,
                        人に聞く物ではない候補=1, 絞り方={"一覧の問いが受け持つ問い": 3, "今答えられる問い": 3})
    response = await api.client.post(api.base + "/questions/Q1/answer", json={**api.stamp, "answer": "400×650"})
    assert response.status_code == 200
    counts = response.json()["数"]
    assert counts["開いている問い"] == counts["束ねる前の開いている問い"] == counts["人に聞く物ではない候補"] == 1
    assert counts["今答えられる問い"] == counts["絞り方"]["一覧の問いが受け持つ問い"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["分割", "上流待ち", "表示上限", "分割後に再び束ねる"])
async def test_split_family_closes_once_and_only_after_final_child(api, tmp_path, case):
    from src.services.harness_v2 import pipeline_view
    from test_harness_v2_pipeline_view import human_question, record, stages

    saved = stages()
    if case == "上流待ち":
        saved[1]["records"] = [record("S1-page", "頁", {}, question="Q-page")]
        saved[1]["questions"] = [dict(human_question("Q-page", "S1-page"), 段="S1")]
    else:
        # 既に閉じた子が一つあるため、残りは共通回答にせず個別に表示される。
        saved[10]["答えで閉じた問い"] = ["Q-2"]
    together = case == "分割後に再び束ねる"
    for i in range(22 if case == "表示上限" else 3):
        rid, qid = f"S3-{i}", f"Q-{i}"
        value = {"符号": "G1", "階": "1階"} if together else {}
        refs = ["S1-page"] if case == "上流待ち" and i == 2 else []
        saved[3]["records"].append(record(rid, "断面", value, question=qid, refs=refs))
        saved[3]["questions"].append(dict(human_question(qid, rid), 問い="この符号の断面を教えてください",
                                          手="3-2", 候補=["どれでもない（入力する）"], まとめる範囲=["同じ図", "同じ断面"]))
    for i, stage in enumerate(saved):
        stage["原本の指紋"] = api.stamp["fingerprint"]
        (tmp_path / f"S{i}.json").write_text(json.dumps(stage), encoding="utf-8")
    pipeline_view.make_view(tmp_path, tmp_path, "synthetic")
    summary = json.loads((tmp_path / pipeline_view.NAME).read_text(encoding="utf-8"))
    api.task.result["view_summary"] = summary
    listed = [q for q in summary["問い"] if q["段"] == "S3"]
    assert len(listed) == {"分割": 2, "上流待ち": 2, "表示上限": 20, "分割後に再び束ねる": 1}[case]
    first_count = 2 if case == "上流待ち" else 1
    assert summary["数"]["開いている問い"] == first_count
    for i, q in enumerate(reversed(listed), 1):
        result = await api.client.post(api.base + f"/questions/{q['番号']}/answer",
                                       json={**api.stamp, "revision": i, "answer": "450×600"})
        assert result.status_code == 200, result.text
        counts = result.json()["数"]
        complete = i == len(listed) and case not in ("上流待ち", "表示上限")
        assert counts["開いている問い"] == first_count - int(complete)
        assert counts["今答えられる問い"] == summary["数"]["今答えられる問い"] - (2 if together else i)
        assert counts["上流の答え待ち"] == int(case == "上流待ち")


@pytest.mark.asyncio
async def test_legacy_shared_answers_with_unknown_sizes_do_not_guess_a_ready_count(api):
    _add_question(api, "Q2")
    summary = api.task.result["view_summary"]
    summary["数"].update(束ねる前の開いている問い=5, 今答えられる問い=5,
                        絞り方={"一覧の問いが受け持つ問い": 5, "今答えられる問い": 5})
    response = await api.client.post(api.base + "/questions/Q1/answer", json={**api.stamp, "answer": "400×650"})
    assert response.status_code == 200
    counts = response.json()["数"]
    assert counts["開いている問い"] == 1
    assert "今答えられる問い" not in counts and "束ねる前の開いている問い" not in counts
    assert "一覧の問いが受け持つ問い" not in counts["絞り方"]


@pytest.mark.asyncio
async def test_reject_summary_for_replaced_drawing(api):
    api.task.result["view_summary"]["原本の指紋"] = "previous"
    assert (await api.client.get(api.base)).status_code == 409
    api.read_pdf.assert_not_awaited()
    api.db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_verify_bytes_before_showing_a_mark_or_saving_an_answer(api, monkeypatch, tmp_path):
    # 同じ保管番号の実体だけが差し替わった場合も、別図面への答えを残さない。
    path = tmp_path / "replaced.pdf"
    path.write_bytes(b"changed")
    drawing = SimpleNamespace(path=str(path), filename="replaced.pdf", mime="application/pdf")
    monkeypatch.setattr(view.DrawingService, "get_for_project", AsyncMock(return_value=drawing))
    monkeypatch.setattr(view, "_drawing_bytes", read_original)
    assert (await api.client.get(api.base + "/rows/R1/crop", params=api.stamp)).status_code == 409
    result = await api.client.post(api.base + "/questions/Q1/answer", json={**api.stamp, "answer": "1"})
    assert result.status_code == 409
    api.db.commit.assert_not_awaited()


# ---- 一欄の数字（I1）と流し直し -------------------------------------------------

from unittest.mock import Mock  # noqa: E402

from src.services.harness_v2 import rerun  # noqa: E402

SOURCE = {"通しの出力先": "/tmp/stage-out", "再生元": "/tmp/replay", "今までの人の答え": None}


def _scale_question(api, text="縮尺を教えてください"):
    summary = api.task.result["view_summary"]
    summary["問い"].append({**summary["問い"][0], "番号": "Q-S0-p1-scale-aa", "段": "S0", "問いの文": text,
                           "入力の型": "I1", "候補": [], "状態": "開いている"})
    summary["数"]["開いている問い"] = 2
    api.original = deepcopy(summary)
    return "/questions/Q-S0-p1-scale-aa/answer"


def _real_replay(folder):
    """本物の提供元から受けた答えの再生元（全部の段・質問の記録は空）。"""
    from src.services.harness_v2.pipeline_view import STAGES

    folder.mkdir(parents=True, exist_ok=True)
    for stage in STAGES:
        (folder / f"{stage}.json").write_text(json.dumps({"答える相手": "指定の提供元", "質問の記録": []},
                                                         ensure_ascii=False), encoding="utf-8")
    return folder


@pytest.fixture
def started(api, monkeypatch, tmp_path):
    # 流し直しの元のフォルダは、始める前に有無を確かめる（L9）。
    (tmp_path / "source-out").mkdir()
    monkeypatch.setitem(SOURCE, "通しの出力先", str(tmp_path / "source-out"))
    monkeypatch.setitem(SOURCE, "再生元", str(_real_replay(tmp_path / "source-replay")))
    # 開始は読取の記録の行を鍵つきで読み直す（L9）。試験では同じ記録を返す。
    monkeypatch.setattr(view, "_lock_task", AsyncMock(side_effect=lambda db, task: task))
    fake = SimpleNamespace(apply_async=Mock())
    monkeypatch.setattr(view, "run_rerun_task", fake)
    api.task.id = uuid4()
    api.dispatch = fake.apply_async
    return api


async def _save_scale(api, text="100"):
    url = api.base + _scale_question(api)
    return await api.client.post(url, json={**api.stamp, "answer": text})


@pytest.mark.asyncio
async def test_i1_text_is_saved_as_typed(api):
    response = await _save_scale(api, " 100 ")
    assert response.status_code == 200
    entry, = api.task.result["view_answers"]
    assert entry["入力"] == {"文字": "100"} and entry["番号"] == "Q-S0-p1-scale-aa"
    assert response.json()["問い"][1]["状態"] == "回答済み" and response.json()["版"] == 2
    assert rerun.answers_from_entries(api.task.result["view_answers"]) == {"Q-S0-p1-scale-aa": "100"}


@pytest.mark.asyncio
async def test_unconvertible_i1_answer_is_not_saved_and_returns_the_reason(api):
    response = await _save_scale(api, "百分の一")
    assert response.status_code == 422 and "縮尺" in response.json()["detail"]
    assert "view_answers" not in api.task.result and api.task.result["view_summary"] == api.original
    api.db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_rerun_starts_hands_off_to_background_and_reports_running(started):
    api = started
    api.task.result.update({"view_answers": [{"番号": "Q-S0-p1-scale-aa", "入力": {"文字": "100"}}],
                            rerun.SOURCE_KEY: SOURCE})
    _scale_question(api)
    api.task.result["view_summary"]["問い"][1]["状態"] = "回答済み"
    response = await api.client.post(api.base + "/rerun")
    assert response.status_code == 202
    state = response.json()["流し直し"]
    assert state["状態"] == "流し直し中" and state["流す段"] == "S0" and state["終えた時刻"] is None
    assert state["始めた時刻"] and state["理由"] is None and state["直せなかった答え"] == []
    api.dispatch.assert_called_once_with(args=(str(api.task.id), str(api.project_id), state["回"]))
    assert state["回"] and state["処理を始めた時刻"] is None
    api.guard.assert_awaited_with(api.db, api.project_id, api.org_id, write=True)
    assert (await api.client.get(api.base + "/rerun")).json()["流し直し"]["状態"] == "流し直し中"
    # 流し直し中も、まとめは前のまま返す。
    assert (await api.client.get(api.base)).json() == view.with_answer_fields(api.task.result["view_summary"])
    # 二重に始めず、409 と今の状態を返す。
    again = await api.client.post(api.base + "/rerun")
    assert again.status_code == 409 and again.json()["error"]["details"]["流し直し"]["状態"] == "流し直し中"
    assert api.dispatch.call_count == 1
    # 流し直し中は答えの保存も受けない。
    assert (await api.client.post(api.base + "/questions/Q1/answer",
                                  json={**api.stamp, "answer": "断面 A"})).status_code == 409


@pytest.mark.asyncio
async def test_stale_running_state_can_be_restarted(started):
    api = started
    _scale_question(api)
    api.task.result.update({"view_answers": [{"番号": "Q-S0-p1-scale-aa", "入力": {"文字": "100"}}],
                            rerun.SOURCE_KEY: SOURCE,
                            rerun.KEY: {"状態": "流し直し中", "始めた時刻": "2020-01-01T00:00:00+00:00"}})
    api.task.result["view_summary"]["問い"][1]["状態"] = "回答済み"
    assert (await api.client.post(api.base + "/rerun")).status_code == 202


@pytest.mark.asyncio
async def test_rerun_without_saved_answers_does_not_start(started):
    api = started
    api.task.result[rerun.SOURCE_KEY] = SOURCE
    response = await api.client.post(api.base + "/rerun")
    assert response.status_code == 409 and "答え" in response.json()["error"]["message"]
    api.dispatch.assert_not_called()
    api.db.commit.assert_not_awaited()
    assert rerun.KEY not in api.task.result


@pytest.mark.asyncio
async def test_rerun_without_any_convertible_answer_returns_the_rejected_reasons(started):
    api = started
    api.task.result.update({"view_answers": [{"番号": "Q-S0-p1-scale-aa", "入力": {"文字": "百分の一"}}],
                            rerun.SOURCE_KEY: SOURCE})
    _scale_question(api)
    api.task.result["view_summary"]["問い"][1]["状態"] = "回答済み"
    response = await api.client.post(api.base + "/rerun")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "READING_RERUN_REFUSED"
    assert response.json()["error"]["details"]["直せなかった答え"][0]["番号"] == "Q-S0-p1-scale-aa"
    api.dispatch.assert_not_called()


@pytest.mark.asyncio
async def test_rerun_without_stage_outputs_says_what_is_missing(started):
    api = started
    api.task.result["view_answers"] = [{"番号": "Q-S0-p1-scale-aa", "入力": {"文字": "100"}}]
    _scale_question(api)
    api.task.result["view_summary"]["問い"][1]["状態"] = "回答済み"
    response = await api.client.post(api.base + "/rerun")
    assert response.status_code == 409 and response.json()["error"]["message"] == rerun.NO_SOURCE
    api.dispatch.assert_not_called()


@pytest.mark.asyncio
async def test_read_only_user_cannot_start_rerun(started):
    def deny_write():
        raise HTTPException(403)

    started.app.dependency_overrides[require_member_role] = deny_write
    assert (await started.client.post(started.base + "/rerun")).status_code == 403
    started.dispatch.assert_not_called()
    started.db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_dispatch_failure_is_recorded_and_not_left_running(started):
    api = started
    api.dispatch.side_effect = RuntimeError("broker down")
    api.task.result.update({"view_answers": [{"番号": "Q-S0-p1-scale-aa", "入力": {"文字": "100"}}],
                            rerun.SOURCE_KEY: SOURCE})
    _scale_question(api)
    api.task.result["view_summary"]["問い"][1]["状態"] = "回答済み"
    assert (await api.client.post(api.base + "/rerun")).status_code == 503
    assert api.task.result[rerun.KEY]["状態"] == "失敗" and api.task.result[rerun.KEY]["理由"]


def _loop_returning(code, made=None, **extra):
    def loop(pdf, out, summary, answers, *, view_out, **kw):
        assert pdf.read_bytes() == b"%PDF" and answers == {"Q": "100"}
        if made is not None:
            view_out.mkdir(parents=True, exist_ok=True)
            (view_out / "表示用のまとめ.json").write_text(json.dumps(made, ensure_ascii=False), encoding="utf-8")
        return {"終了値": code, "流し直す段": "S0", "直せなかった答え": [], **extra}
    return loop


@pytest.fixture
def stage_dir(tmp_path):
    (tmp_path / "out").mkdir()
    _real_replay(tmp_path / "replay")
    return {**SOURCE, "通しの出力先": str(tmp_path / "out"), "再生元": str(tmp_path / "replay")}


@pytest.mark.asyncio
async def test_success_replaces_the_summary_and_raises_the_version(started, stage_dir):
    api = started
    api.task.result[rerun.KEY] = {"状態": "流し直し中", "始めた時刻": "t", "流す段": "S0"}
    before = api.task.result["view_summary"]
    new = {**deepcopy(before), "版": 1, "作った版": "newnew1", "数": {**before["数"], "開いている問い": 0}}
    outcome = rerun.execute(before, {"Q": "100"}, stage_dir, b"%PDF", before["原本の指紋"],
                            loop=_loop_returning(1, new, 直せなかった答え=[{"番号": "Z", "理由": "r"}]))
    assert outcome["状態"] == "済" and outcome["直せなかった答え"] == [{"番号": "Z", "理由": "r"}]
    api.task.result = rerun.apply_outcome(api.task.result, outcome)
    got = (await api.client.get(api.base)).json()
    assert got["版"] == before["版"] + 1 and got["作った版"] == "newnew1"
    state = (await api.client.get(api.base + "/rerun")).json()["流し直し"]
    assert state["状態"] == "済" and state["終えた時刻"] and state["始めた時刻"] == "t"


@pytest.mark.parametrize("case", ["loop_failed", "not_made", "other_drawing", "no_stage_dir"])
@pytest.mark.asyncio
async def test_failure_keeps_the_previous_summary_and_records_the_reason(started, stage_dir, case):
    api = started
    api.task.result[rerun.KEY] = {"状態": "流し直し中", "始めた時刻": "t", "流す段": "S0"}
    before = deepcopy(api.task.result["view_summary"])
    other = {**deepcopy(before), "原本の指紋": "e" * 64}
    loop = {"loop_failed": lambda *a, **k: {"終了値": 3, "理由": "S8 が終了値 2 で止まりました"},
            "not_made": _loop_returning(0, None), "other_drawing": _loop_returning(0, other),
            "no_stage_dir": _loop_returning(0, before)}[case]
    source = {**stage_dir, "通しの出力先": "/nonexistent"} if case == "no_stage_dir" else stage_dir
    outcome = rerun.execute(before, {"Q": "100"}, source, b"%PDF", before["原本の指紋"], loop=loop)
    assert outcome["状態"] == "失敗" and outcome["理由"]
    api.task.result = rerun.apply_outcome(api.task.result, outcome)
    assert (await api.client.get(api.base)).json() == before
    state = (await api.client.get(api.base + "/rerun")).json()["流し直し"]
    assert state["状態"] == "失敗" and state["理由"] == outcome["理由"]


# ---- 型ごとの欄（I6 の審査・I3 の自由記入） ---------------------------------------

REVIEW_SHAPE = {"選んだ": ["直す", "このままでよい"], "理由": "空は受けない"}


def _add_question(api, number, **fields):
    summary = api.task.result["view_summary"]
    summary["問い"].append({**summary["問い"][0], "番号": number, "状態": "開いている", **fields})
    summary["数"]["開いている問い"] = len(summary["問い"])
    api.original = deepcopy(summary)
    return api.base + f"/questions/{number}/answer"


def _review(api, number="Q-S4-review", **fields):
    return _add_question(api, number, **{"段": "S4", "問いの文": "審査の指摘を確かめてください", "入力の型": "I6",
                                         "候補": ["直す", "このままでよい"], "受ける形": REVIEW_SHAPE, **fields})


def _not_saved(api):
    assert "view_answers" not in api.task.result and api.task.result["view_summary"] == api.original
    api.db.commit.assert_not_awaited()


@pytest.mark.parametrize("chosen", ["このままでよい", "直す"])
@pytest.mark.asyncio
async def test_review_choice_and_reason_are_saved_as_the_pipeline_answer(api, chosen):
    url = _review(api)
    fields = {"選んだ": chosen, "理由": " 図面の寸法と記録が合う "}
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["版"] == 2 and body["問い"][1]["状態"] == "回答済み"
    assert body["問い"][1]["答え"] == {"選んだ": chosen, "理由": "図面の寸法と記録が合う"}
    entry, = api.task.result["view_answers"]
    assert entry["入力"] == {"選んだ": chosen, "理由": "図面の寸法と記録が合う"}
    assert entry["通しの答え"] == entry["入力"]
    # 流し直しは保存した入力を同じ変換に通す。保存した答えと通しへ渡す答えは食い違わない。
    answers = rerun.answers_from_entries(api.task.result["view_answers"])
    assert answers == {"Q-S4-review": entry["入力"]}
    from src.services.harness_v2.view_answers import convert_view_answers
    assert convert_view_answers(body, answers)["答え"] == {"Q-S4-review": entry["通しの答え"]}


@pytest.mark.parametrize(("payload", "reason"), [
    ({"answer": "このままでよい"}, "理由"),
    ({"fields": {"選んだ": "このままでよい", "理由": "  "}}, "理由"),
    ({"fields": {"選んだ": "保留", "理由": "わからない"}}, "直す"),
    ({"fields": {"選んだ": "直す", "理由": "梁せいが違う", "文字": "900"}}, "選択と理由"),
])
@pytest.mark.asyncio
async def test_review_without_choice_or_reason_is_not_saved(api, payload, reason):
    url = _review(api)
    response = await api.client.post(url, json={**api.stamp, **payload})
    assert response.status_code == 422 and reason in response.json()["detail"]
    _not_saved(api)


@pytest.mark.asyncio
async def test_s10_fix_that_needs_a_corrected_value_stays_open_with_the_reason(api):
    shape = {**REVIEW_SHAPE, "訂正した答え": {"選んだ": ["柱"]}}
    url = _review(api, "Q-S10-manage", 段="S10", 問いの文="この答えを反映する箇所を確かめてください",
                  受ける形=shape)
    response = await api.client.post(url, json={**api.stamp, "fields": {"選んだ": "直す", "理由": "柱ではない"}})
    assert response.status_code == 422 and "訂正した答え" in response.json()["detail"]
    _not_saved(api)
    keep = await api.client.post(url, json={**api.stamp, "fields": {"選んだ": "このままでよい", "理由": "記録どおり"}})
    assert keep.status_code == 200
    assert api.task.result["view_answers"][0]["通しの答え"] == {"選んだ": "このままでよい", "理由": "記録どおり"}


@pytest.mark.asyncio
async def test_free_text_choice_is_converted_before_saving(api):
    number = "Q-S1-drawing-p1-untitled"
    url = _add_question(api, number, 段="S1", 問いの文="図名の確認", 候補=["図「断面」の一部", "別の図（図名を教える）"])
    fields = {"選んだ": "別の図（図名を教える）", "文字": "基礎伏図"}
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 200, response.text
    entry, = api.task.result["view_answers"]
    assert entry["入力"] == fields and entry["通しの答え"] == fields
    assert rerun.answers_from_entries(api.task.result["view_answers"]) == {number: fields}


@pytest.mark.parametrize(("stage", "label", "choices", "fields"), [
    ("S5", "この四角は何ですか", ["柱", "どれでもない"], {"選んだ": "どれでもない", "文字": "壁柱"}),
    ("S4", "この線に付く符号を確かめてください", ["G1", "どれでもない（入力する）"],
     {"選んだ": "どれでもない（入力する）", "文字": "G2"}),
])
@pytest.mark.asyncio
async def test_free_text_the_stage_would_drop_is_refused_and_stays_open(api, stage, label, choices, fields):
    url = _add_question(api, "Q-free", 段=stage, 問いの文=label, 候補=choices)
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 422 and "候補から選んでください" in response.json()["detail"]
    _not_saved(api)


@pytest.mark.parametrize("fields", [{"選んだ": "このままでよい", "理由": "x"}, {"選んだ": "直す", "理由": "x"}])
@pytest.mark.asyncio
async def test_management_question_is_not_closed_from_the_customer_screen(api, fields):
    url = _review(api, "Q-S8-gate", 段="S8", 問いの文="S8 の出口の門で止めました（x 1）。直しますか", 宛て="管理")
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 403 and "管理者" in response.json()["detail"]
    _not_saved(api)


@pytest.mark.asyncio
async def test_old_free_text_answer_is_saved_with_the_same_conversion(api):
    response = await api.client.post(api.base + "/questions/Q1/answer", json={**api.stamp, "answer": "400×650"})
    assert response.status_code == 200
    entry, = api.task.result["view_answers"]
    assert entry["入力"] == {"選んだ": "どれでもない（入力する）", "文字": "400×650"}
    assert entry["通しの答え"] == {"文字": "400×650"}


@pytest.mark.parametrize("fields", [
    {"選んだ": "どれでもない（入力する）", "文字": "矩形"},  # 断面の寸法として読めない
    {"文字": "庇"},                                  # 外形の種類は候補の選択だけ
])
@pytest.mark.asyncio
async def test_free_text_that_the_receiver_cannot_take_returns_the_reason(api, fields):
    if "選んだ" in fields:
        url = api.base + "/questions/Q1/answer"
    else:
        url = _add_question(api, "Q-S6-kind", 段="S6", 問いの文="この外形の種類を確かめてください", 候補=["庇", "バルコニー"])
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 422 and response.json()["detail"]
    _not_saved(api)


@pytest.mark.parametrize("payload", [
    {},
    {"answer": "400×650", "fields": {"文字": "400×650"}},
    {"fields": {"選んだ": " ", "文字": ""}},
    {"fields": {"選んだ": "直す", "訂正": "x"}},
])
@pytest.mark.asyncio
async def test_answer_or_fields_must_be_given_alone(api, payload):
    response = await api.client.post(api.base + "/questions/Q1/answer", json={**api.stamp, **payload})
    assert response.status_code == 422
    _not_saved(api)


@pytest.mark.asyncio
async def test_fields_check_the_drawing_and_version_first(api):
    url = _review(api)
    stale = {**api.stamp, "revision": 2, "fields": {"選んだ": "このままでよい", "理由": "合う"}}
    assert (await api.client.post(url, json=stale)).status_code == 409
    _not_saved(api)


# ---- 数値の欄・手拾い（I7）・線の対の行き先 ------------------------------------------

MANUAL_PLACE = {"図番": "S-3", "通り": "有る", "切り出し": "無い", "証明の不足": ["場所"]}


def _manual(api):
    return _add_question(api, "Q-S11-m1", 段="S11", 問いの文="手拾いした数量と計算式を入力してください",
                         入力の型="I7", 候補=[], 手拾いの場所=MANUAL_PLACE,
                         受ける形={"数量": "数", "単位": ["㎡", "m³"], "根拠": {"図番": "図番", "計算式": "数式"}})


def _line(api, candidates=("G1",)):
    return _add_question(api, "Q-S8-line-p1", 段="S8", 問いの文="この線の対の行き先を確かめてください",
                         候補=["部材", "部材でない（理由を入力）", "どれでもない"], 部材の候補=list(candidates))


def _grid_question(api):
    return _add_question(api, "Q-S2-p1-grid-unsupported-1", 段="S2", 問いの文="この線を通り芯に使いますか",
                         候補=["使う（名前を入力する）", "使わない"])


@pytest.mark.parametrize(("fields", "expected"), [
    ({"選んだ": "使う（名前を入力する）", "文字": "Ｘ１"}, {"選んだ": "使う（名前を入力する）", "文字": "X1"}),
    ({"選んだ": "使わない"}, {"選んだ": "使わない"}),
])
@pytest.mark.asyncio
async def test_grid_candidate_shows_the_field_and_saves_both_choices(api, fields, expected):
    url = _grid_question(api)
    response = await api.client.get(api.base)
    assert response.json()["問い"][1]["答える欄"] == {
        "種類": "通り芯", "使う": "使う（名前を入力する）", "使わない": "使わない"}
    assert api.task.result["view_summary"] == api.original

    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 200, response.text
    assert response.json()["問い"][1]["状態"] == "回答済み"
    entry, = api.task.result["view_answers"]
    assert entry["入力"] == fields and entry["通しの答え"] == expected


@pytest.mark.parametrize(("fields", "reason"), [
    ({"選んだ": "使う（名前を入力する）"}, "名前を入力"),
    ({"選んだ": "使う（名前を入力する）", "文字": "見本の文字"}, "名前を入力"),
    ({"選んだ": "使わない", "文字": "Y1"}, "使わない線"),
    ({"選んだ": "どれでもない", "文字": "Y1"}, "使うかどうか"),
])
@pytest.mark.asyncio
async def test_grid_candidate_rejects_invalid_answers_without_saving(api, fields, reason):
    url = _grid_question(api)
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 422 and reason in response.json()["detail"]
    _not_saved(api)


@pytest.mark.asyncio
async def test_summary_shows_the_answer_field_without_changing_the_saved_record(api):
    _scale_question(api)
    _manual(api)
    body = (await api.client.get(api.base)).json()
    fields = {q["番号"]: q.get("答える欄") for q in body["問い"]}
    assert fields["Q1"] is None
    assert fields["Q-S0-p1-scale-aa"]["単位"] == "分母"
    assert fields["Q-S11-m1"]["要る欄"] == ["数量", "単位", "図番", "計算式", "切り出し"]
    assert api.task.result["view_summary"] == api.original


@pytest.mark.asyncio
async def test_manual_quantity_with_formula_is_saved_as_the_pipeline_answer(api):
    url = _manual(api)
    fields = {"数量": "12.36", "単位": "㎡", "図番": "S-3", "計算式": "3.5×3.53", "切り出し": "S-3 右下の階段"}
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["問い"][1]["状態"] == "回答済み" and body["問い"][1]["答える欄"]["種類"] == "手拾い"
    entry, = api.task.result["view_answers"]
    assert entry["入力"] == fields and entry["入力の形"] == "欄"
    assert entry["通しの答え"] == {"数量": 3.5 * 3.53, "単位": "㎡", "根拠": {
        "図番": "S-3", "計算式": "3.5×3.53", "切り出し": {"画像の参照": "S-3 右下の階段"}}}
    assert "答える欄" not in api.task.result["view_summary"]["問い"][1]


@pytest.mark.parametrize(("fields", "reason"), [
    ({"数量": "12", "単位": "㎡", "計算式": "12", "切り出し": "x"}, "図番"),
    ({"数量": "12", "単位": "㎡", "図番": "S-3", "計算式": "3×5", "切り出し": "x"}, "合いません"),
    ({"数量": "12", "単位": "㎡", "図番": "S-3", "計算式": "12"}, "切り出しを入力"),
])
@pytest.mark.asyncio
async def test_manual_quantity_the_stage_would_drop_stays_open_with_the_reason(api, fields, reason):
    url = _manual(api)
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 422 and reason in response.json()["detail"]
    _not_saved(api)


@pytest.mark.parametrize(("fields", "expected"), [
    ({"選んだ": "部材", "部材の番号": "G1"}, {"選んだ": "部材", "部材の番号": "G1"}),
    ({"選んだ": "部材でない（理由を入力）", "文字": "仮設の線"}, {"選んだ": "部材でない（理由を入力）", "文字": "仮設の線"}),
])
@pytest.mark.asyncio
async def test_line_destination_is_saved_as_the_pipeline_answer(api, fields, expected):
    url = _line(api)
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 200, response.text
    assert api.task.result["view_answers"][0]["通しの答え"] == expected


@pytest.mark.parametrize("fields", [{"選んだ": "部材", "部材の番号": "G2"}, {"選んだ": "部材でない（理由を入力）"}])
@pytest.mark.asyncio
async def test_line_destination_off_the_candidates_or_without_reason_stays_open(api, fields):
    url = _line(api)
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 422 and response.json()["detail"]
    _not_saved(api)



@pytest.mark.asyncio
async def test_rerun_start_writes_onto_the_locked_latest_record(started):
    """付ける命令が同時に書いた流し直しの元を、開始の古い辞書で消さない（L9）。"""
    api = started
    _scale_question(api)
    api.task.result.update({"view_answers": [{"番号": "Q-S0-p1-scale-aa", "入力": {"文字": "100"}}],
                            rerun.SOURCE_KEY: SOURCE})
    api.task.result["view_summary"]["問い"][1]["状態"] = "回答済み"
    newer = {**SOURCE, "書いた時刻": "後から付けた"}
    latest = SimpleNamespace(id=api.task.id, result={**deepcopy(api.task.result), rerun.SOURCE_KEY: newer})
    view._lock_task.side_effect = None
    view._lock_task.return_value = latest
    assert (await api.client.post(api.base + "/rerun")).status_code == 202
    assert latest.result[rerun.SOURCE_KEY] == newer and latest.result[rerun.KEY]["状態"] == "流し直し中"


# ---- 第9段の小口・読み直し、第2段の階ごとの高さ、候補の無い審査（L3） ----------------------------

@pytest.mark.asyncio
async def test_s9_ends_edge_and_member_are_saved_as_the_pipeline_answer(api):
    edge = [[0, 0], [1000, 0]]
    url = _add_question(api, "Q-S9-ends", 段="S9", 問いの文="小口と接する辺を確かめてください",
                        候補=["小口", "部材に接する", "地盤に接する", "どれでもない"],
                        選べる辺=[{"辺": edge, "接する物": "不明", "接する部材の候補": ["S6-m2"]}])
    body = (await api.client.get(api.base)).json()
    assert body["問い"][1]["答える欄"]["種類"] == "小口の辺"
    response = await api.client.post(url, json={**api.stamp, "fields": {"選んだ": "部材に接する", "辺": "1", "接する部材": "S6-m2"}})
    assert response.status_code == 200, response.text
    assert api.task.result["view_answers"][0]["通しの答え"] == {"選んだ": "部材に接する", "辺": edge, "接する部材": "S6-m2"}


@pytest.mark.asyncio
async def test_s9_reread_takes_a_recorded_candidate_but_not_free_text(api):
    url = _add_question(api, "Q-S9-reread", 段="S9", 問いの文="読み直した所の値を確かめてください",
                        候補=[{"幅": 400, "せい": 650}, "どれでもない"], 採れる候補=[0])
    free = await api.client.post(url, json={**api.stamp, "fields": {"選んだ": "どれでもない", "文字": "450"}})
    assert free.status_code == 422 and "候補に無い値" in free.json()["detail"]
    _not_saved(api)
    response = await api.client.post(url, json={**api.stamp, "fields": {"候補の番号": "1"}})
    assert response.status_code == 200, response.text
    assert api.task.result["view_answers"][0]["通しの答え"] == {"選んだ": {"幅": 400, "せい": 650}}


@pytest.mark.asyncio
async def test_floor_heights_are_saved_per_floor_and_wrong_order_stays_open(api):
    url = _add_question(api, "Q-S2-height-A-floors", 段="S2", 問いの文="棟 A の各階の FL", 入力の型="I1",
                        候補=["1FL", "2FL"], ほかの階の高さ_mm={"3FL": 8000})
    bad = await api.client.post(url, json={**api.stamp, "fields": {"階ごと": {"1FL": "0", "2FL": "9000"}}})
    assert bad.status_code == 422 and "下の階より大きく" in bad.json()["detail"]
    _not_saved(api)
    response = await api.client.post(url, json={**api.stamp, "fields": {"階ごと": {"1FL": "0", "2FL": "4000"}}})
    assert response.status_code == 200, response.text
    entry, = api.task.result["view_answers"]
    assert entry["入力"] == {"階ごと": {"1FL": "0", "2FL": "4000"}}
    assert entry["通しの答え"] == {"高さ_mm": {"1FL": 0, "2FL": 4000}}


@pytest.mark.asyncio
async def test_review_without_candidates_is_answered_with_choice_and_reason(api):
    url = _add_question(api, "Q-S1-p-review-f1", 段="S1", 問いの文="リストの頁が無い", 入力の型="I6", 候補=[],
                        受ける形={"選んだ": ["直す", "このままでよい"], "理由": "空は受けない"})
    body = (await api.client.get(api.base)).json()
    assert body["問い"][1]["答える欄"] == {"種類": "審査", "候補": ["直す", "このままでよい"]}
    response = await api.client.post(url, json={**api.stamp, "fields": {"選んだ": "このままでよい", "理由": "別冊で受領"}})
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_crop_frame_header_maps_pixels_back_to_paper_points(api):
    from src.services.harness_v2 import q8_view

    response = await api.client.get(api.base + "/questions/Q1/crop", params=api.stamp)
    assert response.status_code == 200
    frame = json.loads(response.headers["x-crop-frame"])
    assert frame["box_pt"] == [80, 80, 180, 160]
    with Image.open(BytesIO(response.content)) as image:
        assert [image.width, image.height] == frame["size_px"]
        rgb = image.convert("RGB")
        black = [(x, y) for y in range(rgb.height) for x in range(rgb.width) if max(rgb.getpixel((x, y))) < 50]
    # 黒い四角は紙の (116, 116)-(124, 124)。画素の中心を同じ式で紙に戻すと (120, 120)。
    center = [sum(p[i] for p in black) / len(black) + 0.5 for i in (0, 1)]
    assert q8_view.paper_of(frame, center) == pytest.approx([120, 120], abs=0.5)


PICK_MATERIAL = {"図の範囲_紙pt": [0, 0, 400, 400], "縮尺_mm_per_紙pt": 10, "交点_紙pt": [[100, 100]],
                 "交点の許容_mm": 20.0, "交点の確認_mm": 600.0, "交点の外": False, "四角_紙pt": []}


def _pick(api, number="Q-S5-grid"):
    return _add_question(api, number, **{"段": "S5", "手": "5-1", "問いの文": "この符号が載る通りの交点を図で指してください",
                                         "入力の型": "I2", "候補": [], "受ける形": {"点_紙pt": "確かめた通り芯の交点"},
                                         "指す材料": PICK_MATERIAL})


@pytest.mark.asyncio
async def test_pointed_crossing_is_saved_and_the_field_carries_the_material(api):
    url = _pick(api)
    shown = (await api.client.get(api.base)).json()["問い"][1]
    assert shown["答える欄"] == {"種類": "図の点", "材料": PICK_MATERIAL}
    response = await api.client.post(url, json={**api.stamp, "fields": {"点_紙pt": [100.5, 99.8]}})
    assert response.status_code == 200, response.text
    entry, = api.task.result["view_answers"]
    assert entry["入力"] == {"点_紙pt": [100.5, 99.8]} and entry["通しの答え"] == {"点_紙pt": [100.5, 99.8]}


@pytest.mark.parametrize("fields, reason", [
    ({"点_紙pt": [150, 100]}, "交点を一つ指して"),
    ({"点_紙pt": [500, 100]}, "図の範囲の外"),
])
@pytest.mark.asyncio
async def test_pointed_answer_the_stage_would_drop_is_not_saved(api, fields, reason):
    url = _pick(api)
    response = await api.client.post(url, json={**api.stamp, "fields": fields})
    assert response.status_code == 422 and reason in response.json()["detail"]
    _not_saved(api)


@pytest.mark.asyncio
async def test_pointed_answer_shape_is_checked_at_the_entrance(api):
    url = _pick(api)
    response = await api.client.post(url, json={**api.stamp, "fields": {"点_紙pt": [1, 2, 3]}})
    assert response.status_code == 422
    _not_saved(api)
