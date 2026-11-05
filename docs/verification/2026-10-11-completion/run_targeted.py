import hashlib,json,os,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
label=sys.argv[1];tests=sys.argv[2:]
assert label.replace('-','').isalnum() and tests
OUT=HERE/label;OUT.mkdir(exist_ok=False)
c=json.loads((HERE/'environment.json').read_text())
def manifest():
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT/'backend').rglob('*.py'))
            if '__pycache__' not in p.parts and '.venv' not in p.parts}
before=manifest()
(OUT/'source-before.json').write_text(json.dumps(before,indent=2)+'\n')
cmd=['docker','run','--rm','--network',c['network'],'--read-only','--tmpfs','/tmp',
 '--user',str(os.getuid())+':'+str(os.getgid()),'-w','/app',
 '-v',str(ROOT/'backend')+':/app:ro','-v',str(OUT)+':/evidence:rw',
 '-e','DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/formwork_test_current',
 '-e','IMPORT_LOOP_TEST_DATABASE_URL=postgresql+asyncpg://postgres@auditdb:5432/formwork_test_import_loop',
 '-e','REDIS_URL=redis://127.0.0.1:1/0','-e','DEBUG=true','-e','PYTHONDONTWRITEBYTECODE=1',
 '-e','ANTHROPIC_API_KEY=','-e','GEMINI_API_KEY=',
 '--entrypoint','python',c['backend_image'],'-m','pytest','-q','--tb=short','-p','no:cacheprovider',
 '--junitxml=/evidence/result.junit.xml',*tests]
r=subprocess.run(cmd,capture_output=True,text=True,timeout=600)
(OUT/'stdout.log').write_text(r.stdout);(OUT/'stderr.log').write_text(r.stderr)
after=manifest()
(OUT/'source-after.json').write_text(json.dumps(after,indent=2)+'\n')
(OUT/'result.json').write_text(json.dumps({'status':'passed' if r.returncode==0 else 'failed',
    'exit_code':r.returncode,'source_unchanged':before==after,'tests':tests,
    'backend_image':c['backend_image']},indent=2)+'\n')
print(r.stdout[-9000:]);print('EXIT',r.returncode)
assert before==after,'Source changed during tests'
raise SystemExit(r.returncode)
