from pathlib import Path
import json,subprocess,os
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
OUT=Path(json.loads((HERE/'source-export.json').read_text())['private_export_path']).parent
c=json.loads((HERE/'environment.json').read_text())
cmd=['docker','run','--rm','--user',str(os.getuid())+':'+str(os.getgid()),'--network',c['network'],
 '--read-only','--tmpfs','/tmp','-w','/tmp','-v',str(ROOT/'backend')+':/app:ro',
 '-v',str(HERE)+':/evidence:ro','-v',str(OUT)+':/input:ro',
 '-e','PYTHONPATH=/app:/evidence','-e','PYTHONDONTWRITEBYTECODE=1',
 '-e','DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/formwork_uacj_clone',
 '-e','DEBUG=true','-e','ANTHROPIC_API_KEY=','-e','GEMINI_API_KEY=',
 '--entrypoint','python',c['backend_image'],'/evidence/verify_restored_project.py']
r=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
if r.returncode:
    (HERE/'verify-clone.stderr.log').write_text(r.stderr)
    raise RuntimeError('Read-only clone verification failed')
result=json.loads(r.stdout)
(HERE/'clone-result.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({'status':result['status'],'member_count':result['tables']['members']['count'],
 'trigger_count':result['trigger_count'],'foreign_keys_checked':len(result['foreign_keys']),
 'geometry_and_input_csvs_identical':result['geometry_and_input_csvs_identical']}))
