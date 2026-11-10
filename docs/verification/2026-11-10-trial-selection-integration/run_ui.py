"""Freeze frontend sources and check them with existing Node22 packages only."""
import hashlib, json, os, pathlib, shutil, subprocess, tempfile, time, sys
OUT = pathlib.Path(__file__).resolve().parent
ROOT = OUT.parents[2]
FRONT = ROOT / 'frontend'
BASE = pathlib.Path('/tmp/formwork-review-dependency-noe04s0g/node_modules')
NODE = pathlib.Path('/home/syou/.nvm/versions/node/v22.23.4/bin/node')
WORK = pathlib.Path(tempfile.mkdtemp(prefix='formwork-selection-ui-'))
COPY = WORK / 'frontend'
COPY.mkdir()
DEPS = COPY / 'node_modules'
DEPS.mkdir()
assert (BASE / '@testing-library/user-event/package.json').is_file()
for item in BASE.iterdir():
    if item.name.startswith('.'):
        continue
    if item.name.startswith('@'):
        scope = DEPS / item.name
        scope.mkdir()
        for package in item.iterdir():
            (scope / package.name).symlink_to(package.resolve(), target_is_directory=package.is_dir())
    else:
        (DEPS / item.name).symlink_to(item.resolve(), target_is_directory=item.is_dir())
# Runtime caches are local to this unique workspace, never symlinked to source deps.
(DEPS / '.vite').mkdir()
for name in ('package.json', 'package-lock.json', 'tsconfig.json', 'next-env.d.ts', 'next.config.mjs', 'tailwind.config.js', 'postcss.config.js', '.eslintrc.json', 'vitest.config.ts'):
    shutil.copy2(FRONT / name, COPY / name)
shutil.copytree(FRONT / 'src', COPY / 'src')
if (FRONT / 'public').is_dir():
    shutil.copytree(FRONT / 'public', COPY / 'public')
fixture = pathlib.Path('docs/verification/2026-11-09-independent-review-ui/synthetic-backend-envelopes.json')
(WORK / fixture).parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(ROOT / fixture, WORK / fixture)
def hashes(folder):
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (folder / 'src').rglob('*') if p.is_file()}
before = hashes(FRONT)
assert hashes(COPY) == before
env = {key: os.environ[key] for key in ('HOME', 'LANG', 'PATH') if key in os.environ}
env.update(NEXT_TELEMETRY_DISABLED='1', CI='1', PATH=str(NODE.parent) + ':' + env.get('PATH', ''))
checks = []
for name, args, timeout in [
    ('focused', ['node_modules/vitest/vitest.mjs', 'run', 'src/features/reading-review', 'src/hooks/useProjectLoading.test.tsx'], 180),
    ('typegen', ['node_modules/next/dist/bin/next', 'typegen'], 120),
    ('typecheck', ['node_modules/typescript/bin/tsc', '--noEmit', '--incremental', 'false'], 180),
    ('lint', ['node_modules/next/dist/bin/next', 'lint'], 180),
    ('tests', ['node_modules/vitest/vitest.mjs', 'run'], 300),
    ('build', ['node_modules/next/dist/bin/next', 'build'], 300),
]:
    if '--quick' in sys.argv and name not in ('focused', 'typegen', 'typecheck'):
        continue
    start = time.monotonic()
    with (OUT / ('ui-' + name + '.log')).open('w') as log:
        try:
            result = subprocess.run([str(NODE)] + args, cwd=COPY, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
            code = result.returncode
        except subprocess.TimeoutExpired:
            code = 'timeout'
    check = dict(name=name, exit_code=code, seconds=round(time.monotonic()-start, 2))
    checks.append(check)
    print(json.dumps(check), flush=True)
report = dict(workspace=str(WORK), checks=checks, source_hashes=before,
              source_unchanged_during_checks=before == hashes(FRONT),
              snapshot_unchanged_during_checks=before == hashes(COPY),
              dependencies='Existing original packages plus previously lock-verified user-event overlay. No installs or manifest/lock changes.',
              unverified=['Deployed UI/API, customer drawings, real AI, browser E2E, production npm audit.'])
(OUT / 'ui-verification.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({k:v for k,v in report.items() if k != 'source_hashes'}), flush=True)
