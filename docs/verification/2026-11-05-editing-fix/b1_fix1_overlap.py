import sys,time,importlib.util,subprocess,datetime
sys.path.insert(0,sys.argv[0].rsplit("/",1)[0])
from b1_fix1_lib import *
spec=importlib.util.spec_from_file_location("load785","/home/syou/worktrees/formwork-cad/fix-editing/docs/verification/2026-11-05-editing-fix/load785.py")
l=importlib.util.module_from_spec(spec);spec.loader.exec_module(l)
a=login()
p=a.j("POST","/api/projects",{"name":"重なり計測 157部材"});pid=p["id"]
a.j("PUT",f"/api/projects/{pid}",{"settings":{"edge_face_policy":"exclude"}})
ms=l.floor_members("1F-")
a.j("POST",f"/api/floors/{p['floors'][0]['id']}/members/bulk",ms,timeout=300)
print("project",pid,flush=True)
ids={r.split("|")[0]:r.split("|")[1] for r in psql(f"select m.name,m.id from members m join floors f on f.id=m.floor_id where f.project_id='{pid}'").splitlines()}
beams=[m for m in ms if m["type"]=="GIR"][:29]
def edit(h,lst):
    for m in lst:
        b=dict(m,height=h,pos_z=round(3.0-h/2,3))
        for _ in range(4):
            s,_x,_y=a.req("PUT",f"/api/members/{ids[m['name']]}",b,timeout=60)
            if s!=409:break
            time.sleep(.2)
def snap():
    r=report(a,pid);return {d["name"]:(d["formwork_area"],d["concrete_volume"],d["calculation_status"]) for d in r["details"]},r["total_formwork_area"]
st,q=recalc(a,pid);print(f"初回 {st['status']} {q:.1f}s",flush=True)
for i,(h,delay) in enumerate(((.77,1.6),(.78,1.8),(.79,2.5),(.80,4.0),(.81,1.7))):
    edit(h,beams);time.sleep(30)
    st,q=recalc(a,pid);ref,t1=snap();print(f"静か h={h} {st['status']} {q:.1f}s 合計{t1}",flush=True)
    h2=round(h+.005,3)
    edit(h2,beams);time.sleep(delay)
    st,o=recalc(a,pid);r1,t2=snap();print(f"重なり h={h2} 遅れ{delay}s {st['status']} {o:.1f}s 合計{t2}",flush=True)
    edit(h2,beams[:1]);time.sleep(30)
    st,q2=recalc(a,pid);r2,t3=snap();print(f"同じ入力の静か {st['status']} {q2:.1f}s 合計{t3} 差{[(k,r1[k],r2.get(k)) for k in r1 if r1[k]!=r2.get(k)][:4]}",flush=True)
print("done",flush=True)
