"""Finite API metadata observer. Never stores request bodies, headers or raw logs."""
from collections import Counter
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import signal
import time
import urllib.request

HERE=Path(__file__).resolve().parent


def clean_path(path):
    path=path.split('?',1)[0]
    parts=path.split('/')
    return '/'.join('[redacted]' if len(part)>36 else part for part in parts)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--since',default='2026-11-09T00:20:00Z')
    args=parser.parse_args()
    initial=json.loads((HERE/'latest.json').read_text())
    deadline=time.monotonic()+initial['remaining_seconds']
    cursor=args.since
    seen=set();counts=Counter();slow_count=0;server_error_count=0;iterations=0
    last_public_check=0;public_health=None
    while time.monotonic()<deadline:
        now=datetime.now(timezone.utc)
        run=subprocess.run(['docker','logs','--since',cursor,'--tail','5000','formwork-backend-dev'],
                           capture_output=True,text=True,timeout=15)
        newest=cursor
        if run.returncode==0:
            for line in (run.stdout+'\n'+run.stderr).splitlines():
                if not line.startswith('{'):continue
                try:row=json.loads(line)
                except ValueError:continue
                stamp=row.get('timestamp','')
                if not stamp:continue
                if stamp>newest:newest=stamp
                if not isinstance(row.get('path'),str) or not isinstance(row.get('status_code'),int):continue
                path=clean_path(row['path']);key=(stamp,row.get('method'),path,row['status_code'])
                if key in seen:continue
                seen.add(key);counts[str(row['status_code'])]+=1
                ms=float(row.get('process_time_ms') or 0)
                severe=row['status_code']>=500;slow=ms>5000
                server_error_count+=severe;slow_count+=slow
                if severe or slow:
                    event={'timestamp':stamp,'method':row.get('method'),'path':path,
                           'status':row['status_code'],'process_time_ms':ms}
                    with (HERE/'http-events.jsonl').open('a') as stream:stream.write(json.dumps(event)+'\n')
                    print(json.dumps(event),flush=True)
            # Overlap one second and deduplicate to tolerate out-of-order log writes.
            try:cursor=(datetime.fromisoformat(newest.replace('Z','+00:00'))-timedelta(seconds=1)).isoformat()
            except ValueError:cursor=now.isoformat()
        if time.monotonic()-last_public_check>300:
            try:
                req=urllib.request.Request('https://regular-varsity-reverend.ngrok-free.dev/api/health',
                                           headers={'ngrok-skip-browser-warning':'1'})
                with urllib.request.urlopen(req,timeout=10) as response:
                    public_health=response.status==200 and json.load(response).get('status')=='healthy'
            except Exception:public_health=False
            last_public_check=time.monotonic()
        iterations+=1
        state={'at':now.isoformat(),'running':True,'iterations':iterations,'api_status_counts':dict(counts),
               'server_error_count':server_error_count,'slow_over_5s_count':slow_count,
               'public_health':public_health,'raw_logs_stored':False}
        (HERE/'http-latest.json').write_text(json.dumps(state,indent=2)+'\n')
        time.sleep(min(30,max(0,deadline-time.monotonic())))
    state['running']=False
    (HERE/'http-latest.json').write_text(json.dumps(state,indent=2)+'\n')
    print(json.dumps({'event':'http_watch_finished',**state}),flush=True)


if __name__=='__main__':
    def interrupted(signum, frame):
        path=HERE/'http-latest.json'
        if path.exists():
            state=json.loads(path.read_text());state['running']=False;state['stopped_by_signal']=signum
            path.write_text(json.dumps(state,indent=2)+'\n')
        raise SystemExit(128+signum)
    signal.signal(signal.SIGTERM,interrupted)
    main()
