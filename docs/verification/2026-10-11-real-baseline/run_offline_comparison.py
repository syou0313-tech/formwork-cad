from pathlib import Path
import hashlib,json,subprocess
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
record=json.loads((HERE/'read-only-export.json').read_text())
OUT=Path(record['private_snapshot']).parent
RESULT=OUT/'offline-comparison'
RESULT.mkdir(exist_ok=False)
files=record['source_hashes']
assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==sha for p,sha in files.items())
cmd=['docker','run','--rm','--network','none','--read-only',
 '--tmpfs','/tmp:rw,nosuid,nodev,size=128m','--cap-drop','ALL','--security-opt','no-new-privileges',
 '-v',str(ROOT/'backend')+':/app:ro','-v',str(HERE)+':/audit:ro',
 '-v',str(OUT)+':/input:ro','-v',str(RESULT)+':/results:rw','-w','/tmp',
 '-e','PYTHONPATH=/app','-e','PYTHONDONTWRITEBYTECODE=1',
 '-e','PYTEST_DISABLE_PLUGIN_AUTOLOAD=1','-e','FORMWORK_BASELINE_RECALC=0',
 '-e','FORMWORK_BASELINE_UPDATE=0','-e','DEBUG=true',
 '-e','ANTHROPIC_API_KEY=','-e','GEMINI_API_KEY=',
 '--entrypoint','python',record['backend_image'],'-m','pytest','--noconftest',
 '-o','addopts=','-p','no:cacheprovider','-q','--rootdir=/tmp',
 '--junitxml=/results/offline-baseline.junit.xml','/audit/test_offline_saved_baseline.py']
r=subprocess.run(cmd,capture_output=True,text=True,timeout=90)
(RESULT/'pytest.stdout.log').write_text(r.stdout)
(RESULT/'pytest.stderr.log').write_text(r.stderr)
assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==sha for p,sha in files.items())
(HERE/'offline-run.json').write_text(json.dumps({'exit_code':r.returncode,
 'source_unchanged':True,'network':'none','recalculated':False,'baseline_updated':False,
 'backend_image':record['backend_image'],'result_path':str(RESULT)},indent=2)+'\n')
print(r.stdout)
if r.returncode not in (0,1):
    print('Runner error:',r.returncode)
raise SystemExit(r.returncode)
