#!/usr/bin/env python3
"""合成 5 階 785 部材の案件を隔離環境の組織 g に作り、再計算まで行う。出力: project_id"""
import json, sys, time, http.cookiejar, urllib.request, urllib.error
BASE="http://127.0.0.1:8821"; XFF="198.51.100.62"
class Api:
    def __init__(self):
        self.op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def req(self,m,p,body=None,timeout=120):
        data=None if body is None else json.dumps(body).encode()
        r=urllib.request.Request(BASE+p,data=data,method=m,headers={"Content-Type":"application/json","X-Forwarded-For":XFF})
        t=time.time()
        try:
            with self.op.open(r,timeout=timeout) as res:
                raw=res.read(); return res.status,raw,time.time()-t
        except urllib.error.HTTPError as e:
            return e.code,e.read(),time.time()-t
    def j(self,m,p,body=None,ok=(200,),timeout=120):
        s,raw,dt=self.req(m,p,body,timeout)
        if s not in ok: raise SystemExit(f"{m} {p} -> {s}: {raw[:400]!r}")
        return json.loads(raw) if raw else None
def login():
    a=Api(); a.j("POST","/api/auth/login",{"email":"owner-g@audit-g.example.com","password":"Audit-Local-2026!"}); return a
def floor_members(prefix):
    out=[]
    def add(t,n,w,d,h,x,y,z): out.append({"type":t,"name":f"{prefix}{n}","width":w,"depth":d,"height":h,"pos_x":x,"pos_y":y,"pos_z":z})
    for i in range(6):
        for j in range(5): add("COL",f"C{i}{j}",0.6,0.6,3.0,i*6.0,j*6.0,1.5)
    for j in range(5):
        for i in range(5): add("GIR",f"GX{i}{j}",6.0,0.3,0.7,i*6.0+3,j*6.0,2.65)
    for i in range(6):
        for j in range(4): add("GIR",f"GY{i}{j}",0.3,6.0,0.7,i*6.0,j*6.0+3,2.65)
    for i in range(5):
        for j in range(4): add("SLB",f"S{i}{j}",6.0,6.0,0.15,i*6.0+3,j*6.0+3,2.925)
    for j in range(5):
        for i in range(5): add("WAL",f"WX{i}{j}",5.4,0.18,2.3,i*6.0+3,j*6.0,1.15)
    for i in range(6):
        for j in range(4): add("WAL",f"WY{i}{j}",0.18,5.4,2.3,i*6.0,j*6.0+3,1.15)
    for k in range(9): add("WAL",f"WI{k}",3.0,0.15,2.3,3.0+(k%5)*6,1.5+(k%4)*6,1.15)
    assert len(out)==157
    return out
def main():
    a=login()
    p=a.j("POST","/api/projects",{"name":"合成785部材 計測用"}); pid=p["id"]
    a.j("PUT",f"/api/projects/{pid}",{"settings":{"edge_face_policy":"exclude"}})
    floors=[p["floors"][0]["id"]]
    for k in range(2,6):
        floors.append(a.j("POST",f"/api/projects/{pid}/floors",{"name":f"{k}F","elevation":(k-1)*3.0})["id"])
    first_wall=None
    for k,fid in enumerate(floors):
        t=time.time(); created=a.j("POST",f"/api/floors/{fid}/members/bulk",floor_members(f"{k+1}F-"),timeout=300)
        print(f"bulk floor {k+1}: {len(created)} {time.time()-t:.2f}s",flush=True)
        walls=[m for m in created if m["type"]=="WAL"][:6]
        for w in walls:
            a.j("POST",f"/api/members/{w['id']}/openings",{"type":"WINDOW","name":"O","width":1.2,"height":1.0,"offset_x":0.0,"offset_z":0.9})
    print("project",pid,flush=True)
    open(sys.argv[1],"w").write(pid)
    t=time.time(); acc=a.j("POST",f"/api/projects/{pid}/calculation/recalc",ok=(202,)); tid=acc["task_id"]
    while time.time()-t<1500:
        time.sleep(5)
        st=a.j("GET",f"/api/spatial-calc/tasks/{tid}")
        if st["status"] in("COMPLETED","FAILED"): break
    print("recalc",st["status"],f"{time.time()-t:.0f}s",json.dumps(st.get("error"),ensure_ascii=False)[:300],flush=True)
if __name__=="__main__": main()
