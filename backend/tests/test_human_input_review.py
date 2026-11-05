"""原図候補→人の訂正→明示確認の契約。期待値は製品の計算結果から作らない。"""
from copy import deepcopy
from types import SimpleNamespace
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from src.db.models import Drawing, Floor, Grid, Member, Project, OperationLog
from src.services.member_input_review import build_input_status, confirm_input, input_fingerprint, review_center_z


def review(**overrides):
    return {"basis": "shop", "note": "基礎断面の天端-350、下端-2750を照合",
            "level_reference": "top", "level_value_m": -.35, "level_datum": "floor",
            "dimensions_checked": True, "position_checked": True, **overrides}


def candidate(**overrides):
    return SimpleNamespace(type="FND", name="F1", width=2.3, depth=2.7, height=2.4,
        pos_x=0., pos_y=0., pos_z=-1.55, ai_extracted={"height_source": "declared"},
        properties={"input_review": review()}, is_confirmed=False, needs_review=True,
        review_source=None, **overrides)


@pytest.mark.parametrize("reference,level,expected", [("top",-.35,-1.55),("bottom",-2.75,-1.55),("center",0,0)])
def test_level_meaning(reference, level, expected):
    assert review_center_z(review(level_reference=reference, level_value_m=level),2.4) == pytest.approx(expected)


@pytest.mark.parametrize("raw", [None, True, float("inf"), "0"])
def test_unread_elevation_is_not_floor_zero(raw):
    assert review_center_z(review(level_value_m=raw),2.4) is None


def test_confirmation_bound_to_input_and_basis():
    member = candidate()
    assert build_input_status(member,"shop")["can_confirm"]
    assert not build_input_status(member,"shop")["is_confirmed"]
    confirm_input(member,uuid4(),"shop")
    assert build_input_status(member,"shop")["is_confirmed"]
    assert not build_input_status(member,"design")["is_confirmed"]
    member.width += .001
    assert not build_input_status(member,"shop")["is_confirmed"]


def test_legacy_ai_flag_does_not_attest_dimensions():
    member = candidate()
    member.is_confirmed = True
    member.properties = {}
    member.ai_extracted = {"height_source":"default_3m"}
    assert not build_input_status(member)["is_confirmed"]
    assert not build_input_status(member)["can_confirm"]


@pytest.mark.parametrize("invalid", [{"level_value_m": float("nan")}, {"level_value_m": True},
                                    {"dimensions_checked": "true"}, {"note": ["原図"]}])
def test_review_numeric_boundary(invalid):
    from pydantic import ValidationError
    from src.api.members import MemberCreate
    with pytest.raises(ValidationError):
        MemberCreate(type="FND",name="F1",properties={"input_review":invalid})


async def test_background_conflict_returns_409_without_replaying_input():
    from fastapi import HTTPException
    from sqlalchemy.exc import DBAPIError
    from src.api.members import _translate_member_conflict
    class SerializationFailure(Exception):
        sqlstate = "40001"
    calls=[]
    @_translate_member_conflict
    async def save():
        calls.append(1)
        raise DBAPIError("UPDATE",{},SerializationFailure(),False)
    with pytest.raises(HTTPException) as caught:
        await save()
    assert caught.value.status_code==409
    assert len(calls)==1


@pytest.fixture
async def input_project(async_db_session,test_organization,test_user,monkeypatch):
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
    async def no_background(*args,**kwargs):
        return {}
    monkeypatch.setattr(SpatialCalculationServiceV2,"recalculate_member_cluster",no_background)
    p = Project(id=uuid4(),name="人の入力確認",organization_id=test_organization.id,
                created_by=test_user.id,quantity_basis="shop")
    f = Floor(id=uuid4(),project_id=p.id,name="1F",elevation=0.)
    d = Drawing(id=uuid4(),project_id=p.id,filename="根拠.pdf",mime="application/pdf",
                size_bytes=1,page_count=2,path="/unused/test.pdf")
    m = Member(id=uuid4(),floor_id=f.id,type="FND",name="F1",width=2.3,depth=2.7,height=2.4,
        pos_x=0,pos_y=0,pos_z=-.35,confidence_score=.99,is_confirmed=False,
        source_drawing_id=d.id,source_page=1,ai_extracted={"height_source":"declared","pos_z":-.35})
    async_db_session.add(p)
    await async_db_session.flush()
    async_db_session.add_all([f,d])
    await async_db_session.flush()
    async_db_session.add(m)
    await async_db_session.commit()
    return p,f,d,m


def payload(m,**overrides):
    return {"type":"FND","name":"F1","width":2.3,"depth":2.7,"height":2.4,
            "pos_x":0,"pos_y":0,"pos_z":-.35,"properties":{"input_review":review()},**overrides}


async def test_save_confirm_reload_edit_invalidate(client,auth_cookies,input_project,async_db_session):
    p,f,d,m = input_project
    raw = deepcopy(m.ai_extracted)
    url = f"/api/members/{m.id}"
    saved = await client.put(url,cookies=auth_cookies,json=payload(m))
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data["pos_z"] == pytest.approx(-1.55)
    assert not data["is_confirmed"]
    confirmed = await client.put(url,cookies=auth_cookies,json=payload(m,confirm_input=True))
    assert confirmed.status_code == 200,confirmed.text
    assert confirmed.json()["input_status"]["is_confirmed"]
    project = await client.get(f"/api/projects/{p.id}",cookies=auth_cookies)
    assert project.status_code == 200,project.text
    assert project.json()["floors"][0]["members"][0]["input_status"]["is_confirmed"]
    edited = await client.put(url,cookies=auth_cookies,json=payload(m,width=2.301,is_confirmed=True))
    assert edited.status_code == 200,edited.text
    assert not edited.json()["is_confirmed"]
    assert edited.json()["width"] == 2.301
    assert edited.json()["ai_extracted"] == raw
    assert edited.json()["properties"]["human_modified"]
    logs = (await async_db_session.execute(select(OperationLog).where(OperationLog.target_id==m.id))).scalars().all()
    assert len(logs) == 3
    assert logs[-1].new_value["properties"]["input_review"]["level_reference"] == "top"


async def test_missing_stays_missing_and_cannot_confirm(client,auth_cookies,input_project):
    p,f,d,m = input_project
    url=f"/api/members/{m.id}"
    saved=await client.put(url,cookies=auth_cookies,json=payload(m,height=0))
    assert saved.status_code==200,saved.text
    assert saved.json()["height"]==0
    rejected=await client.put(url,cookies=auth_cookies,json=payload(m,height=0,confirm_input=True))
    assert rejected.status_code==422,rejected.text
    assert not (await client.get(url,cookies=auth_cookies)).json()["is_confirmed"]


async def test_bulk_confirmation_is_atomic(client,auth_cookies,input_project,async_db_session):
    p,f,d,m=input_project
    good=Member(id=uuid4(),floor_id=f.id,type="COL",name="C1",width=.8,depth=.8,height=3,
                pos_x=3,pos_y=3,pos_z=1.5,is_confirmed=False)
    async_db_session.add(good)
    await async_db_session.commit()
    r=await client.patch(f"/api/floors/{f.id}/members/bulk-update",cookies=auth_cookies,
        json={"member_ids":[str(good.id),str(m.id)],"updates":{"confirm_input":True}})
    assert r.status_code==422,r.text
    assert not (await client.get(f"/api/members/{good.id}",cookies=auth_cookies)).json()["is_confirmed"]


async def test_coverage_review_catches_inventory_change(client,auth_cookies,input_project):
    p,f,d,m=input_project
    url=f"/api/projects/{p.id}/drawing-coverage"
    result=await client.get(url,cookies=auth_cookies)
    assert result.status_code==200,result.text
    data=result.json()
    assert [page["member_count"] for page in data["pages"]]==[1,0]
    assert not data["is_confirmed"]
    checked=await client.post(url,cookies=auth_cookies,json={"fingerprint":data["fingerprint"],
        "checked":True,"note":"1頁全領域を照合、2頁は断面の参照資料。重複なし"})
    assert checked.status_code==200,checked.text
    assert checked.json()["is_confirmed"]
    await client.put(f"/api/members/{m.id}",cookies=auth_cookies,json=payload(m,width=2.301))
    assert not (await client.get(url,cookies=auth_cookies)).json()["is_confirmed"]
    stale=await client.post(url,cookies=auth_cookies,json={"fingerprint":data["fingerprint"],"checked":True,"note":"旧状態"})
    assert stale.status_code==409


async def test_client_cannot_forge_input_confirmation(client,auth_cookies,input_project):
    p,f,d,m=input_project
    body=payload(m,is_confirmed=True)
    body["properties"]["input_confirmation"]={"fingerprint":input_fingerprint(m),"quantity_basis":"shop"}
    r=await client.put(f"/api/members/{m.id}",cookies=auth_cookies,json=body)
    assert r.status_code==200,r.text
    assert not r.json()["is_confirmed"]
    assert "input_confirmation" not in r.json()["properties"]


async def test_grid_eccentricity_confirmation_uses_database_result(client,auth_cookies,input_project,async_db_session):
    p,f,d,m=input_project
    # create_all fixtureには既存DBトリガがないため、製品の原本をこの試験に限り適用する。
    ddl=(Path(__file__).parents[1]/"src/db/triggers.sql").read_text()
    function=ddl.split("CREATE OR REPLACE FUNCTION sync_member_position()",1)[1].split("$$ LANGUAGE plpgsql;",1)[0]
    await async_db_session.execute(text("CREATE OR REPLACE FUNCTION sync_member_position()"+function+"$$ LANGUAGE plpgsql;"))
    trigger=ddl.split("CREATE TRIGGER trg_sync_member_position",1)[1].split(";",1)[0]
    await async_db_session.execute(text("CREATE TRIGGER trg_sync_member_position"+trigger+";"))
    gx=Grid(id=uuid4(),floor_id=f.id,axis_type="X",label="X1",coordinate=10.)
    gy=Grid(id=uuid4(),floor_id=f.id,axis_type="Y",label="Y1",coordinate=20.)
    async_db_session.add_all([gx,gy])
    await async_db_session.commit()
    body=payload(m,grid_id_x=str(gx.id),grid_id_y=str(gy.id),offset_x=.410,offset_y=.125,confirm_input=True)
    result=await client.put(f"/api/members/{m.id}",cookies=auth_cookies,json=body)
    assert result.status_code==200,result.text
    row=result.json()
    assert row["pos_x"]==pytest.approx(10.410)
    assert row["pos_y"]==pytest.approx(20.125)
    assert row["input_status"]["is_confirmed"],row
    result=await client.get(f"/api/projects/{p.id}",cookies=auth_cookies)
    row=result.json()["floors"][0]["members"][0]
    assert row["grid_id_x"]==str(gx.id) and row["offset_x"]==.410
    assert row["input_status"]["is_confirmed"]


async def test_basis_change_invalidates_all_member_read_routes(client,auth_cookies,input_project):
    p,f,d,m=input_project
    result=await client.put(f"/api/members/{m.id}",cookies=auth_cookies,json=payload(m,confirm_input=True))
    assert result.status_code==200,result.text
    result=await client.put(f"/api/projects/{p.id}",cookies=auth_cookies,json={"quantity_basis":"design"})
    assert result.status_code==200,result.text
    single=(await client.get(f"/api/members/{m.id}",cookies=auth_cookies)).json()
    listing=(await client.get(f"/api/floors/{f.id}/members",cookies=auth_cookies)).json()
    assert not single["input_status"]["is_confirmed"]
    assert not listing["members"][0]["input_status"]["is_confirmed"]
