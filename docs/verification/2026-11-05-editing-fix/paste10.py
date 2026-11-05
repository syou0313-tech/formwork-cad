#!/usr/bin/env python3
"""柱 12・梁 17 に 29 行の貼り付け相当（1 行ずつ PUT）を 10 回。隔離環境の組織 g のみ。"""
import json, subprocess, sys, time, threading
sys.path.insert(0, sys.argv[0].rsplit("/",1)[0])
from load785 import login
STAT="select count(*) filter (where state='idle in transaction (aborted)'), count(*) filter (where state='idle in transaction'), count(*) from pg_stat_activity where datname='formwork_dev' and pid<>pg_backend_pid()"
def stat(): return subprocess.run(["docker","exec","fwfix-db","psql","-U","postgres","-d","formwork_dev","-Atc",STAT],capture_output=True,text=True).stdout.strip()
def main():
    a=login()
    p=a.j("POST","/api/projects",{"name":"貼り付け10回 接続確認"}); pid=p["id"]
    a.j("PUT",f"/api/projects/{pid}",{"settings":{"edge_face_policy":"exclude"}})
    fid=p["floors"][0]["id"]
    ms=[]
    for i in range(4):
        for j in range(3): ms.append(dict(type="COL",name=f"C{i}{j}",width=.6,depth=.6,height=3.0,pos_x=i*6.0,pos_y=j*6.0,pos_z=1.5))
    for j in range(3):
        for i in range(3): ms.append(dict(type="GIR",name=f"GX{i}{j}",width=6.0,depth=.3,height=.7,pos_x=i*6.0+3,pos_y=j*6.0,pos_z=2.65))
    for i in range(4):
        for j in range(2): ms.append(dict(type="GIR",name=f"GY{i}{j}",width=.3,depth=6.0,height=.7,pos_x=i*6.0,pos_y=j*6.0+3,pos_z=2.65))
    created=a.j("POST",f"/api/floors/{fid}/members/bulk",ms)
    assert len(created)==29
    ids={m["name"]:m["id"] for m in created}
    codes={}; max_put=0; health=[]
    for round_ in range(1,11):
        h=round(0.70+0.01*round_,2)
        round_codes={}
        for m in ms:
            body=dict(m)
            if m["type"]=="GIR":
                body["height"]=h; body["pos_z"]=round(3.0-h/2,3)
            s,raw,dt=a.req("PUT",f"/api/members/{ids[m['name']]}",body,timeout=60)
            if s==409:  # 画面と同じく読み直して再試行（古い入力を自動で上書きしないのは PUT の仕様）
                codes["409"]=codes.get("409",0)+1
                s,raw,dt=a.req("PUT",f"/api/members/{ids[m['name']]}",body,timeout=60)
            round_codes[s]=round_codes.get(s,0)+1
            max_put=max(max_put,dt)
            if s>=500: print("5xx",s,raw[:200])
        s,raw,dt=a.req("GET","/api/health",timeout=40)
        health.append((s,round(dt,3)))
        print(f"round {round_}: h={h} {round_codes} health={s} {dt:.3f}s aborted|idle_tx|all={stat()} max_put={max_put:.2f}",flush=True)
        for c,n in round_codes.items(): codes[str(c)]=codes.get(str(c),0)+n
        time.sleep(float(sys.argv[2]) if len(sys.argv)>2 else 3)
    print("codes",codes)
    time.sleep(15)
    print("settled aborted|idle_tx|all",stat())
    # 再計算（Celery 経路）＋進捗の配信を併用し、接続数を見る
    t=time.time(); acc=a.j("POST",f"/api/projects/{pid}/calculation/recalc",ok=(202,)); tid=acc["task_id"]
    peaks=[0]
    stop=[]
    def poll():
        while not stop:
            r=subprocess.run(["docker","exec","fwfix-db","psql","-U","postgres","-d","formwork_dev","-Atc","select client_addr, count(*) from pg_stat_activity where datname='formwork_dev' and pid<>pg_backend_pid() group by 1"],capture_output=True,text=True).stdout
            peaks.append(r.strip().replace("\n"," ; ")); time.sleep(1)
    th=threading.Thread(target=poll); th.start()
    import urllib.request
    sse=[]
    def stream():
        try:
            r=urllib.request.Request(f"http://127.0.0.1:8821/api/projects/{pid}/calculation/stream",headers={"X-Forwarded-For":"198.51.100.62"})
            with a.op.open(r,timeout=300) as res:
                for line in res:
                    if line.startswith(b"event:"): sse.append(line.strip().decode())
        except Exception as e: sse.append(repr(e))
    ts=threading.Thread(target=stream,daemon=True); ts.start()
    while time.time()-t<300:
        time.sleep(2)
        st=a.j("GET",f"/api/spatial-calc/tasks/{tid}")
        if st["status"] in("COMPLETED","FAILED"): break
    stop.append(1); th.join(); ts.join(timeout=10)
    print("SSE",sse[:1],sse[-2:],len(sse))
    print("recalc",st["status"],f"{time.time()-t:.1f}s")
    print("conn samples",peaks[1:][-4:],len(peaks))
    rep=a.j("GET",f"/api/projects/{pid}/calculation")
    h=0.80
    exp_b=round(2*h*5.4+.3*5.4,2); exp_bv=round(.3*h*5.4,3)
    bad=[]
    for d in rep["details"]:
        e=(7.2,1.08) if d["type"]=="COL" else (exp_b,exp_bv)
        if (d["formwork_area"],d["concrete_volume"])!=e or d["calculation_status"]!="calculated":
            bad.append((d["name"],d["formwork_area"],d["concrete_volume"],d["calculation_status"]))
    print("expected beam",exp_b,exp_bv,"mismatch",bad,"total",rep["total_formwork_area"],"expected total",round(12*7.2+17*exp_b,2),"completion",rep["completion"])
    print("project",pid)
main()
