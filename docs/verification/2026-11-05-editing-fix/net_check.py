import subprocess, sys, time
sys.path.insert(0, sys.argv[0].rsplit("/",1)[0])
from load785 import login
a=login(); p=a.j("POST","/api/projects",{"name":"裏の処理の到達確認"}); pid=p["id"]; fid=p["floors"][0]["id"]
a.j("PUT",f"/api/projects/{pid}",{"settings":{"edge_face_policy":"exclude"}})
ms=[dict(type="COL",name="C1",width=.6,depth=.6,height=3.0,pos_x=0.0,pos_y=0.0,pos_z=1.5),
    dict(type="COL",name="C2",width=.6,depth=.6,height=3.0,pos_x=6.0,pos_y=0.0,pos_z=1.5),
    dict(type="GIR",name="G1",width=6.0,depth=.3,height=.7,pos_x=3.0,pos_y=0.0,pos_z=2.65)]
cr={m["name"]:m for m in a.j("POST",f"/api/floors/{fid}/members/bulk",ms)}
q=f"select m.name, round(st_volume(m.solid_geometry)::numeric,3), round(st_volume(m.net_geometry)::numeric,3), m.formwork_area_sfcgal, round(st_area(m.geometry)::numeric,3) from members m join floors f on f.id=m.floor_id where f.project_id='{pid}' order by 1"
def sh(tag): print(tag, subprocess.run(["docker","exec","fwfix-db","psql","-U","postgres","-d","formwork_dev","-At","-F"," ","-c",q],capture_output=True,text=True).stdout.replace("\n"," / "))
time.sleep(4); sh("新規の後 4 秒")
s=a.req("PUT",f"/api/members/{cr['G1']['id']}",dict(type="GIR",name="G1",width=6.0,depth=.3,height=.8,pos_x=3.0,pos_y=0.0,pos_z=2.6))[0]; print("PUT",s)
time.sleep(4); sh("編集の後 4 秒")
