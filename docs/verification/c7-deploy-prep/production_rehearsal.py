"""G6: DEBUG=false の起動検査・API/Redis/worker・認証を隔離で予行する。

flock ~/.claude/autorun/heavy.lock python3 production_rehearsal.py <報告フォルダ>
既存CI検証器のイメージと呼出し部品を再利用。公開サービスの操作・鍵生成は行わない。
"""
import ast
import argparse
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
LOCK = Path('/home/syou/.claude/autorun/heavy.lock')


def require_lock():
    parent = os.getppid()
    for _ in range(8):
        args = Path(f'/proc/{parent}/cmdline').read_bytes().split(b'\0')
        if args and Path(os.fsdecode(args[0])).name == 'flock' and os.fsencode(LOCK) in args:
            break
        status = Path(f'/proc/{parent}/status').read_text()
        parent = int(re.search(r'^PPid:\s+(\d+)', status, re.M)[1])
        if not parent:
            raise RuntimeError('heavy.lock is required')
    else:
        raise RuntimeError('heavy.lock is required')
    with LOCK.open() as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
    raise RuntimeError('heavy.lock is not held')


def fixture_values():
    # 実在の鍵や.envを読まない。既存試験の辞書だけを取得し、新しい鍵は生成しない。
    path = ROOT / 'backend/tests/test_ai_config.py'
    tree = ast.parse(path.read_text())
    node = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == 'GOOD_PRODUCTION_VALUES' for t in n.targets))
    assert all(isinstance(n, (ast.Dict, ast.Constant, ast.BinOp, ast.Mult)) for n in ast.walk(node))
    return eval(compile(ast.Expression(node), str(path), 'eval'), {'__builtins__': {}})


def main(output, image=None):
    require_lock()
    output.mkdir(parents=True, exist_ok=True)
    previous_argv = sys.argv
    sys.argv = ['run_ci_backend.py', 'guardg6runtime']
    try:
        helper = runpy.run_path(str(HERE.parent / 'completion-condition-1/run_ci_backend.py'))
    finally:
        sys.argv = previous_argv
    run = helper['run']
    images = [image or helper['IMAGE'], helper['DB_IMAGE'], helper['REDIS_IMAGE']]
    for tag in images:
        labels = json.loads(run(['docker', 'image', 'inspect', tag, '--format', '{{json .Config.Labels}}'])) or {}
        assert 'com.docker.compose.project' not in labels
    prefix = 'fwc1-ci-guardg6-runtime-' + uuid4().hex[:8]
    network, db, redis, api, worker = [prefix + suffix for suffix in ('-net', '-db', '-redis', '-api', '-worker')]
    workspace = Path(tempfile.mkdtemp(prefix='fwc1-ci-guardg6-source-'))
    source = workspace / 'backend'
    shutil.copytree(ROOT / 'backend', source,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.pytest_cache', 'uploads', '.env*'))
    (source / 'uploads').mkdir(exist_ok=True)
    probe_source = workspace / 'guard-tools'
    probe_source.mkdir()
    shutil.copy2(HERE / 'production_probe.py', probe_source / 'production_probe.py')
    source_hash = helper['tree_hash'](source)
    values = fixture_values()
    env = {
        **{key: str(value).lower() if isinstance(value, bool) else value for key, value in values.items()},
        'DATABASE_URL': f'postgresql://postgres:postgres@{db}:5432/formwork_guard_g6',
        'REDIS_URL': f'redis://{redis}:6379/0', 'GEMINI_API_KEY': '', 'ANTHROPIC_API_KEY': '',
        'SENTRY_DSN': '', 'SQL_ECHO': 'false',
        'PYTHONDONTWRITEBYTECODE': '1',
    }
    report = {'started_at_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'commit': run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD']),
              'image_reference': images[0],
              'image_id': run(['docker', 'image', 'inspect', images[0], '--format', '{{.Id}}']),
              'source_tree_sha256': source_hash, 'probe_tree_sha256': helper['tree_hash'](probe_source),
              'env_names': sorted(env),
              'startup_failures': [], 'steps': [], 'exit_code': 1}
    temporary_names = []

    def command(name, command_args, overrides=None, detached=False):
        chosen = {**env, **(overrides or {})}
        args = ['docker', 'run', '--rm', '--pull', 'never', '--name', name, '--network', network]
        if detached:
            args += ['-d']
        args += ['--mount', f'type=bind,source={source},target=/app',
                 '--mount', f'type=bind,source={probe_source},target=/guard,readonly', '--workdir', '/app']
        for key in chosen:
            args += ['-e', key]
        args += ['--entrypoint', 'bash', images[0], '/app/entrypoint.sh', *command_args]
        return args, {**os.environ, **chosen}

    api_args = ['uvicorn', 'src.main:app', '--host', '0.0.0.0', '--port', '8000']
    worker_args = ['celery', '-A', 'src.celery_app:celery_app', 'worker', '--loglevel=info', '--concurrency=2']

    def probe(mode, timeout=30):
        result = subprocess.run(['docker', 'exec', api, 'python', '/guard/production_probe.py', mode],
                                capture_output=True, text=True, timeout=timeout)
        line = next((line for line in result.stdout.splitlines() if line.startswith('GUARD_RESULT=')), None)
        if result.returncode or not line:
            raise RuntimeError('probe failed: ' + mode)
        return json.loads(line.split('=', 1)[1])

    def wait_for_worker():
        for _ in range(10):
            try:
                return probe('worker')
            except RuntimeError:
                time.sleep(1)
        raise RuntimeError('isolated worker did not respond')

    try:
        run(['docker', 'network', 'create', '--internal', network])
        run(['docker', 'run', '-d', '--rm', '--pull', 'never', '--name', db, '--network', network,
             '-e', 'POSTGRES_DB=formwork_guard_g6', '-e', 'POSTGRES_USER=postgres',
             '-e', 'POSTGRES_PASSWORD=postgres', images[1]])
        run(['docker', 'run', '-d', '--rm', '--pull', 'never', '--name', redis, '--network', network, images[2]])
        for _ in range(60):
            if subprocess.run(['docker', 'exec', db, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres'],
                              capture_output=True).returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('isolated database did not start')
        time.sleep(3)
        # 既存の既定・短い試験値を取得。値は結果にも標準出力にも残さない。
        config = ast.parse((source / 'src/config.py').read_text())
        defaults = {n.targets[0].id: ast.literal_eval(n.value) for n in config.body
                    if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                    and n.targets[0].id.startswith('DEFAULT_')}
        runner_tree = ast.parse((HERE.parent / 'completion-condition-1/run_ci_backend.py').read_text())
        short = next(n.value.split('=', 1)[1] for n in ast.walk(runner_tree)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str)
                     and n.value.startswith('JWT_SECRET_KEY='))
        cases = [
            ('all_defaults', {'DATABASE_URL': defaults['DEFAULT_DATABASE_URL'],
                              'REDIS_URL': defaults['DEFAULT_REDIS_URL'],
                              'JWT_SECRET_KEY': defaults['DEFAULT_JWT_SECRET_KEY'], 'CORS_ORIGINS': ''}),
            ('database_empty', {'DATABASE_URL': ''}),
            ('database_default', {'DATABASE_URL': defaults['DEFAULT_DATABASE_URL']}),
            ('database_not_postgres', {'DATABASE_URL': 'sqlite:///:memory:'}),
            ('redis_empty', {'REDIS_URL': ''}),
            ('redis_default', {'REDIS_URL': defaults['DEFAULT_REDIS_URL']}),
            ('signing_empty', {'JWT_SECRET_KEY': ''}),
            ('signing_default', {'JWT_SECRET_KEY': defaults['DEFAULT_JWT_SECRET_KEY']}),
            ('signing_short', {'JWT_SECRET_KEY': short}),
            ('cors_empty', {'CORS_ORIGINS': ''}),
        ]
        for label, broken in cases:
            for kind, args in (('api', api_args), ('worker', worker_args)):
                report['stage'] = 'startup:' + label + ':' + kind
                name = prefix + '-' + label.replace('_', '-') + '-' + kind
                temporary_names.append(name)
                cmd, environment = command(name, args, broken)
                result = subprocess.run(cmd, env=environment, capture_output=True, text=True, timeout=25)
                # 生の起動ログは保存・表示しない。名前と件数だけ取り出す。
                names = sorted(set(re.findall(r'^\s+- ([A-Z_]+):', result.stdout + result.stderr, re.M)))
                assert result.returncode != 0 and names == sorted(broken), label + ':' + kind
                report['startup_failures'].append({'case': label, 'process': kind,
                                                   'exit_code': result.returncode, 'settings': names})
        print(json.dumps({'event': 'startup_matrix_complete', 'failures_confirmed': len(report['startup_failures'])}), flush=True)

        report['stage'] = 'api_start'
        start = time.monotonic()
        cmd, environment = command(api, api_args, detached=True)
        run(cmd, env=environment)
        for _ in range(90):
            result = subprocess.run(['docker', 'exec', api, 'curl', '-fsS', 'http://127.0.0.1:8000/api/health'],
                                    capture_output=True, timeout=5)
            if result.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('isolated API did not become healthy')
        report['api_ready_seconds'] = round(time.monotonic() - start, 2)
        report['stage'] = 'seed'
        report['steps'].append(probe('seed'))
        report['stage'] = 'worker_start'
        start = time.monotonic()
        cmd, environment = command(worker, worker_args, detached=True)
        run(cmd, env=environment)
        report['steps'].append(wait_for_worker())
        report['worker_ready_seconds'] = round(time.monotonic() - start, 2)
        report['stage'] = 'http_flow'
        report['steps'].append(probe('http'))
        # 再起動の予行。公開版や別担当の入れ物は対象にしない。
        report['stage'] = 'isolated_restart'
        start = time.monotonic()
        run(['docker', 'restart', api, worker])
        for _ in range(90):
            result = subprocess.run(['docker', 'exec', api, 'curl', '-fsS', 'http://127.0.0.1:8000/api/health'],
                                    capture_output=True, timeout=5)
            if result.returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError('isolated restart did not become healthy')
        report['restart_api_healthy_seconds'] = round(time.monotonic() - start, 2)
        report['stage'] = 'restart_worker_wait'
        report['steps'].append(wait_for_worker())
        report['stage'] = 'restart_http_flow'
        report['steps'].append(probe('http'))
        report['isolated_restart_seconds'] = round(time.monotonic() - start, 2)
        report['source_copy_unchanged'] = helper['tree_hash'](source) == source_hash
        assert report['source_copy_unchanged']
        report['stage'] = 'verified'
        report['exit_code'] = 0
    except Exception as error:
        # CalledProcessErrorも入力値を含み得るため型名だけ保存する。
        report['error_type'] = type(error).__name__
    finally:
        cleanup_errors = []
        for name in (*temporary_names, worker, api, db, redis):
            assert name.startswith(prefix + '-')
            try:
                subprocess.run(['docker', 'rm', '-f', '-v', name], capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                cleanup_errors.append('container_cleanup')
        try:
            subprocess.run(['docker', 'network', 'rm', network], capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            cleanup_errors.append('network_cleanup')
        try:
            shutil.rmtree(workspace)
        except OSError:
            cleanup_errors.append('source_cleanup')
        try:
            names = run(['docker', 'ps', '-a', '--format', '{{.Names}}'], timeout=15).splitlines()
            nets = run(['docker', 'network', 'ls', '--format', '{{.Name}}'], timeout=15).splitlines()
            report['remaining_isolated_resources'] = [name for name in names + nets if name.startswith(prefix)]
            report['cleaned'] = not report['remaining_isolated_resources'] and not workspace.exists()
        except (OSError, subprocess.SubprocessError):
            cleanup_errors.append('cleanup_verification')
            report['cleaned'] = False
        report['cleanup_errors'] = cleanup_errors
        if cleanup_errors or not report['cleaned']:
            report['exit_code'] = 2
        report['finished_at_utc'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        (output / 'G6-runtime.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        print(json.dumps({k: report.get(k) for k in ('exit_code', 'stage', 'error_type', 'api_ready_seconds',
                         'worker_ready_seconds', 'isolated_restart_seconds', 'cleaned')}), flush=True)
    return report['exit_code']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--image', help='起動するローカルの候補イメージ（未指定はCIの固定版）。pullしない。')
    args = parser.parse_args()
    sys.exit(main(args.output.resolve(), args.image))
