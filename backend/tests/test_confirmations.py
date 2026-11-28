"""確かめの書く入口と状態の移り方（板 T-Q0 の (4)・`docs/confirmations-foundation.md` 第 3 節）

守りたいこと:
- 同じ（案件・種類・出どころ・指紋）の確かめを重ねない。2 回作っても 1 行
- 答えた後に材料が変わったら「聞き直す」（答えは残す）。材料が答えた時に戻れば「答えた」に戻る
- 疑いが消えたら「取り下げ」（行も答えも消さない）。出どころの一部が確かめられなかった時は取り下げない
- 古い画面（材料の指紋が違う）・取り下げた確かめ・選択肢の外・値の契約の型に合わない値は断る
- 値の項目を持つ確かめの答えは、値の契約の状態「答え」（誰・いつつき）になる
- 他の組織・他の案件の確かめには答えられない（404）。答えは操作の記録に残る。見張りの答え（今の置き場）は変えない
"""
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select

from src.db.models import Confirmation, OperationLog, Project
from src.services import confirmations as service
from src.services.confirmations import ConfirmationDraft
from src.services.watches import SETTING_ANSWERS
from tests.test_watch_api import _project as _watched_project

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=timezone.utc)


async def _bare_project(db, organization, user):
    project = Project(id=uuid4(), name="確かめ", organization_id=organization.id, created_by=user.id, settings={})
    db.add(project)
    await db.commit()
    return project


def _draft(fingerprint="beam:2F:G1:X1-X2", digest="d1", **more):
    base = dict(kind="reading", source="watch:beam_framing", fingerprint=fingerprint, target_key=fingerprint,
                question="この梁の端は柱に架かっていますか", basis_digest=digest, stage=2,
                options=[{"value": "yes", "label": "はい"}, {"value": "no", "label": "いいえ"}])
    base.update(more)
    return ConfirmationDraft(**base)


async def _rows(db, project):
    # 期限切れにせず、DB の今の値で読み直す（expire_all は案件の属性まで遅延の読込にして非同期で落ちる）
    return (await db.execute(select(Confirmation).where(Confirmation.project_id == project.id)
                             .order_by(Confirmation.fingerprint, Confirmation.kind)
                             .execution_options(populate_existing=True))).scalars().all()


async def test_sync_does_not_duplicate_and_follows_the_state_rules(async_db_session, test_organization, test_user):
    db = async_db_session
    project = await _bare_project(db, test_organization, test_user)
    counts = await service.sync_confirmations(db, project.id, "watch:", [_draft(), _draft("beam:2F:G2:X2-X3")])
    assert counts["created"] == 2
    counts = await service.sync_confirmations(db, project.id, "watch:", [_draft(), _draft("beam:2F:G2:X2-X3")])
    assert counts["created"] == 0 and counts["unchanged"] == 2
    assert len(await _rows(db, project)) == 2

    first = (await _rows(db, project))[0]
    await service.answer_confirmation(db, project.id, first.id, value="yes", reason="軸組図で確かめた",
                                      basis_digest="d1", user_id=test_user.id, now=NOW)
    # 材料が変わった → 聞き直す（答えは残る）
    counts = await service.sync_confirmations(db, project.id, "watch:", [_draft(digest="d2"),
                                                                         _draft("beam:2F:G2:X2-X3")])
    row = (await _rows(db, project))[0]
    assert counts["stale"] == 1 and row.status == "stale" and row.answer["value"] == "yes"
    # 材料が答えた時に戻る → 答えた
    await service.sync_confirmations(db, project.id, "watch:", [_draft(), _draft("beam:2F:G2:X2-X3")])
    assert (await _rows(db, project))[0].status == "answered"
    # 疑いが消える → 取り下げ（行と答えは残る）。一部の見張りが落ちた時は取り下げない
    counts = await service.sync_confirmations(db, project.id, "watch:", [], complete=False)
    assert counts["withdrawn"] == 0
    counts = await service.sync_confirmations(db, project.id, "watch:", [])
    rows = await _rows(db, project)
    assert counts["withdrawn"] == 2 and {r.status for r in rows} == {"withdrawn"} and rows[0].answer["value"] == "yes"
    # また出る → 答えと材料が同じなら答えた、答えの無い物は未回答
    counts = await service.sync_confirmations(db, project.id, "watch:", [_draft(), _draft("beam:2F:G2:X2-X3")])
    rows = await _rows(db, project)
    assert counts["reopened"] == 2 and [r.status for r in rows] == ["answered", "open"]


async def test_sync_only_touches_its_own_source_and_kinds_stay_apart(async_db_session, test_organization, test_user):
    db = async_db_session
    project = await _bare_project(db, test_organization, test_user)
    await service.sync_confirmations(db, project.id, "reading:", [_draft(source="reading:section")])
    await service.sync_confirmations(db, project.id, "watch:", [_draft(), _draft(kind="drawing_query")])
    await service.sync_confirmations(db, project.id, "watch:", [])
    rows = await _rows(db, project)
    by_source = {(r.source, r.kind): r.status for r in rows}
    assert by_source == {("reading:section", "reading"): "open", ("watch:beam_framing", "reading"): "withdrawn",
                         ("watch:beam_framing", "drawing_query"): "withdrawn"}
    try:
        await service.sync_confirmations(db, project.id, "watch:", [_draft(source="reading:section")])
    except ValueError:
        pass
    else:
        raise AssertionError("出どころの頭が違う確かめは断る")


async def test_answer_refusals_and_value_answers_become_contract_answers(
        async_db_session, test_organization, test_user):
    db = async_db_session
    project = await _bare_project(db, test_organization, test_user)
    await service.sync_confirmations(db, project.id, "reading:", [
        _draft(source="reading:section"),
        _draft("level:2F:G1", source="reading:section", options=[], value_key="level",
               proposal={"version": 1, "field": "level", "unit": "m", "state": "unknown", "reasons": ["読めない"],
                         "reference": "top", "datum": "2FL"}),
    ])
    choice, value = sorted(await _rows(db, project), key=lambda r: r.value_key or "")
    for kwargs, error in [
        (dict(confirmation_id=choice.id, value="yes", basis_digest="old"), service.ConfirmationChanged),
        (dict(confirmation_id=choice.id, value="maybe", basis_digest="d1"), service.ConfirmationRefused),
        (dict(confirmation_id=value.id, value="高い", basis_digest="d1"), service.ConfirmationRefused),
        (dict(confirmation_id=uuid4(), value="yes", basis_digest="d1"), LookupError),
    ]:
        try:
            await service.answer_confirmation(db, project.id, reason="", user_id=test_user.id, **kwargs)
        except error:
            pass
        else:
            raise AssertionError(f"{kwargs} は {error.__name__} で断る")
    assert service.contract_answer(value) is None                     # 答える前は値の契約にならない
    row, _ = await service.answer_confirmation(db, project.id, value.id, value=-0.05, reason="断面図",
                                               basis_digest="d1", user_id=test_user.id, now=NOW)
    contract = service.contract_answer(row)
    assert contract.state == "answer" and contract.value == -0.05 and contract.gaps == []
    assert contract.answered_by == str(test_user.id) and contract.reference == "top"
    # 答えを外すと未回答
    row, before = await service.answer_confirmation(db, project.id, value.id, value=None, reason="",
                                                    basis_digest="d1", user_id=test_user.id)
    assert row.status == "open" and row.answer is None and before["value"] == -0.05
    # 取り下げた確かめには答えられない
    await service.sync_confirmations(db, project.id, "reading:", [])
    try:
        await service.answer_confirmation(db, project.id, choice.id, value="yes", reason="", basis_digest="d1",
                                          user_id=test_user.id)
    except service.ConfirmationChanged:
        pass
    else:
        raise AssertionError("取り下げた確かめは断る")


async def test_member_belongs_only_to_its_own_project(async_db_session, test_organization, test_user):
    db = async_db_session
    project = await _watched_project(db, test_organization, test_user)
    other = await _bare_project(db, test_organization, test_user)
    from src.db.models import Floor, Member

    member_id = (await db.execute(select(Member.id).join(Floor, Floor.id == Member.floor_id)
                                  .where(Floor.project_id == project.id).limit(1))).scalar_one()
    assert await service.member_belongs(db, project.id, member_id)
    assert not await service.member_belongs(db, other.id, member_id)


async def test_api_sync_lists_answers_and_logs_without_touching_watch_answers(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _watched_project(async_db_session, test_organization, test_user)
    base = f"/api/projects/{project.id}/confirmations"
    response = await client.get(base, cookies=auth_cookies)
    assert response.status_code == 200 and response.json()["totals"]["open"] == 0   # 読むだけでは作らない

    watch = (await client.get(f"/api/projects/{project.id}/watch", cookies=auth_cookies)).json()
    asked = [s for s in watch["suspicions"] if s["handling"] == "ask" and s["question"]]
    assert asked, "試験の建物は見張りが聞く疑いを持つ"
    response = await client.post(f"{base}/sync", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["sync"]["created"] == len(asked) and data["totals"]["open"] == len(asked)
    again = (await client.post(f"{base}/sync", cookies=auth_cookies)).json()
    assert again["sync"]["created"] == 0 and again["totals"]["open"] == len(asked)     # 重ねない

    item = data["stages"][0]["items"][0]
    assert item["source"].startswith("watch:") and item["fingerprint"] == item["target_key"]
    assert any(o["recommended"] for o in item["options"]) or not any(s.get("recommended") for s in asked)
    option = item["options"][0]["value"]
    url = f"{base}/{item['id']}/answer"
    stale = await client.put(url, cookies=auth_cookies, json={"value": option, "basis_digest": "old"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "CONFIRMATION_CHANGED"
    wrong = await client.put(url, cookies=auth_cookies, json={"value": "nothing", "basis_digest": item["basis_digest"]})
    assert wrong.status_code == 422
    response = await client.put(url, cookies=auth_cookies,
                                json={"value": option, "reason": "原図で確かめた", "basis_digest": item["basis_digest"]})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "answered" and response.json()["answer"]["value"] == option

    listed = (await client.get(base, cookies=auth_cookies)).json()
    assert listed["totals"]["answered"] == 1
    logs = (await async_db_session.execute(select(OperationLog).where(
        OperationLog.project_id == project.id))).scalars().all()
    assert any(log.target_table == "confirmations" and log.action_type == "SETTINGS_UPDATE" for log in logs)
    await async_db_session.refresh(project)
    assert not (project.settings or {}).get(SETTING_ANSWERS)           # 今の置き場は (5) まで変えない
    queries = await client.get(f"{base}/drawing-queries", cookies=auth_cookies)
    assert queries.status_code == 200 and queries.json()["items"] == []  # 今の見張りは図面の質疑を作らない


async def test_api_refuses_other_organizations_and_approved_projects(
        client, async_db_session, test_organization, test_user, auth_cookies, other_auth_cookies):
    project = await _watched_project(async_db_session, test_organization, test_user)
    base = f"/api/projects/{project.id}/confirmations"
    data = (await client.post(f"{base}/sync", cookies=auth_cookies)).json()
    item = data["stages"][0]["items"][0]
    for method, url, kwargs in [("GET", base, {}), ("GET", f"{base}/drawing-queries", {}),
                                ("POST", f"{base}/sync", {}),
                                ("PUT", f"{base}/{item['id']}/answer",
                                 {"json": {"value": item["options"][0]["value"], "basis_digest": item["basis_digest"]}})]:
        response = await client.request(method, url, cookies=other_auth_cookies, **kwargs)
        assert response.status_code == 404, (method, url, response.status_code)
    # 他の案件の確かめの id では答えられない
    other = await _bare_project(async_db_session, test_organization, test_user)
    response = await client.put(f"/api/projects/{other.id}/confirmations/{item['id']}/answer", cookies=auth_cookies,
                                json={"value": item["options"][0]["value"], "basis_digest": item["basis_digest"]})
    assert response.status_code == 404
    # 承認済みの案件は答えも作り直しも断る
    project.settings = {**(project.settings or {}), "status": "approved"}
    await async_db_session.commit()
    for method, url, kwargs in [("POST", f"{base}/sync", {}),
                                ("PUT", f"{base}/{item['id']}/answer",
                                 {"json": {"value": item["options"][0]["value"], "basis_digest": item["basis_digest"]}})]:
        response = await client.request(method, url, cookies=auth_cookies, **kwargs)
        assert response.status_code in (403, 409), (method, url, response.status_code, response.text)
    rows = await _rows(async_db_session, project)
    assert all(r.answer is None for r in rows)
