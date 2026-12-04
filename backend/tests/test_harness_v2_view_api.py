"""図面の表示と回答保存を、合成した図面と処理記録で HTTP から確かめる。"""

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

from src.api import reading_v2_view as view
from src.api.deps import get_current_org_id, get_db, require_member_role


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
            "番号": "Q1", "段": "S3", "問いの文": "断面を教えてください", "理由": "断面が決まらない",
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
    app.include_router(view.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_org_id] = lambda: org_id
    app.dependency_overrides[require_member_role] = lambda: SimpleNamespace(id=user_id)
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
    payload = {**api.stamp, "answer": "幅 400 mm、せい 650 mm"}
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
    question.update({"状態": "直す待ち", "候補": ["断面 A", "断面 B"]})
    summary["問い"].append({**question, "番号": "Q2", "状態": "人の確認待ち"})
    summary["数"]["開いている問い"] = 2
    url = api.base + "/questions/Q1/answer"
    assert (await api.client.post(url, json={**api.stamp, "answer": "断面 C"})).status_code == 422
    result = await api.client.post(url, json={**api.stamp, "answer": "断面 B"})
    assert result.status_code == 200
    assert result.json()["数"]["開いている問い"] == 1
    receipt, = api.task.result["view_answers"]
    assert receipt["入力"] == {"選んだ": "断面 B"}
    assert receipt["版"] == api.stamp["revision"]
    assert receipt["原本の指紋"] == api.stamp["fingerprint"]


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
