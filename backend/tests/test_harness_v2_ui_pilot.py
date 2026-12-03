"""開発用の柱を承認するまで提出用数量に進まない。"""

import hashlib
import json
from io import BytesIO

import pytest
from reportlab.pdfgen.canvas import Canvas

from src.services.harness_v2 import ui_pilot


@pytest.fixture
def sample(tmp_path):
    stream = BytesIO()
    pdf = Canvas(stream, pagesize=(360, 280), invariant=True)
    pdf.drawString(64, 200, "C-PILOT 500 x 600 H=3000")
    pdf.rect(65, 120, 50, 60)
    pdf.showPage()
    pdf.save()
    content = stream.getvalue()
    reply = tmp_path / "answer.json"
    reply.write_text(json.dumps({
        "sha256": hashlib.sha256(content).hexdigest(),
        "symbol": "C-PILOT",
        "width_mm": 500,
        "depth_mm": 600,
        "height_mm": 3000,
        "x_mm": 250,
        "y_mm": 300,
        "bottom_mm": 0,
        "isolated": True,
        "source_text": "C-PILOT 500 x 600 H=3000",
    }))
    return content, reply


def test_candidate_unknown_correction_and_fresh_calculation(sample):
    content, reply = sample
    pilot = ui_pilot.read_column("合成図.pdf", content, reply, "1F")
    assert pilot["source"]["状態"] == "仮"
    assert pilot["source"]["根拠の位置"]["紙の上の位置"]["bbox_pt"]
    assert pilot["source"]["頼った値"] == [pilot["evidence"]["番号"]]
    assert ui_pilot.calculate(pilot)["値"]["㎡"] == 6.6
    assert not ui_pilot.can_submit(pilot, ui_pilot.calculate(pilot))
    assert ui_pilot.reports(pilot, ui_pilot.calculate(pilot))["提出用"]["表紙"]["仮"] == 1

    held = ui_pilot.answer(pilot, ui_pilot.Answer(revision=1, action="unknown", reason="高さを照合中"), "user")
    assert ui_pilot.calculate(held)["値"]["㎡"] is None
    assert held["source"]["理由"] == "高さを照合中"
    assert not ui_pilot.can_submit(held, ui_pilot.calculate(pilot))

    corrected = ui_pilot.answer(held, ui_pilot.Answer(
        revision=2, action="correct", reason="断面を訂正", width_mm=550, depth_mm=600, height_mm=3000,
    ), "user")
    assert corrected["source"]["状態"] == "仮"
    assert corrected["history"][0]["source"]["値"]["断面_mm"] == [500, 600]
    assert not ui_pilot.can_submit(corrected, ui_pilot.calculate(corrected))
    approved = ui_pilot.answer(corrected, ui_pilot.Answer(revision=3, action="confirm"), "user")
    quantity = ui_pilot.calculate(approved)
    assert quantity["値"]["㎡"] == 6.9
    assert quantity["値"]["m³"] == 0.99
    assert ui_pilot.can_submit(approved, quantity)
    assert not ui_pilot.can_submit(approved, ui_pilot.calculate(corrected))
    with pytest.raises(ValueError, match="開き直"):
        ui_pilot.answer(approved, ui_pilot.Answer(revision=3, action="confirm"), "user")


def test_other_drawing_cannot_reuse_sample_answer(sample):
    content, reply = sample
    with pytest.raises(ValueError, match="対応する開発用"):
        ui_pilot.read_column("別の図.pdf", content + b"changed", reply, "1F")


def test_incomplete_candidate_stays_unknown(sample):
    content, reply = sample
    data = json.loads(reply.read_text())
    data["height_mm"] = None
    reply.write_text(json.dumps(data))
    pilot = ui_pilot.read_column("合成図.pdf", content, reply, "1F")
    assert pilot["source"]["状態"] == "不明"
    assert ui_pilot.calculate(pilot)["値"]["㎡"] is None
    with pytest.raises(ValueError, match="寸法"):
        ui_pilot.answer(pilot, ui_pilot.Answer(revision=1, action="confirm"), "user")


@pytest.mark.asyncio
async def test_pilot_is_opt_in_and_scoped_to_the_project_and_organization(
    real_client, auth_cookies, other_auth_cookies, monkeypatch,
):
    from uuid import UUID

    from src.config import settings

    real_client.cookies.update(auth_cookies)
    first = await real_client.post("/api/projects", json={"name": "開発用"})
    second = await real_client.post("/api/projects", json={"name": "通常用"})
    assert first.status_code == second.status_code == 200
    project_id, other_id = first.json()["id"], second.json()["id"]
    base = f"/api/projects/{project_id}/reading-v2-pilot"
    assert (await real_client.get(base)).status_code == 404

    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "MIGRATION_ENV", "development")
    monkeypatch.setattr(settings, "READING_V2_PILOT_PROJECT", UUID(project_id))
    monkeypatch.setattr(settings, "READING_V2_PILOT_REPLY", "/sample/reply.json")
    assert (await real_client.get(base)).json() == {"reading": None, "pilot": None}
    assert (await real_client.get(f"/api/projects/{project_id}")).json()["reading_v2_pilot"] is True
    assert (await real_client.get(f"/api/projects/{other_id}")).json()["reading_v2_pilot"] is False
    assert (await real_client.get(f"/api/projects/{other_id}/reading-v2-pilot")).status_code == 404

    real_client.cookies.update(other_auth_cookies)
    assert (await real_client.get(base)).status_code == 404
    assert (await real_client.post(f"{base}/answer", json={"revision": 1, "action": "confirm"})).status_code == 404

    real_client.cookies.update(auth_cookies)
    monkeypatch.setattr(settings, "DEBUG", False)
    assert (await real_client.get(base)).status_code == 404
