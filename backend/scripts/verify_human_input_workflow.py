"""隔離DB限定の実HTTP/Celery検証。実図面全量の精度証明ではない。"""
import asyncio
import json
import secrets
from pathlib import Path
from uuid import uuid4

import httpx
from src.config import settings
from src.core.security import get_password_hash
from src.db.models import Organization, User
from src.db.session import async_session_maker


async def main():
    if "formwork-input-review-db:5432/formwork_test_e2e" not in settings.DATABASE_URL:
        raise RuntimeError("この検証は専用の隔離DBでだけ実行できます")
    token = uuid4().hex
    password = secrets.token_urlsafe(32)
    email = f"input-review-{token}@example.invalid"
    async with async_session_maker() as db:
        org=Organization(id=uuid4(),name="入力確認・隔離検証",slug=f"input-review-{token}")
        db.add(org)
        await db.flush()
        user=User(id=uuid4(),organization_id=org.id,email=email,hashed_password=get_password_hash(password),
                  full_name="API検証",role="member")
        db.add(user)
        await db.commit()
    evidence={"purpose":"実図面の一部寸法を用いた修正経路の隔離検証。全図面の積算結果ではない", "checks":[]}
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8000",timeout=60) as client:
        async def call(method,path,expected=200,**kwargs):
            r=await client.request(method,path,**kwargs)
            # 同じ試験だけが編集する隔離案件。背景派生計算との409時は最新値を読み、
            # 前回書いた入力が維持されていることを確かめた場合だけ同じ確認を再試行する。
            if r.status_code == 409 and expected == 200 and method == "PUT" and kwargs.get("json",{}).get("confirm_input"):
                for attempt in range(3):
                    current=await client.get(path)
                    current.raise_for_status()
                    candidate=current.json()
                    expected_inputs=kwargs["json"]
                    assert all(candidate[k] == expected_inputs[k] for k in ("name","type","width","depth","height","pos_x","pos_y")), "競合後に入力が変わったため再試行しません"
                    evidence["checks"].append({"step":"背景計算との409競合を検出、入力不変を読み直して明示確認を再試行", "attempt":attempt+1})
                    await asyncio.sleep(.3)
                    r=await client.request(method,path,**kwargs)
                    if r.status_code != 409:
                        break
            assert r.status_code==expected,(method,path,r.status_code,r.text[:1500])
            return r.json()
        async def recalc(pid):
            accepted=await call("POST",f"/api/projects/{pid}/calculation/recalc",expected=202)
            for _ in range(180):
                task=await call("GET",f"/api/spatial-calc/tasks/{accepted['task_id']}")
                if task["status"] in ("COMPLETED","FAILED","CANCELLED","completed","failed"):
                    assert task["status"] in ("COMPLETED","completed"),task
                    return await call("GET",f"/api/projects/{pid}/calculation")
                await asyncio.sleep(1)
            raise AssertionError("積算の待機が上限に達しました")
        await call("POST","/api/auth/login",json={"email":email,"password":password})
        # 隔離コンテナ内のloopback HTTP。認証サーバ発行cookieを同じホストへ返す。
        # 本番のSecure cookie設定は変更しない（ブラウザ/TLSの受入試験ではない）。
        for cookie in client.cookies.jar:
            cookie.secure = False
        project=await call("POST","/api/projects",json={"name":"【隔離検証・実案件数量ではない】則武F1確認経路","quantity_basis":"shop"})
        pid=project["id"]
        fid=project["floors"][0]["id"]
        with Path("/tmp/foundation.pdf").open("rb") as stream:
            drawing=await call("POST",f"/api/projects/{pid}/drawings",files={"file":("foundation.pdf",stream,"application/pdf")})
        did=drawing["id"]
        base={"name":"F1 単体検証","type":"FND","width":2.3,"depth":2.7,"height":0,
              "pos_x":0,"pos_y":0,"pos_z":0,"source_drawing_id":did,"source_page":1}
        member=await call("POST",f"/api/floors/{fid}/members",json=base)
        mid=member["id"]
        await call("PUT",f"/api/members/{mid}",expected=422,json={**base,"confirm_input":True})
        review={"basis":"shop","note":"隔離検証: F1断面の2700×2300、高さ2400、天端-350。全図の拾いではない",
                "level_reference":"top","level_value_m":-.35,"level_datum":"floor",
                "dimensions_checked":True,"position_checked":True}
        fixed={**base,"height":2.4,"properties":{"input_review":review}}
        saved=await call("PUT",f"/api/members/{mid}",json=fixed)
        assert not saved["input_status"]["is_confirmed"] and abs(saved["pos_z"]+1.55)<1e-9
        confirmed=await call("PUT",f"/api/members/{mid}",json={**fixed,"confirm_input":True})
        assert confirmed["input_status"]["is_confirmed"]
        evidence["checks"].append({"step":"訂正と明示確認","top_m":-.35,"height_m":2.4,"center_m":confirmed["pos_z"]})
        bad={"name":"欠損梁の再現","type":"FGB","width":7.4,"depth":0,"height":3,
             "pos_x":20,"pos_y":0,"pos_z":0,"source_drawing_id":did,"source_page":1}
        beam=await call("POST",f"/api/floors/{fid}/members",json=bad)
        partial=await recalc(pid)
        assert partial["completion"]["excluded_count"]==1,partial
        assert abs(partial["total_formwork_area"]-24)<1e-9,partial
        evidence["checks"].append({"step":"欠損梁は44.4㎡を出さず除外","completion":partial["completion"],
                                    "area_m2":partial["total_formwork_area"]})
        await call("PUT",f"/api/members/{beam['id']}",json={**bad,"is_deleted":True})
        complete=await recalc(pid)
        assert complete["completion"]["status"]=="complete",complete
        assert abs(complete["total_formwork_area"]-24)<1e-9,complete
        assert abs(complete["total_concrete_volume"]-14.904)<1e-9,complete
        coverage=await call("GET",f"/api/projects/{pid}/drawing-coverage")
        await call("POST",f"/api/projects/{pid}/drawing-coverage",json={"fingerprint":coverage["fingerprint"],"checked":True,
            "note":"検証対象はF1単体のみ。他の全領域はこのソフト試験の対象外。実案件の全量照合ではない。欠損梁は試験後除外"})
        scope=await call("GET",f"/api/projects/{pid}/calculation-scope")
        assert scope["summary"]["can_approve"],scope
        evidence["checks"].append({"step":"通常の積算workerで独立期待量と照合","expected_area_m2":24,
            "actual_area_m2":complete["total_formwork_area"],"expected_volume_m3":14.904,
            "actual_volume_m3":complete["total_concrete_volume"],"completion":complete["completion"],"scope":scope["summary"]})
        approve={"safety_factor":1.0,"scope_fingerprint":scope["fingerprint"]}
        if scope["summary"]["requires_scope_review"]:
            approve["scope_review"]={"fingerprint":scope["fingerprint"],"reason":"単体基礎の側面2×(2.3+2.7)×2.4=24㎡、体積14.904㎥を独立検算"}
        await call("POST",f"/api/projects/{pid}/approve",json=approve)
        await call("PUT",f"/api/members/{mid}",expected=409,json={**fixed,"width":2.301})
        evidence["checks"].append({"step":"確認・再計算・全図面の対象範囲記録後だけ承認可能、承認後編集は409"})
        evidence["project_id"]=pid
        await call("POST","/api/auth/logout")
    target=Path("/app/../tmp/human-input-workflow.json")
    target.write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"result":"PASS","checks":len(evidence["checks"]),"evidence_path":str(target)},ensure_ascii=False))


if __name__=="__main__":
    asyncio.run(main())
