#!/usr/bin/env python3
"""785 部材案件で API の所要と最長の単文を測る。単文は pg_stat_activity を 0.1 秒ごとに読む（読取のみ）。"""
import json, subprocess, sys, threading, time, statistics
sys.path.insert(0, sys.argv[0].rsplit("/",1)[0])
from load785 import login
pid=open(sys.argv[1]).read().strip()
a=login()
SQL="select extract(epoch from now()-query_start), wait_event_type, left(regexp_replace(query,'\\s+',' ','g'),110) from pg_stat_activity where datname='formwork_dev' and state='active' and pid<>pg_backend_pid() order by 1 desc limit 3;\n\\watch 0.1\n"
class Poll:
    def __init__(self):
        self.p=subprocess.Popen(["docker","exec","-i","fwfix-db","psql","-U","postgres","-d","formwork_dev","-At","-F","|"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        self.p.stdin.write(SQL); self.p.stdin.flush()
        self.max={}
        self.t=threading.Thread(target=self.run,daemon=True); self.t.start()
    def run(self):
        for line in self.p.stdout:
            parts=line.rstrip("\n").split("|",2)
            if len(parts)<3: continue
            try: v=float(parts[0])
            except: continue
            q=parts[2]
            self.max[q]=max(self.max.get(q,0),v)
    def take(self):
        m=sorted(self.max.items(),key=lambda kv:-kv[1])[:2]; self.max={}; return m
    def stop(self): self.p.kill()
poll=Poll(); time.sleep(0.5); poll.take()
def run(label,m,path,body=None,n=2,timeout=300):
    ds=[];st=None;size=0
    for _ in range(n):
        s,raw,dt=a.req(m,path,body,timeout=timeout); ds.append(dt); st=s; size=len(raw)
    time.sleep(0.4)
    top=poll.take()
    print(f"{label}: HTTP {st} 所要 {max(ds):.2f}s（{n}回の最大）size={size} 最長単文 "+("; ".join(f"{v:.2f}s {q[:90]}" for q,v in top) or "0.1秒未満"),flush=True)
    return max(ds), (top[0][1] if top else 0)
res={}
for lab,m,p in [
 ("GET /calculation","GET",f"/api/projects/{pid}/calculation"),
 ("GET /calculation?mode=net","GET",f"/api/projects/{pid}/calculation?mode=net"),
 ("GET /calculation?mode=diff","GET",f"/api/projects/{pid}/calculation?mode=diff"),
 ("GET /calculation-scope","GET",f"/api/projects/{pid}/calculation-scope"),
 ("GET /floors/members 一覧","GET",f"/api/projects/{pid}"),
 ("帳票 calculation-report","GET",f"/api/projects/{pid}/export/calculation-report"),
 ("帳票 internal-breakdown","GET",f"/api/projects/{pid}/export/internal-breakdown"),
 ("帳票 internal-breakdown/rows","GET",f"/api/projects/{pid}/export/internal-breakdown/rows"),
 ("帳票 audit-report","GET",f"/api/projects/{pid}/export/audit-report"),
 ("帳票 excel","GET",f"/api/projects/{pid}/export/excel"),
 ("帳票 pdf","GET",f"/api/projects/{pid}/export/pdf"),
 ("帳票 csv","GET",f"/api/projects/{pid}/export/csv"),
 ("mlit 型枠","GET",f"/api/projects/{pid}/export/mlit/formwork"),
]:
    res[lab]=run(lab,m,p)
poll.stop()
print(json.dumps(res,ensure_ascii=False))
