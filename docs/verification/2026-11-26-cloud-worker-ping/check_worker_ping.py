"""Synthetic regression for the worker-ping decision; no Docker or network."""
import os
from pathlib import Path
import subprocess
import sys


def check(source):
    # Execute only the actual decision prefix, never the monitor or its side effects.
    lines = source.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip().startswith(('ping=$(timeout 45 docker exec', 'if ping=$(timeout 45 docker exec')))
    end = next(i for i in range(start, start + 8) if lines[i].rstrip().endswith('; then'))
    decision = '\n'.join(lines[start:end + 1])
    prefix = '''set -uo pipefail
BACKEND_CONTAINER=synthetic
timeout() { printf '%s\\n' "$MOCK_OUTPUT"; return "$MOCK_STATUS"; }
'''
    program = prefix + decision + "\n printf 'healthy\\n'\nelse\n printf 'failure\\n'\nfi\n"
    cases = [
        ('normal', 0, '-> celery@synthetic: OK\n    pong\n1 node online.', 'healthy'),
        ('normal_space', 0, '  pong  ', 'healthy'),
        ('nonzero_after_pong', 1, '    pong', 'failure'),
        ('timeout_after_pong', 124, '    pong', 'failure'),
        ('error_mentions_pong', 1, 'Error: no pong received', 'failure'),
        ('success_mentions_pong', 0, 'Warning: missing pong reply', 'failure'),
        ('empty', 0, '', 'failure'),
        ('no_response', 1, 'Error: No nodes replied within time constraint', 'failure'),
    ]
    failures = 0
    for name, status, output, want in cases:
        env = dict(os.environ, MOCK_STATUS=str(status), MOCK_OUTPUT=output)
        result = subprocess.run(['bash', '-c', program], env=env, capture_output=True, text=True, timeout=2, check=True)
        actual = result.stdout.strip()
        failures += actual != want
        print(f'{name}: actual={actual}, expected={want}')
    print(f'{len(cases)-failures}/{len(cases)} passed; {failures} failed')
    return int(failures != 0)


if __name__ == '__main__':
    sys.exit(check(Path(sys.argv[1]).read_text(encoding='utf-8')))
