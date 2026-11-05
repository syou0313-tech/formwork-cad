from pathlib import Path
import json,subprocess
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
OUT=Path(json.loads((HERE/'source-export.json').read_text())['private_export_path']).parent
config=json.loads((HERE/'environment.json').read_text())
assert config['network']=='formwork-completion-1011-internal'
assert subprocess.check_output(['docker','network','inspect',config['network'],'--format','{{.Internal}}'],text=True).strip()=='true'
assert not (HERE/'clone-result.json').exists()
r=subprocess.run(['docker','exec','-i',config['database_container'],'psql','-X','-U','postgres','-d','formwork_uacj_clone','--single-transaction','-v','ON_ERROR_STOP=1'],input=(OUT/'source-schema.sql').read_bytes(),capture_output=True,timeout=90)
(HERE/'schema-restore.log').write_bytes(r.stdout+r.stderr)
if r.returncode:raise RuntimeError('Schema restore failed; see schema-restore.log')
cmd=['docker','run','--rm','--network',config['network'],'--read-only','--tmpfs','/tmp',
 '--cap-drop','ALL','--security-opt','no-new-privileges','-w','/tmp',
 '-v',str(ROOT/'backend')+':/app:ro','-v',str(HERE)+':/evidence:rw','-v',str(OUT)+':/input:ro',
 '-e','PYTHONPATH=/app:/evidence','-e','PYTHONDONTWRITEBYTECODE=1',
 '-e','DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/formwork_uacj_clone',
 '-e','DEBUG=true','-e','ANTHROPIC_API_KEY=','-e','GEMINI_API_KEY=',
 '--entrypoint','python',config['backend_image'],'/evidence/restore_project.py']
r=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
(HERE/'clone.stdout.log').write_text(r.stdout);(HERE/'clone.stderr.log').write_text(r.stderr)
print(r.stdout)
if r.returncode:raise RuntimeError('Clone restore failed; see clone logs')
