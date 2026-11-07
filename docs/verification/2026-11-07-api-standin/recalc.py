import sys,json,time,urllib.request as U,urllib.error,http.cookiejar
op=U.build_opener(U.HTTPCookieProcessor(http.cookiejar.CookieJar()))
pid=sys.argv[1]; out=sys.argv[2]
B="http://127.0.0.1:8824"; XFF="198.51.100.131"
def call(m,p,b=None,t=None):
    r=U.Request(B+p,method=m,data=json.dumps(b).encode() if b is not None else None,headers={"Content-Type":"application/json","X-Forwarded-For":XFF,**({"Authorization":"Bearer "+t} if t else {})})
    try:
        with op.open(r,timeout=180) as x: return x.status,json.loads(x.read() or b'null')
    except urllib.error.HTTPError as e: return e.code,e.read().decode()[:800]
s,l=call("POST","/api/auth/login",{"email":"owner-c@audit-c.example.com","password":"Audit-Local-2026!"})
t=l.get("access_token") if isinstance(l,dict) else None; print("login",s)
s,r=call("POST",f"/api/projects/{pid}/calculation/recalc",{},t); print("recalc",s,str(r)[:300])
tid=r.get("task_id") if isinstance(r,dict) else None
for i in range(200):
    if not tid: break
    s,st=call("GET",f"/api/spatial-calc/tasks/{tid}",None,t)
    if isinstance(st,dict) and st.get("status") in ("COMPLETED","FAILED","SUCCESS","FAILURE"): print(st.get("status"),str(st)[:600]); break
    time.sleep(3)
s,c=call("GET",f"/api/projects/{pid}/calculation",None,t)
json.dump(c,open(out,"w",encoding="utf-8"),ensure_ascii=False,indent=0)
print({k:(v if not isinstance(v,(list,dict)) else f"<{type(v).__name__} {len(v)}>") for k,v in c.items()})
print(sorted(c["details"][0].keys()))
for d in c["details"]:
    print(d.get("type"),d.get("name"),"W",d.get("width"),"D",d.get("depth"),"H",d.get("height"),"型枠",d.get("formwork_area"),"体積",d.get("concrete_volume"),d.get("area_source"),d.get("calculation_status"),str(d.get("error") or "")[:60])
