"""同階の伏図・範囲・原図差し替えを区別する。合成データだけを使う。"""
from uuid import uuid4

import pytest

from src.api import reading_review
from src.db.models import Drawing, Floor, Member
from src.services.import_sources import ImportSource
from src.services.jww_preprocess_service import JWW_MAGIC
from src.services.reading_overlaps import find_overlaps
from src.services.reading_sources import ReviewSource
from tests.test_jww_preprocess import FakeDrawing
from tests.test_reading_review_unplaced_api import _project, _read, _url, box, page_text, word  # noqa: F401


def column(id_, **overrides):
    return {
        "id": id_, "name": "C1", "type": "COL", "floor_id": "f",
        "width": .6, "depth": .7, "height": 3., "pos_x": 0., "pos_y": 0., "pos_z": 1.5,
        "source_page": 1, "source_drawing_id": "a", "source_bbox": [.1, .1, .13, .14],
        **overrides,
    }


def test_nearly_coincident_columns_and_a_new_name_on_another_drawing():
    one = column("1")
    almost = column("2", name="Ｃ１", pos_x=.05, height=3.1)
    renamed = column("3", name="C2", source_drawing_id="other")
    results = find_overlaps([renamed, almost, one])
    assert len(results) == 1
    assert results[0]["member_ids"] == ["1", "2", "3"] and results[0]["basis"] == "model"
    assert "90%" in results[0]["reason"]


@pytest.mark.parametrize("patch", [
    {"floor_id": "g"}, {"type": "WAL"}, {"is_deleted": True}, {"pos_z": 4.5},
    {"pos_x": 1.0, "source_page": 2}, {"pos_y": .8, "source_drawing_id": "other"},
    {"parent_member_id": "1"}, {"source_bbox": [.7, .7, .75, .75]},
    {"source_bbox": None, "width": 0}, {"source_bbox": None, "depth": float("nan")},
    {"source_bbox": None, "ai_extracted": {"position_unresolved": {"axes": ["x"], "pos_x": 0}}},
])
def test_different_or_missing_evidence_is_not_a_duplicate(patch):
    assert not find_overlaps([column("1"), column("2", **patch)])


def test_identical_drawing_content_with_another_storage_id_supports_a_second_read():
    provenance = {"reading_observation": {"source": {"content_sha256": "a" * 64}}}
    one = column("a", ai_extracted=provenance)
    other = column("b", ai_extracted=provenance, pos_x=100, source_drawing_id="b")
    assert [i["basis"] for i in find_overlaps([one, other])] == ["drawing"]
    assert not find_overlaps([one, {**other, "name": "c1"}])
    assert not find_overlaps([one, {**other, "ai_extracted": {}}])
    assert not find_overlaps([one, {**other, "source_bbox": [-1, .2, .3, .4]}])
    assert not find_overlaps([one, {**other, "ai_extracted": {
        **provenance, "input_evidence": {"split_from_variable_height": {"segment_index": 1}}}}])


def test_import_source_retains_canonical_order_and_legacy_whole_page():
    member = column("a")
    whole = ImportSource.make("f", "a", 1, "", []).evidence()
    assert ReviewSource.for_member(member) == ReviewSource.for_member({**member, "ai_extracted": whole})
    a = {"x1": 10, "y1": 10, "x2": 30, "y2": 40}
    b = {"x1": 40, "y1": 10, "x2": 60, "y2": 40}

    def source(regions):
        return ReviewSource.for_member({**member, "ai_extracted": {"jww_regions": regions}})

    assert source([a, b]) == source([b, a, a]) != source([b])
    assert source([{}]).invalid


async def _get(client, floor, cookies, source):
    response = await client.get(_url(floor), cookies=cookies, params={"source_id": source})
    assert response.status_code == 200, response.text
    return response.json()


def _copy(member, **overrides):
    values = {key: getattr(member, key) for key in (
        "name", "type", "floor_id", "width", "depth", "height", "pos_x", "pos_y", "pos_z",
        "relative_x", "relative_y", "source_page", "source_drawing_id", "source_bbox")}
    return Member(id=uuid4(), **{**values, **overrides})


@pytest.mark.parametrize("schedule", [True, False])
async def test_other_drawing_cannot_hide_an_unplaced_label_or_supply_its_sample(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text, schedule):
    db = async_db_session
    project, floor, original, members = await _project(db, test_organization, test_user, schedule=schedule)
    another = Drawing(id=uuid4(), project_id=project.id, filename="second.pdf", mime="application/pdf",
                      size_bytes=10, page_count=1, path="/nonexistent/second.pdf")
    db.add(another)
    await db.commit()
    duplicate = _copy(members[0], source_drawing_id=another.id, source_page=1)
    second = _copy(members[1], name="G2", type="GIR", pos_x=20, pos_y=15,
                   source_drawing_id=another.id, source_page=1, source_bbox=box(20, 15))
    db.add_all([duplicate, second])
    await db.commit()
    page_text["words"] = [word("G2", 20, 15)] * 2
    data = await _read(client, floor, auth_cookies)
    assert data["drawing"]["id"] == str(original.id)
    assert [s["filename"] for s in data["sources"]] == ["plan.pdf", "second.pdf"]
    assert data["source_id"] == data["sources"][0]["id"]
    assert set(data["page_member_ids"]) == {str(m.id) for m in members}
    assert data["check_note"] is None
    assert len(data["overlaps"]) == 1
    ids = {str(duplicate.id), str(members[0].id)}
    assert set(data["overlaps"][0]["member_ids"]) == ids
    for mid in ids:
        assert any(flag["code"] == "POSSIBLE_DUPLICATE" for flag in data["flags"][mid])
    (candidate,) = data["missing_symbols"]
    assert candidate["other_source_member_ids"] == [str(second.id)] and not candidate["sample_member_id"]
    other = await _get(client, floor, auth_cookies, data["sources"][1]["id"])
    assert other["drawing"]["page"] == 1 and other["overlaps"] == data["overlaps"]
    assert other["check_note"] and not other["missing_summary"]["checked"]
    assert not other["missing_symbols"] and other["overlay"] is None
    assert (await client.get(_url(floor, "?source_id=gone"), cookies=auth_cookies)).status_code == 409

    # 「足す」で作った部材のように原図番号が無い手入力は、近ければ同じ符号をもう一度勧めない。
    db.add(_copy(second, source_drawing_id=None, source_page=None, source_bbox=None, ai_extracted=None))
    await db.commit()
    assert not (await _read(client, floor, auth_cookies))["missing_symbols"]


async def test_multi_page_dismissal_requires_the_selected_origin_and_does_not_cross_pages(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    db = async_db_session
    _, floor, _, members = await _project(db, test_organization, test_user)
    db.add_all(_copy(m, source_page=3) for m in members)
    await db.commit()
    first = await _read(client, floor, auth_cookies)
    second_id = first["sources"][1]["id"]
    body = {"symbol": "G2", "all_same_symbol": True, "reason": "この頁では参考表示"}
    url = _url(floor, "/dismissed")
    assert (await client.post(url, cookies=auth_cookies, json=body)).status_code == 409
    assert (await client.post(url, cookies=auth_cookies, json={**body, "source_id": "expired"})).status_code == 409
    posted = await client.post(url, cookies=auth_cookies, json={**body, "source_id": second_id})
    assert posted.status_code == 200, posted.text
    assert posted.json()["dismissed"]["page"] == 3
    assert len((await _get(client, floor, auth_cookies, second_id))["dismissed_symbols"]) == 2
    assert not (await _read(client, floor, auth_cookies))["dismissed_symbols"]


async def test_stale_source_is_not_compared_and_a_dismissal_does_not_leak_to_replacement(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text, monkeypatch):
    db = async_db_session
    _, floor, _, members = await _project(db, test_organization, test_user)
    for row in members:
        row.ai_extracted = {"reading_observation": {"source": {"content_sha256": "1" * 64}}}
    await db.commit()
    stale = await _read(client, floor, auth_cookies)
    assert not stale["drawing"] and not stale["overlay"] and not stale["missing_summary"]["checked"]
    assert "取込時" in stale["check_note"]
    for row in members:
        row.ai_extracted = None
    await db.commit()
    response = await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json={
        "symbol": "G2", "all_same_symbol": True, "reason": "参考表示"})
    assert response.status_code == 200

    async def replacement(*args):
        return b"pdf", "2" * 64

    monkeypatch.setattr(reading_review, "_page_source", replacement)
    changed = await _read(client, floor, auth_cookies)
    assert not changed["dismissed_symbols"] and len(changed["missing_symbols"]) == 4


async def test_moved_column_uses_its_plan_floor_and_independent_other_floors_never_hide_the_label(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    db = async_db_session
    project, floor, _, members = await _project(db, test_organization, test_user)
    lower = Floor(id=uuid4(), name="1F", elevation=0, project_id=project.id)
    db.add(lower)
    await db.commit()
    moved = _copy(members[0], name="C9", pos_x=20., pos_y=15., floor_id=lower.id, source_bbox=box(20, 15),
                  ai_extracted={"plan_floor_id": str(floor.id), "plan_vertical": "below"})
    db.add_all([moved, _copy(moved, name="C8", ai_extracted=None)])
    await db.commit()
    page_text["words"] = [word("C9", 20, 15), word("C8", 20, 15)]
    data = await _read(client, floor, auth_cookies)
    assert data["sources"][0]["moved_count"] == 1
    assert str(moved.id) not in data["page_member_ids"]
    assert [i["symbol"] for i in data["missing_symbols"]] == ["C8"]
    lower_data = await _get(client, lower, auth_cookies, data["sources"][0]["id"])
    assert lower_data["page_member_ids"] == [str(moved.id)] and "別の階" in lower_data["check_note"]


async def test_jww_insert_points_are_converted_once_and_checked_only_inside_selected_rectangles(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch):
    db = async_db_session
    _, floor, drawing, members = await _project(db, test_organization, test_user)
    fake = FakeDrawing(entities=[
        {"type": "TEXT", "content": "G2", "x": 30., "y": 75.},
        {"type": "TEXT", "content": "G2", "x": 40., "y": 65.},
        {"type": "TEXT", "content": "B9", "x": 35., "y": 70.},  # 2範囲の間
    ])
    fake.bbox = lambda **kwargs: {"min_x": 0, "min_y": 0, "max_x": 100, "max_y": 100,
                                  "width": 100, "height": 100}
    monkeypatch.setattr("src.services.jww_preprocess_service._read_jww", lambda path: fake)

    async def source(*args):
        return JWW_MAGIC + b"demo", "0" * 64

    monkeypatch.setattr(reading_review, "_page_source", source)
    ranges = [{"x1": 0, "y1": 72, "x2": 33, "y2": 100}, {"x1": 36, "y1": 0, "x2": 70, "y2": 68}]
    for row in members:
        row.source_page = 1
        row.ai_extracted = ImportSource.make(floor.id, drawing.id, 1, "", ranges).evidence()
    await db.commit()
    data = await _read(client, floor, auth_cookies)
    assert data["check_note"] is None
    assert data["sources"][0]["region_count"] == 2
    assert data["sources"][0]["regions"][0] == pytest.approx([.01, .01, .3334, .2844])
    assert [(c["symbol"], c["page_x"], c["page_y"]) for c in data["missing_symbols"]] == [
        ("G2", .304, .255), ("G2", .402, .353)]
    body = {"symbol": "G2", "all_same_symbol": True, "reason": "範囲内の参考表示", "source_id": data["source_id"]}
    result = await client.post(_url(floor, "/dismissed"), cookies=auth_cookies, json=body)
    assert result.status_code == 200
    first = await _read(client, floor, auth_cookies)
    assert len(first["dismissed_symbols"]) == 2
    for row in members:
        row.ai_extracted = ImportSource.make(floor.id, drawing.id, 1, "", [ranges[0]]).evidence()
    await db.commit()
    smaller = await _read(client, floor, auth_cookies)
    assert smaller["source_id"] != first["source_id"] and not smaller["dismissed_symbols"]
    assert [(c["symbol"], c["page_x"]) for c in smaller["missing_symbols"]] == [("G2", .304)]
    assert fake.to_dxf_calls == 1


async def test_other_storeys_steel_and_edited_sections_are_advisory_only(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    from src.db.models import MemberSchedule
    db = async_db_session
    project, floor, _, members = await _project(db, test_organization, test_user)
    db.add_all([
        MemberSchedule(project_id=project.id, floor_scope="3F", symbol="C5", member_type="STL"),
        MemberSchedule(project_id=project.id, floor_scope="2F", symbol="C1", member_type="COL",
                       width=.7, depth=.65, source_page=7),
    ])
    db.add_all([_copy(members[0], pos_x=9, pos_y=5, name="C5", source_bbox=box(9, 5)),
                _copy(members[0], pos_x=12, pos_y=5, name="W9", source_bbox=box(12, 5))])
    await db.commit()
    page_text["words"] = [word("C5", 20, 20)]
    data = await _read(client, floor, auth_cookies)
    assert data["missing_summary"]["needs_decision"] == 1
    (candidate,) = data["missing_symbols"]
    assert candidate["reason"] == "NOT_IN_SCHEDULE" and candidate["schedule_types"] == []
    assert "この階" in candidate["reason_text"]
    flags = [flag["message"] for items in data["flags"].values() for flag in items if flag["code"] == "SCHEDULE_REVIEW"]
    assert any("3F" in message and "他階" in message for message in flags)
    assert any("2F" in message and "鉄骨" in message for message in flags)
    assert any("2F・7頁" in message and "700×650" in message for message in flags)
    await db.refresh(members[0])
    assert members[0].is_confirmed and members[0].width == .8 and members[0].depth == .8


def test_repeated_imports_are_one_group_and_disjoint_regions_do_not_share_an_origin():
    assert [g["member_ids"] for g in find_overlaps([column(str(i)) for i in range(5)])] == [
        ["0", "1", "2", "3", "4"]]
    a = column("1", source_bbox=None, ai_extracted={"jww_regions": [{"x1": 0, "x2": 50, "y1": 0, "y2": 100}]})
    b = column("2", source_bbox=None, ai_extracted={"jww_regions": [{"x1": 50, "x2": 100, "y1": 0, "y2": 100}]})
    assert not find_overlaps([a, b])


async def test_dismissal_checks_the_visible_digest_and_the_exact_label_position(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    db = async_db_session
    _, floor, _, _ = await _project(db, test_organization, test_user)
    page_text["words"] = [word("G2", 20, 15), word("G2", 20.2, 15)]
    data = await _read(client, floor, auth_cookies)
    assert data["source_sha256"] == "0" * 64
    url = _url(floor, "/dismissed")
    body = {"symbol": "G2", "page_x": .302, "page_y": .25, "reason": "この位置だけ",
            "source_id": data["source_id"], "source_sha256": "1" * 64}
    stale = await client.post(url, cookies=auth_cookies, json=body)
    assert stale.status_code == 409 and "原図" in stale.text
    ok = await client.post(url, cookies=auth_cookies, json={**body, "source_sha256": data["source_sha256"]})
    assert ok.status_code == 200, ok.text
    data = await _read(client, floor, auth_cookies)
    assert [s["page_x"] for s in data["dismissed_symbols"]] == [.302]
    assert [s["page_x"] for s in data["missing_symbols"]] == [.3]


async def test_stale_one_dismissal_cannot_jump_to_next_label(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    _, floor, _, _ = await _project(async_db_session, test_organization, test_user)
    page_text["words"] = [word("G2", 20, 15), word("G2", 20.2, 15)]
    data = await _read(client, floor, auth_cookies)
    body = {"symbol": "G2", "page_x": .302, "page_y": .25, "reason": "この位置だけ",
            "source_id": data["source_id"], "source_sha256": data["source_sha256"]}
    url = _url(floor, "/dismissed")
    assert (await client.post(url, cookies=auth_cookies, json=body)).status_code == 200
    again = await client.post(url, cookies=auth_cookies, json=body)
    assert again.status_code == 422 and "この位置の符号" in again.text
    after = await _read(client, floor, auth_cookies)
    assert [c["page_x"] for c in after["missing_symbols"]] == [.3]


async def test_bulk_dismiss_requires_the_visible_candidates_and_rejects_new_positions(
        client, async_db_session, test_organization, test_user, auth_cookies, page_text):
    db = async_db_session
    _, floor, drawing, rows = await _project(db, test_organization, test_user)
    page_text["words"] = [word("G2", 20, 15), word("G2", 30, 25)]
    registered = _copy(rows[0], source_drawing_id=drawing.id, name="G2", type="GIR",
                       pos_x=30, pos_y=25, source_bbox=box(30, 25))
    db.add(registered)
    await db.commit()
    before = await _read(client, floor, auth_cookies)
    assert [c["page_x"] for c in before["missing_symbols"]] == [.3]
    body = {"symbol": "G2", "reason": "この頁では参考表示", "all_same_symbol": True,
            "source_id": before["source_id"], "source_sha256": before["source_sha256"]}
    url = _url(floor, "/dismissed")
    assert (await client.post(url, cookies=auth_cookies, json=body)).status_code == 409
    registered.is_deleted = True
    await db.commit()
    body["candidates_sha256"] = before["candidates_sha256"]
    stale = await client.post(url, cookies=auth_cookies, json=body)
    assert stale.status_code == 409 and "候補" in stale.text
    current = await _read(client, floor, auth_cookies)
    assert len(current["missing_symbols"]) == 2 and not current["dismissed_symbols"]
    assert before["candidates_sha256"] != current["candidates_sha256"] and len(current["candidates_sha256"]) == 64
    body["candidates_sha256"] = current["candidates_sha256"]
    assert (await client.post(url, cookies=auth_cookies, json=body)).status_code == 200
    assert len((await _read(client, floor, auth_cookies))["dismissed_symbols"]) == 2


@pytest.mark.parametrize("mode,side,margin", [("single", 4096, 40), ("tiled", 8192, 81)])
async def test_jww_partial_uses_original_label_in_the_cropped_image_not_its_full_page_namesake(
        client, async_db_session, test_organization, test_user, auth_cookies, monkeypatch, mode, side, margin):
    db = async_db_session
    _, floor, drawing, members = await _project(db, test_organization, test_user)
    # 全図100角のうち40角を切り出す。引出線の文字 (30,75) は部分図の左から1/4、上から3/8。
    local_x = (margin + (side - margin * 2) / 4) / side
    local_y = (margin + (side - margin * 2) * 3 / 8) / side
    fake = FakeDrawing(entities=[
        {"type": "TEXT", "content": "G1", "x": 30., "y": 75.},
        {"type": "TEXT", "content": "G1", "x": 30.1, "y": 75.},  # 近い別の文字
        # 取込時の比率が偶然、別の符号の全図の比率と一致
        {"type": "TEXT", "content": "G1", "x": (local_x - .01) / .0098, "y": 100 - (local_y - .01) / .0098},
    ])
    fake.bbox = lambda **kwargs: {"min_x": 0, "min_y": 0, "max_x": 100, "max_y": 100,
                                  "width": 100, "height": 100}
    monkeypatch.setattr("src.services.jww_preprocess_service._read_jww", lambda path: fake)

    async def source(*args):
        return JWW_MAGIC + b"label", "0" * 64

    monkeypatch.setattr(reading_review, "_page_source", source)
    ranges = [{"x1": 20, "y1": 50, "x2": 60, "y2": 90}]
    for row in members:
        row.source_page = 1
        info = ImportSource.make(floor.id, drawing.id, 1, "", ranges).evidence()
        info["reading_observation"] = {"source": {"mode": mode, "jww_regions": ranges}}
        if row.name == "G1":
            info["input_evidence"] = {"raw_input_evidence": {"label": {"x": local_x, "y": local_y}}}
            if mode == "tiled":
                info["input_evidence"]["label"] = {}  # 空の欄は使わず、採用した文字の座標系で照合
        row.ai_extracted = info
    await db.commit()
    data = await _read(client, floor, auth_cookies)
    assert not data["check_note"]
    assert [item["page_x"] for item in data["missing_symbols"]] == pytest.approx([.30498, local_x])
