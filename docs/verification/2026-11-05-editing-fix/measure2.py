#!/usr/bin/env python3
"""再計算の走行中に API の所要と行ロック待ちを測る（隔離環境の組織 g のみ）。"""
import json, subprocess, sys, threading, time
sys.path.insert(0, sys.argv[0].rsplit("/",1)[0])
from load785 import login
pid=open(sys.argv[1]).read().strip()
a=login()
# API の接続だけを見る（backend コンテナの IP）
ip=subprocess.run(["docker","inspect","-f","{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}","fwfix-backend"],capture_output=True,text=True).stdout.strip()
SQL=f"select extract(epoch from now()-query_start), coalesce(wait_event_type,'-'), left(regexp_replace(query,'\\s+',' ','g'),90) from pg_stat_activity where datname='formwork_dev' and state='active' and pid<>pg_backend_pid() and client_addr='{ip}' order by 1 desc limit 4;\n\\watch 0.2\n"
p=subprocess.Popen(["docker","exec","-i","fwfix-db","psql","-U","postgres","-d","formwork_dev","-At","-F","|"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
p.stdin.write(SQL); p.stdin.flush()
maxstmt={}; maxlock={}
def rd():
    for line in p.stdout:
        x=line.rstrip("\n").split("|",2)
        if len(x)<3: continue
        try: v=float(x[0])
        except: continue
        maxstmt[x[2]]=max(maxstmt.get(x[2],0),v)
        if x[1]=="Lock": maxlock[x[2]]=max(maxlock.get(x[2],0),v)
threading.Thread(target=rd,daemon=True).start()
detail=a.j("GET",f"/api/projects/{pid}/calculation")["details"]
wall=next(d for d in detail if d["name"]=="3F-WX22")
col=next(d for d in detail if d["name"]=="3F-C22")
members={m["id"]:m for f in a.j("GET",f"/api/projects/{pid}")["floors"] for m in f.get("members",[])}
m=members.get(col["id"])
base={"type":"COL","name":"3F-C22","width":.6,"depth":.6,"height":3.0,"pos_x":col["pos_x"],"pos_y":col["pos_y"],"pos_z":1.5}
t0=time.time(); tid=a.j("POST",f"/api/projects/{pid}/calculation/recalc",ok=(202,))["task_id"]
print("recalc 開始",flush=True)
log=[]
stop=[]
def scope():
    while not stop:
        s,raw,dt=a.req("GET",f"/api/projects/{pid}/calculation-scope",timeout=200); log.append(("scope",s,round(dt,2),round(time.time()-t0)))
        s,raw,dt=a.req("GET",f"/api/projects/{pid}/calculation",timeout=200); log.append(("calc",s,round(dt,2),round(time.time()-t0)))
        time.sleep(2)
def puts():
    while not stop:
        s,raw,dt=a.req("PUT",f"/api/members/{col['id']}",base,timeout=200); log.append(("put",s,round(dt,2),round(time.time()-t0)))
        time.sleep(3)
ts=[threading.Thread(target=scope),threading.Thread(target=puts)]
[t.start() for t in ts]
st={}
while time.time()-t0<900:
    time.sleep(5)
    st=a.j("GET",f"/api/spatial-calc/tasks/{tid}")
    if st["status"] in("COMPLETED","FAILED"): break
stop.append(1); [t.join() for t in ts]
print("recalc",st["status"],round(time.time()-t0),"s",st.get("error"))
for kind in("scope","calc","put"):
    xs=[l for l in log if l[0]==kind]
    codes={}
    for l in xs: codes[l[1]]=codes.get(l[1],0)+1
    print(kind,"回数",len(xs),"code",codes,"最大",max(l[2] for l in xs) if xs else None)
print("最長単文(API接続)",sorted(maxstmt.items(),key=lambda kv:-kv[1])[:4])
print("最長ロック待ち(API接続)",sorted(maxlock.items(),key=lambda kv:-kv[1])[:4])
p.kill()
