"""壁の答えから作れなかった区間の記録と見張り（段A の A-5・2026-11-19）。

独立期待値は手計算: 両端の通りの間 6.0m・階の高さ 4.0m → 上限 6.0 × 4.0 × 2 面 = 48.0㎡。既にある壁と合わない区間は
答えの形の覆わない所の片面 3.51㎡ × 2 面 = 7.02㎡。区間か階の高さが分からない物は量が不明（数だけ）。
"""
from uuid import uuid4

import pytest

from src.db.models import Floor, Project
from src.services.watches.wall_answer_asks import (NO_BAND, SETTING_ASKS, UNMATCHED, ask_upper_m2, record_from,
                                                   wall_answer_ask_findings)

K1 = "f2|Y1|X1|X2"
K2 = "f2|Y2|X1|X2"
K3 = "f3|Y1|X1|X2"


def _ask(key, code="no_column_face", span=6.0, story=4.0, **extra):
    return {"key": key, "floor_id": key.split("|")[0], "code": code, "reason": "区間の端に柱の面が無い",
            "span_m": span, "story_m": story, **extra}


@pytest.mark.parametrize("ask,want", [
    (_ask(K1), 48.0),
    (_ask(K1, code="existing_wall", cover={"missing_m2": 3.51, "target_m2": 10.0}), 7.02),
    (_ask(K1, span=None), None),
    (_ask(K1, story=None), None),
    (_ask(K1, span=0.0), None),
])
def test_upper_estimate_is_span_times_story_times_two_faces(ask, want):
    assert ask_upper_m2(ask) == want


def test_record_groups_by_floor_and_reason_and_keeps_unmatched_answers():
    plan = {"asks": [_ask(K1), _ask(K2, span=None), _ask(K3, code="no_model_grid", span=None)],
            "unmatched": ["f2|Y9|X1|X2"]}
    got = record_from(plan)
    groups = {(g["floor_id"], g["code"]): g for g in got["groups"]}
    assert set(groups) == {("f2", "no_column_face"), ("f3", "no_model_grid"), ("f2", UNMATCHED)}
    two = groups[("f2", "no_column_face")]
    assert (two["count"], two["sized"], two["high_m2"], two["keys"]) == (2, 1, 48.0, [K1, K2])
    assert groups[("f2", UNMATCHED)]["count"] == 1 and groups[("f2", UNMATCHED)]["sized"] == 0
    # 指紋は区間の組で変わる（答えた疑いを、区間が変わったら出し直す）
    fewer = record_from({"asks": [_ask(K1)], "unmatched": []})
    assert fewer["groups"][0]["fingerprint"] != two["fingerprint"]
    assert record_from({"asks": [], "unmatched": []}) is None


def test_findings_ask_per_floor_and_reason_with_the_upper_estimate():
    plan = {"asks": [_ask(K1), _ask(K2, span=None)], "unmatched": ["f2|Y9|X1|X2"]}
    settings = {SETTING_ASKS: record_from(plan)}
    found, checks = wall_answer_ask_findings(settings, [{"id": "f2", "name": "2F"}])
    by = {s.key: s for s in found}
    sized = by["wall_answer_asks:f2:no_column_face"]
    # 量は合計に足さない（地上の壁の見張りと二重に数えない）。見込みは量の欄の文に出す
    assert (sized.low_m2, sized.high_m2, sized.handling) == (None, None, "ask")
    assert sized.amount_note == "見込みの上限 約48㎡（合計に足さない）" and "48㎡" in sized.evidence
    assert "2 件" in sized.evidence and "残り 1 件は量が分からない" in sized.evidence
    assert "Y1 X1-X2" in sized.evidence and sized.title == "2Fの壁の答えから作れなかった区間"
    lost = by[f"wall_answer_asks:f2:{UNMATCHED}"]
    assert lost.high_m2 is None and lost.amount_note is None and "今の区間に無い" in lost.title
    assert checks[0]["result"] == "suspect" and checks[0]["target"] == "区間 3 件"
    assert wall_answer_ask_findings({}, []) == ([], [])


def test_no_band_sections_are_sized_and_ask_for_the_wall_thickness():
    """伏図に帯が無いが区間の分かる答え（2026-11-22 C5）は、前の「今の区間に無い」と違い量の見込みが出て、厚さを聞く"""
    from src.services.wall_answer_sync import NO_BAND as SYNC_NO_BAND

    assert NO_BAND == SYNC_NO_BAND
    plan = {"asks": [_ask(K1, code=NO_BAND)], "unmatched": []}
    found, _ = wall_answer_ask_findings({SETTING_ASKS: record_from(plan)}, [{"id": "f2", "name": "2F"}])
    (one,) = found
    assert one.key == f"wall_answer_asks:f2:{NO_BAND}" and one.amount_note == "見込みの上限 約48㎡（合計に足さない）"
    assert "厚さ" in one.question and "今の区間に無い" not in one.title
    from src.services.watches.pickup import WALL_ASK_ROWS
    assert WALL_ASK_ROWS[NO_BAND] == "P-W2"            # 拾いの一覧では壁の厚さの行の不明
    from src.services.wall_answer_sync import SHORT_BAND
    part = {"asks": [_ask(K1, code=SHORT_BAND)], "unmatched": []}
    (short,), _ = wall_answer_ask_findings({SETTING_ASKS: record_from(part)}, [{"id": "f2", "name": "2F"}])
    assert "一部" in short.question and "厚さ" in short.question


async def test_project_settings_update_cannot_write_or_drop_the_ask_record(
        client, async_db_session, test_organization, test_user, auth_cookies):
    db = async_db_session
    record = record_from({"asks": [_ask(K1)], "unmatched": []})
    project = Project(id=uuid4(), name="壁の記録", organization_id=test_organization.id, created_by=test_user.id,
                      settings={SETTING_ASKS: record})
    db.add_all([project, Floor(id=uuid4(), project_id=project.id, name="2F", elevation=4.0)])
    await db.commit()
    for sent in ({SETTING_ASKS: None}, {SETTING_ASKS: {"groups": []}}, {"safety_factor": 1.1}):
        response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert response.status_code == 200, response.text
        await db.refresh(project)
        assert project.settings[SETTING_ASKS] == record, sent


def test_walls_kept_while_the_drawing_record_is_stale_are_asked_to_reread():
    """図面の記録が古い・無い間に据え置いた答えの壁（2026-11-21 C1 (2)）は、量を足さずに「読み直してから計算し直す」を聞く。
    前の読みの値で数えていることを根拠の文に書く（不足ではないので見込みの上限を出さない）"""
    from src.services.watches.wall_answer_asks import STALE

    plan = {"asks": [], "unmatched": [], "stale": [{"id": "w1", "key": K1, "drawing_id": "d1"},
                                                   {"id": "w2", "key": K2, "drawing_id": None}]}
    record = record_from(plan)
    (group,) = record["groups"]
    assert (group["code"], group["count"], group["sized"], group["high_m2"]) == (STALE, 2, 0, 0.0)
    found, checks = wall_answer_ask_findings({SETTING_ASKS: record}, [{"id": "f2", "name": "2F"}])
    (stale,) = found
    assert stale.key == f"wall_answer_asks:f2:{STALE}" and stale.handling == "ask"
    assert (stale.low_m2, stale.high_m2, stale.amount_note) == (None, None, None)
    assert "据え置" in stale.title and "前の読み" in stale.evidence and "2 件" in stale.evidence
    assert "見込みの上限" not in stale.evidence and "読み直" in stale.question
    assert {o.value for o in stale.options} >= {"reread", "later"}
    assert checks[0]["target"] == "区間 0 件・据え置き 2 件" and checks[0]["result"] == "suspect"
