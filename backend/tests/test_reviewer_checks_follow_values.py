"""照合の印は、人が原図と見比べた時の値についての印（2026-11-12・計画の追記 3 の確認 C・レビューの指摘 3〜5）。

従来の読み方（伏図 1 枚・符号表なし）の部材では、AI が読めなかった項目を照合の印（input_review の
dimensions_checked・position_checked）で解決する。値が人の照合なしに変わったら、印を外して、もう一度確認するまで
数量を止める。実際の API（PATCH・一括更新）で確かめる:

  - 印を送らずに値を変えた保存（画面の「元に戻す」・表の値の修正）→ 印が外れ、項目が未解決に戻る
  - 印を送って値を変えた保存（読取確認の「確認」・プロパティ欄の保存）→ 印はそのまま
  - 一括更新（印を送れない）→ 値が変わった部材の印が外れる
  - 符号の一覧を使う読取の部材は、今までどおり印を外さない
"""
from copy import deepcopy
from uuid import uuid4

import pytest
import pytest_asyncio

from src.db.models import Drawing, Floor, Member, Project

REVIEW = {"basis": "design", "note": "読取確認: 合成の図面と照合", "dimensions_checked": True, "position_checked": True,
          "level_reference": "top", "level_value_m": 0.0, "level_datum": "floor"}


def _ai(mode, unresolved):
    return {"reading_observation": {"origin": "ai", "source": {"mode": mode, "page": 1}},
            "input_evidence": {"unresolved_fields": list(unresolved)}}


@pytest_asyncio.fixture
async def checked_members(async_db_session, test_organization, test_user):
    db = async_db_session
    project = Project(id=uuid4(), name="照合の印", organization_id=test_organization.id, created_by=test_user.id,
                      quantity_basis="design", settings={"status": "draft"})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0, story_height=3)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="synthetic.pdf", mime="application/pdf",
                      size_bytes=1, page_count=1, path="/unused/synthetic.pdf", content_sha256="a" * 64,
                      page_roles=[{"page": 1, "role": "FLOOR_PLAN", "ok": True}])
    db.add(project)
    await db.flush()
    db.add_all([floor, drawing])
    await db.flush()
    # 天端 0（階の床）・高さ 0.45 → 中心 -0.225。照合の印と高さの記録で、AI が読めなかった項目はすべて解決している
    single = Member(id=uuid4(), floor_id=floor.id, type="FND", name="F1", width=0.8, depth=1.6, height=0.45,
                    pos_x=0.0, pos_y=0.0, pos_z=-0.225, offset_x=0.0, offset_y=0.0, offset_z=-0.225,
                    source_drawing_id=drawing.id, source_page=1, source_bbox=[0.1, 0.1, 0.2, 0.2],
                    ai_extracted=_ai("single", ["150+600の意味", "depth", "level.center"]),
                    properties={"input_review": dict(REVIEW)}, is_confirmed=False)
    # 符号の一覧を使う読取の柱（天端 3.0・高さ 3.0 → 中心 1.5）
    label = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1", width=1.1, depth=1.1, height=3.0,
                   pos_x=10.0, pos_y=0.0, pos_z=1.5, offset_x=10.0, offset_y=0.0, offset_z=1.5,
                   source_drawing_id=drawing.id, source_page=1, source_bbox=[0.5, 0.1, 0.6, 0.2],
                   ai_extracted=_ai("label", ["width", "depth", "height"]),
                   properties={"input_review": {**REVIEW, "level_value_m": 3.0}}, is_confirmed=False)
    # 従来の読み方の部材でも、1 件ずつ登録する項目（記録の問題）だけの部材は、印が項目を解決しない
    registration_only = Member(id=uuid4(), floor_id=floor.id, type="FND", name="F2", width=0.8, depth=1.6, height=0.45,
                               pos_x=20.0, pos_y=0.0, pos_z=-0.225, offset_x=20.0, offset_y=0.0, offset_z=-0.225,
                               source_drawing_id=drawing.id, source_page=1, source_bbox=[0.7, 0.1, 0.8, 0.2],
                               ai_extracted=_ai("single", ["tile.width"]),
                               properties={"input_review": dict(REVIEW)}, is_confirmed=False)
    db.add_all([single, label, registration_only])
    await db.commit()
    return {"floor": floor.id, "single": single.id, "label": label.id, "registration_only": registration_only.id}


async def _get(client, cookies, member_id):
    response = await client.get(f"/api/members/{member_id}", cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()


def _checks(row):
    review = (row.get("properties") or {}).get("input_review") or {}
    return review.get("dimensions_checked"), review.get("position_checked")


def _pending(row):
    return sorted(issue["code"] for issue in row["input_status"]["evidence_review"]["issues"] if not issue["resolved"])


async def test_saving_a_value_without_the_checks_clears_them_and_blocks_again(client, auth_cookies, checked_members):
    before = await _get(client, auth_cookies, checked_members["single"])
    assert _checks(before) == (True, True) and before["input_status"]["quantity_blocking"] is False

    # 画面の「元に戻す」・表の値の修正は、値だけを送る
    response = await client.patch(f"/api/members/{checked_members['single']}", cookies=auth_cookies,
                                  json={"changes": {"depth": 1.5}, "expected": {"depth": 1.6}})
    assert response.status_code == 200, response.text
    after = await _get(client, auth_cookies, checked_members["single"])
    assert after["depth"] == 1.5
    assert _checks(after) == (False, False)
    assert after["input_status"]["quantity_blocking"] is True
    # 高さの記録（専用の欄）は残るので、中心の高さの項目は解決のまま。照合の印で解決する項目だけが戻る
    assert _pending(after) == ["150+600の意味", "depth"]
    # 採用区分・根拠の文・高さの記録は残す（照合の印だけを外す）
    review = after["properties"]["input_review"]
    assert (review["basis"], review["note"], review["level_value_m"]) == ("design", REVIEW["note"], 0.0)


async def test_saving_a_value_with_the_checks_keeps_them(client, auth_cookies, checked_members):
    before = await _get(client, auth_cookies, checked_members["single"])
    # 読取確認の「確認」・プロパティ欄の保存は、照合の印を明示して送る（人が印を見て送った）
    review = deepcopy(before["properties"]["input_review"])
    response = await client.patch(f"/api/members/{checked_members['single']}", cookies=auth_cookies, json={
        "changes": {"depth": 1.5, "properties": {"input_review": {**review, "note": "読取確認: 奥行を直した"}}},
        "expected": {"depth": 1.6, "properties": {"input_review": review}},
    })
    assert response.status_code == 200, response.text
    after = await _get(client, auth_cookies, checked_members["single"])
    assert _checks(after) == (True, True)
    assert after["input_status"]["quantity_blocking"] is False and _pending(after) == []


async def test_bulk_update_cannot_send_the_checks_so_changed_members_lose_them(client, auth_cookies, checked_members):
    response = await client.patch(f"/api/floors/{checked_members['floor']}/members/bulk-update", cookies=auth_cookies,
                                  json={"member_ids": [str(checked_members["single"]), str(checked_members["label"])],
                                        "updates": {"formwork_type": "EXPOSED"}})
    assert response.status_code == 200, response.text
    single = await _get(client, auth_cookies, checked_members["single"])
    label = await _get(client, auth_cookies, checked_members["label"])
    assert single["formwork_type"] == "EXPOSED" and _checks(single) == (False, False)
    assert single["input_status"]["quantity_blocking"] is True
    # 符号の一覧を使う読取の部材は、今までどおり印を外さない（確認 2 の扱いを変えない）
    assert label["formwork_type"] == "EXPOSED" and _checks(label) == (True, True)
    assert label["input_status"]["quantity_blocking"] is False


@pytest.mark.parametrize("member_key", ["label"])
async def test_label_read_members_keep_their_checks_as_before(client, auth_cookies, checked_members, member_key):
    response = await client.patch(f"/api/members/{checked_members[member_key]}", cookies=auth_cookies,
                                  json={"changes": {"width": 1.0}, "expected": {"width": 1.1}})
    assert response.status_code == 200, response.text
    after = await _get(client, auth_cookies, checked_members[member_key])
    assert after["width"] == 1.0 and _checks(after) == (True, True)
    assert after["input_status"]["quantity_blocking"] is False


async def test_members_whose_items_the_checks_do_not_resolve_keep_them(client, auth_cookies, checked_members):
    # 1 件ずつ登録する項目だけの部材は、値を直しても印を外さない（値を直した後の確認の手順を今までどおりにする）
    response = await client.patch(f"/api/members/{checked_members['registration_only']}", cookies=auth_cookies,
                                  json={"changes": {"depth": 1.5}, "expected": {"depth": 1.6}})
    assert response.status_code == 200, response.text
    after = await _get(client, auth_cookies, checked_members["registration_only"])
    assert _checks(after) == (True, True)
    assert _pending(after) == ["tile.width"]

