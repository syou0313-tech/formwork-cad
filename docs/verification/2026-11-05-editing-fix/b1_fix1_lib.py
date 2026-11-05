import json, subprocess, time, http.cookiejar, urllib.request, urllib.error, threading, uuid
BASE="http://127.0.0.1:8821"; XFF="198.51.100.62"
class Api:
    def __init__(self):
        self.op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def req(self,m,p,body=None,timeout=120,data=None,headers=None):
        d=data if data is not None else (None if body is None else json.dumps(body).encode())
        h={"Content-Type":"application/json","X-Forwarded-For":XFF}
        if headers: h.update(headers)
        r=urllib.request.Request(BASE+p,data=d,method=m,headers=h)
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
def login(role="owner"):
    a=Api(); a.j("POST","/api/auth/login",{"email":f"{role}-g@audit-g.example.com","password":"Audit-Local-2026!"}); return a
def psql(sql):
    return subprocess.run(["docker","exec","fwfix-db","psql","-U","postgres","-d","formwork_dev","-Atc",sql],capture_output=True,text=True).stdout.strip()
STAT="select count(*) filter (where state='idle in transaction (aborted)'), count(*) filter (where state='idle in transaction'), count(*) filter (where state='active'), count(*) from pg_stat_activity where datname='formwork_dev' and pid<>pg_backend_pid()"
def stat(): return psql(STAT)
def frame():
    ms=[]
    for i in range(4):
        for j in range(3): ms.append(dict(type="COL",name=f"C{i}{j}",width=.6,depth=.6,height=3.0,pos_x=i*6.0,pos_y=j*6.0,pos_z=1.5))
    for j in range(3):
        for i in range(3): ms.append(dict(type="GIR",name=f"GX{i}{j}",width=6.0,depth=.3,height=.7,pos_x=i*6.0+3,pos_y=j*6.0,pos_z=2.65))
    for i in range(4):
        for j in range(2): ms.append(dict(type="GIR",name=f"GY{i}{j}",width=.3,depth=6.0,height=.7,pos_x=i*6.0,pos_y=j*6.0+3,pos_z=2.65))
    return ms
def new_project(a,name,extra=()):
    p=a.j("POST","/api/projects",{"name":name}); pid=p["id"]
    a.j("PUT",f"/api/projects/{pid}",{"settings":{"edge_face_policy":"exclude"}})
    fid=p["floors"][0]["id"]
    ms=frame()+list(extra)
    created=a.j("POST",f"/api/floors/{fid}/members/bulk",ms)
    return pid,fid,ms,{m["name"]:m["id"] for m in created}
def recalc(a,pid,wait=300):
    t=time.time(); acc=a.j("POST",f"/api/projects/{pid}/calculation/recalc",ok=(202,)); tid=acc["task_id"]
    while time.time()-t<wait:
        time.sleep(0.5)
        st=a.j("GET",f"/api/spatial-calc/tasks/{tid}")
        if st["status"] in("COMPLETED","FAILED"): return st,time.time()-t
    return st,time.time()-t
def report(a,pid): return a.j("GET",f"/api/projects/{pid}/calculation")
def check(rep,h,extra=None):
    exp_b=round(2*h*5.4+.3*5.4+1e-9,2); exp_v=round(.3*h*5.4+1e-9,3)
    bad=[]
    for d in rep["details"]:
        if extra and d["name"] in extra: e=extra[d["name"]]
        elif d["type"]=="COL": e=(7.2,1.08)
        else: e=(exp_b,exp_v)
        if (d["formwork_area"],d["concrete_volume"])!=e or d["calculation_status"]!="calculated":
            bad.append((d["name"],d["formwork_area"],d["concrete_volume"],d["calculation_status"],"期待",e))
    return bad
