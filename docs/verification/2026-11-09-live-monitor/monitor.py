"""Finite, read-only CAD activity monitor; customer snapshots stay outside git."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import signal
import time
import urllib.request
from uuid import UUID

HERE = Path(__file__).resolve().parent
PRIVATE = Path('/tmp/formwork-live-monitor-20261109')
SUMMARY_SQL = """
WITH stats AS (
 SELECT f.project_id, count(*) AS members,
  count(*) FILTER (WHERE m.is_confirmed) AS confirmed,
  count(*) FILTER (WHERE m.needs_review) AS needs_review,
  count(*) FILTER (WHERE m.formwork_area IS NOT NULL OR m.formwork_area_sfcgal IS NOT NULL) AS calculated,
  count(*) FILTER (WHERE m.formwork_area < 0 OR m.formwork_area_sfcgal < 0 OR m.concrete_volume < 0) AS negative_quantities,
  md5(string_agg(md5(jsonb_build_array(m.id,m.type,m.width,m.height,m.depth,m.pos_x,m.pos_y,m.pos_z,
   m.offset_x,m.offset_y,m.offset_z,m.is_confirmed,m.is_locked,m.is_locked_by_approval,m.needs_review,
   m.formwork_area,m.formwork_area_sfcgal,m.concrete_volume,m.properties,m.source_drawing_id,m.source_page)::text),'' ORDER BY m.id)) AS fingerprint
 FROM members m JOIN floors f ON f.id=m.floor_id WHERE NOT coalesce(m.is_deleted,false)
 GROUP BY f.project_id
), ds AS (SELECT project_id,count(*) AS drawings,max(created_at) AS last_drawing FROM drawings GROUP BY project_id),
hs AS (SELECT project_id,count(*) AS calculations,max(created_at) AS last_calculation FROM calculation_histories GROUP BY project_id)
SELECT jsonb_build_object('at',now(),
 'projects',(SELECT coalesce(jsonb_agg(jsonb_build_object('id',p.id,'created_at',p.created_at,
  'status',p.settings->>'status','stale_at',p.calculation_stale_at,'stats',to_jsonb(s)-'project_id',
  'drawings',coalesce(d.drawings,0),'last_drawing',d.last_drawing,
  'calculations',coalesce(h.calculations,0),'last_calculation',h.last_calculation) ORDER BY p.id),'[]'::jsonb)
  FROM projects p LEFT JOIN stats s ON s.project_id=p.id LEFT JOIN ds d ON d.project_id=p.id LEFT JOIN hs h ON h.project_id=p.id),
 'tasks',(SELECT coalesce(jsonb_agg(x),'[]'::jsonb) FROM (SELECT id,name,status,created_at,updated_at,
   (error IS NOT NULL AND error<>'') AS has_error,
   result->'data_committed' AS data_committed,result->'calculation_completed' AS calculation_completed,
   result->'members_created' AS members_created
  FROM background_tasks WHERE created_at >= now()-interval '2 hours' OR status::text IN ('PENDING','RUNNING')
  ORDER BY updated_at DESC LIMIT 60) x),
 'sessions',(SELECT coalesce(jsonb_agg(x),'[]'::jsonb) FROM (SELECT id,project_id,status,updated_at
  FROM import_sessions WHERE updated_at >= now()-interval '2 hours' ORDER BY updated_at DESC LIMIT 30) x));
"""


def query(sql):
    wrapped = "BEGIN TRANSACTION READ ONLY; SET LOCAL statement_timeout='8s'; SET LOCAL lock_timeout='500ms';\n" + sql + "\nROLLBACK;"
    run = subprocess.run(['docker','exec','-i','formwork-db-dev','psql','-X','-U','postgres','-d','formwork_dev',
                          '-qAt','-v','ON_ERROR_STOP=1'], input=wrapped, capture_output=True, text=True, timeout=15)
    if run.returncode:
        raise RuntimeError('read_only_query_failed')
    lines = [line for line in run.stdout.splitlines() if line.startswith('{')]
    if len(lines) != 1:
        raise RuntimeError('unexpected_query_output')
    return json.loads(lines[0])


def snapshot(project_id, at):
    project_id = str(UUID(project_id))
    sql = """
    SELECT jsonb_build_object('at',now(),
     'project',(SELECT to_jsonb(p) FROM projects p WHERE p.id='{pid}'),
     'floors',(SELECT coalesce(jsonb_agg(f),'[]') FROM floors f WHERE f.project_id='{pid}'),
     'grids',(SELECT coalesce(jsonb_agg(g),'[]') FROM grids g JOIN floors f ON f.id=g.floor_id WHERE f.project_id='{pid}'),
     'members',(SELECT coalesce(jsonb_agg(x),'[]') FROM (SELECT m.id,m.floor_id,m.name,m.type,
       m.width,m.height,m.depth,m.pos_x,m.pos_y,m.pos_z,m.offset_x,m.offset_y,m.offset_z,
       m.grid_id_x,m.grid_id_y,m.column_role,m.bottom_elevation,m.top_elevation,m.elevation_reference,
       m.is_confirmed,m.is_locked,m.is_locked_by_approval,m.needs_review,m.review_reason,m.review_source,
       m.formwork_area,m.formwork_area_sfcgal,m.concrete_volume,m.solid_volume,m.effective_area,
       m.integrity_status,m.integrity_message,m.confidence_score,m.bottom_face_policy,m.properties,
       m.source_drawing_id,m.source_page,m.source_bbox,m.ai_extracted,
       ST_AsText(m.geometry,17) AS geometry_wkt
       FROM members m JOIN floors f ON f.id=m.floor_id
       WHERE f.project_id='{pid}' AND NOT coalesce(m.is_deleted,false)) x),
     'drawings',(SELECT coalesce(jsonb_agg(d),'[]') FROM drawings d WHERE d.project_id='{pid}'),
     'reasons',(SELECT coalesce(jsonb_agg(r),'[]') FROM (SELECT DISTINCT ON (member_id,calculation_type) *
       FROM calculation_reasons WHERE project_id='{pid}' ORDER BY member_id,calculation_type,created_at DESC,id DESC) r),
     'openings',(SELECT coalesce(jsonb_agg(o),'[]') FROM openings o JOIN members m ON m.id=o.member_id
       JOIN floors f ON f.id=m.floor_id WHERE f.project_id='{pid}'),
     'tasks',(SELECT coalesce(jsonb_agg(t),'[]') FROM (SELECT id,name,status,result,error,created_at,updated_at
       FROM background_tasks WHERE name LIKE '%{pid}%' ORDER BY updated_at DESC LIMIT 10) t),
     'histories',(SELECT coalesce(jsonb_agg(h),'[]') FROM (SELECT * FROM calculation_histories
       WHERE project_id='{pid}' ORDER BY created_at DESC LIMIT 5) h));
    """.format(pid=project_id)
    data = query(sql)
    data['complete_project_snapshot'] = bool(data.get('project'))
    data['stable_calculation_state'] = bool(data.get('project')) and not any(
        task.get('status') in ('PENDING','RUNNING') for task in data.get('tasks',[]))
    stamp = datetime.now(timezone.utc).strftime('%H%M%S')
    path = PRIVATE / (project_id+'-'+stamp+'.json')
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    path.chmod(0o600)
    return str(path)


def emit(event):
    event = {'observed_at':datetime.now(timezone.utc).isoformat(),**event}
    with (HERE/'events.jsonl').open('a') as stream:
        stream.write(json.dumps(event,ensure_ascii=False)+'\n')
    print(json.dumps(event,ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--minutes',type=float,default=60)
    parser.add_argument('--interval',type=float,default=30)
    parser.add_argument('--once',action='store_true')
    args=parser.parse_args()
    PRIVATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    PRIVATE.chmod(0o700)
    deadline=time.monotonic()+args.minutes*60
    old_projects={};old_tasks={};old_sessions={};first=True;previous_health=None;iterations=0
    emit({'event':'monitor_started','minutes':args.minutes,'interval_seconds':args.interval,'read_only':True})
    while time.monotonic()<deadline:
        try:
            state=query(SUMMARY_SQL);iterations+=1
            try:
                with urllib.request.urlopen('http://127.0.0.1:8800/api/health',timeout=5) as response:
                    health=response.status==200 and json.load(response).get('status')=='healthy'
            except Exception:
                health=False
            if previous_health is None or health!=previous_health:
                emit({'event':'health','healthy':health})
            previous_health=health
            recent_ids={'8d523579-4222-4e79-a2dc-6f1b46d3987f'}
            for task in state['tasks']:
                import re
                recent_ids.update(re.findall(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',task['name']))
                if old_tasks.get(task['id'])!=task:
                    emit({'event':'task','id':task['id'],'status':task['status'],'has_error':task['has_error'],
                          'members_created':task['members_created'],'data_committed':task['data_committed'],
                          'calculation_completed':task['calculation_completed'],'updated_at':task['updated_at']})
                old_tasks[task['id']]=task
            for session in state['sessions']:
                recent_ids.add(session['project_id'])
                if old_sessions.get(session['id'])!=session:
                    emit({'event':'import_session',**session})
                old_sessions[session['id']]=session
            for project in state['projects']:
                changed=project!=old_projects.get(project['id'])
                if changed and (not first or project['id'] in recent_ids):
                    private_file=snapshot(project['id'],state['at'])
                    # No original drawing names, paths, contents or customer names enter git evidence.
                    emit({'event':'project','id':project['id'],'stats':project['stats'],
                          'drawings':project['drawings'],'calculations':project['calculations'],
                          'status':project['status'],'stale_at':project['stale_at']})
                old_projects[project['id']]=project
            status={'at':state['at'],'running':True,'iterations':iterations,'healthy':health,
                    'projects':state['projects'],'tasks':state['tasks'],'sessions':state['sessions'],
                    'remaining_seconds':max(0,round(deadline-time.monotonic()))}
            (HERE/'latest.json').write_text(json.dumps(status,ensure_ascii=False,indent=2)+'\n')
            first=False
        except Exception as error:
            emit({'event':'monitor_error','error_type':type(error).__name__})
        if args.once:break
        time.sleep(min(args.interval,max(0,deadline-time.monotonic())))
    emit({'event':'monitor_finished','iterations':iterations})
    path=HERE/'latest.json'
    if path.exists():
        status=json.loads(path.read_text());status['running']=False
        path.write_text(json.dumps(status,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':
    def interrupted(signum, frame):
        emit({'event':'monitor_interrupted','signal':signum})
        path=HERE/'latest.json'
        if path.exists():
            state=json.loads(path.read_text());state['running']=False
            state['stopped_by_signal']=signum
            path.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n')
        raise SystemExit(128+signum)
    signal.signal(signal.SIGTERM,interrupted)
    main()
