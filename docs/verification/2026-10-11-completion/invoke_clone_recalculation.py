from pathlib import Path
import subprocess
HERE=Path(__file__).resolve().parent
cmd=['docker','exec','formwork-completion-1011-clone-api','python','/evidence/run_clone_recalculation.py']
r=subprocess.run(cmd,capture_output=True,text=True,timeout=1500)
(HERE/'clone-recalculation.stdout.log').write_text(r.stdout)
(HERE/'clone-recalculation.stderr.log').write_text(r.stderr)
print(r.stdout[-3000:])
if r.returncode:raise RuntimeError('Isolated recalculation failed; inspect saved evidence')
