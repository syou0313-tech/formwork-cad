#!/usr/bin/env python3
"""785 部材の再計算＋進捗の配信 3 本を併用したときの API 接続数を見る（隔離環境の組織 g のみ）。"""
import subprocess, sys, threading, time, urllib.request
sys.path.insert(0, sys.argv[0].rsplit("/",1)[0])
from load785 import login
pid=open(sys.argv[1]).read().strip(); a=login()
ip=subprocess.run(["docker","inspect","-f","{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}","fwfix-backend"],capture_output=True,text=True).stdout.strip()
# 入力を変えて再計算を実際に走らせる
d=a.j("GET",f"/api/projects/{pid}/calculation")["details"]; c=next(x for x in d if x["name"]=="2F-C11")
s=a.req("PUT",f"/api/members/{c['id']}",{"type":"COL","name":"2F-C11","width":.6,"depth":.6,"height":3.0,"pos_x":c["pos_x"],"pos_y":c["pos_y"],"pos_z":1.5})[0]; print("PUT",s)
t0=time.time(); tid=a.j("POST",f"/api/projects/{pid}/calculation/recalc",ok=(202,))["task_id"]
sse={0:[],1:[],2:[]}
def stream(i):
    try:
        r=urllib.request.Request(f"http://127.0.0.1:8821/api/projects/{pid}/calculation/stream",headers={"X-Forwarded-For":"198.51.100.62"})
        with a.op.open(r,timeout=900) as res:
            for line in res:
                if line.startswith(b"event:"): sse[i].append(line.strip().decode())
    except Exception as e: sse[i].append(repr(e))
ts=[threading.Thread(target=stream,args=(i,),daemon=True) for i in sse]; [t.start() for t in ts]
SQL=f"select count(*), count(*) filter (where state='idle in transaction'), count(*) filter (where state='idle in transaction (aborted)') from pg_stat_activity where datname='formwork_dev' and client_addr='{ip}'"
peak=[0,0,0]; st={}
while time.time()-t0<900:
    time.sleep(1)
    r=subprocess.run(["docker","exec","fwfix-db","psql","-U","postgres","-d","formwork_dev","-At","-F"," ","-c",SQL],capture_output=True,text=True).stdout.split()
    peak=[max(x,int(y)) for x,y in zip(peak,r)]
    if int(time.time()-t0)%5==0:
        st=a.j("GET",f"/api/spatial-calc/tasks/{tid}")
        if st["status"] in("COMPLETED","FAILED"): break
print("recalc",st.get("status"),round(time.time()-t0),"s  API接続の最大 全体|取引中|中断",peak)
[t.join(timeout=10) for t in ts]
print("配信",{i:(len(v),v[-1] if v else None) for i,v in sse.items()})
