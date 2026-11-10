"""Freeze frontend sources and check them with existing Node22 packages only."""
import hashlib, json, os, pathlib, shutil, subprocess, tempfile, time, sys
OUT = pathlib.Path(__file__).resolve().parent
ROOT = OUT.parents[2]
FRONT = ROOT / 'frontend'
BASE = pathlib.Path('/tmp/formwork-security-fix-gqq7a9xu/lifecycle-install/node_modules')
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
    files = [p for p in (folder / 'src').rglob('*') if p.is_file()]
    files += [folder / name for name in ('package.json', 'package-lock.json', 'tsconfig.json',
              'next.config.mjs', 'tailwind.config.js', 'postcss.config.js', '.eslintrc.json', 'vitest.config.ts')]
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
before = hashes(FRONT)
assert hashes(COPY) == before
env = {key: os.environ[key] for key in ('HOME', 'LANG', 'PATH') if key in os.environ}
env.update(NEXT_TELEMETRY_DISABLED='1', CI='1', PATH=str(NODE.parent) + ':' + env.get('PATH', ''))
if os.environ.get('BACKEND_INTERNAL_URL'):
    env['BACKEND_INTERNAL_URL'] = os.environ['BACKEND_INTERNAL_URL']
checks = []
for config in ('user.npmrc', 'global.npmrc'):
    (WORK / config).write_text('')
for name, args, timeout in [
    ('focused', ['node_modules/vitest/vitest.mjs', 'run', 'src/features/reading-review', 'src/hooks/useProjectLoading.test.tsx', '--maxWorkers', '2'], 180),
    ('typegen', ['node_modules/next/dist/bin/next', 'typegen'], 120),
    ('typecheck', ['node_modules/typescript/bin/tsc', '--noEmit', '--incremental', 'false'], 180),
    ('audit', [str(NODE.parent.parent / 'lib/node_modules/npm/bin/npm-cli.js'), 'audit',
               '--omit=dev', '--audit-level=moderate', '--json', '--registry=https://registry.npmjs.org',
               '--userconfig=' + str(WORK / 'user.npmrc'), '--globalconfig=' + str(WORK / 'global.npmrc'),
               '--cache', str(WORK / 'npm-cache')], 120),
    ('lint', ['node_modules/next/dist/bin/next', 'lint'], 180),
    ('tests', ['node_modules/vitest/vitest.mjs', 'run', '--maxWorkers', '2'], 300),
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
    if code != 0:
        break
report = dict(workspace=str(WORK), checks=checks, source_hashes=before,
              backend_internal_url=env.get('BACKEND_INTERNAL_URL', 'default'),
              source_unchanged_during_checks=before == hashes(FRONT),
              snapshot_unchanged_during_checks=before == hashes(COPY),
              dependencies='Adopted minimal security candidate. Isolated lifecycle npm-ci dependencies; package/lock byte equality and installed versions checked. Repository node_modules untouched.',
              unverified=['Deployed UI/API, customer drawings, real AI, final deployed Docker image.'])
(OUT / 'ui-verification.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({k:v for k,v in report.items() if k != 'source_hashes'}), flush=True)
raise SystemExit(any(check['exit_code'] != 0 for check in checks)
                 or not report['source_unchanged_during_checks']
                 or not report['snapshot_unchanged_during_checks'])
