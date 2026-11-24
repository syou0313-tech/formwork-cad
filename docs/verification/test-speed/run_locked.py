"""実行1回ごとに共通の鍵を取り、待ち時間を試験時間から分けて記録する。

python3 run_locked.py <run_ci_backend.py に渡す引数...>
幹に譲れるよう、複数回の実行を同じ鍵で包まない。
"""
import importlib.util
from pathlib import Path
import os
import subprocess
import sys
import time


LOCK = Path('/home/syou/.claude/autorun/heavy.lock')
RUNNER = Path(__file__).resolve().parent.parent / 'completion-condition-1/run_ci_backend.py'


def main(arguments):
    if arguments and arguments[0] == '--locked':
        wait = time.monotonic() - float(arguments[1])
        os.environ['FW_TEST_HEAVY_WAIT_SECONDS'] = str(wait)
        print(f'heavy.lock acquired after {wait:.3f}s', flush=True)
        spec = importlib.util.spec_from_file_location('ci_backend_runner', RUNNER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.main(arguments[2:])
    print('waiting for heavy.lock', flush=True)
    return subprocess.run(['flock', '-w', '14400', '-E', '75', str(LOCK), sys.executable,
                           str(Path(__file__).resolve()), '--locked', str(time.monotonic()),
                           *arguments]).returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
