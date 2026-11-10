"""独立期待値を製品の関数で直接照合する手順（2026-11-11 選択肢の段・隔離・公開の口なし）。

使い方: python3 run_oracle_inprocess.py <label>
  1. この worktree の backend を一時フォルダへ写す（__pycache__ を除く）
  2. oracle_inprocess_all_test.py を tests/test_zz_oracle_inprocess_all.py として、
     oracle_options.py と ../2026-11-06-standard-quantities/oracle.py を tests/qo/<フォルダ名>/ に置く（変更しない）
  3. ../engine-evidence/run_source.py で隔離の DB（postgis/postgis:17-3.5・--internal の網）と
     イメージ formwork-cad-backend:constraints-check-20261110 の pytest を動かす（コンテナ名 fwqo-engine-ba-*）
  4. 結果 oracle-inprocess-options.json と記録をこのフォルダの runs/<label>/ に置き、一時フォルダを消す
公開中の formwork-*-dev・その DB・:latest には触れない。AI の提供元へは送らない（網は --internal）。
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FOLDER = HERE.parent                       # docs/verification/2026-11-11-quantity-options
ROOT = HERE.parents[3]                     # worktree
LABEL = sys.argv[1] if len(sys.argv) > 1 else 'oracle'
assert LABEL.replace('-', '').isalnum()


def main():
    out = HERE / 'runs' / LABEL
    out.mkdir(parents=True, exist_ok=True)
    workspace = Path(tempfile.mkdtemp(prefix='fwqo-oracle-src-'))
    try:
        backend = workspace / 'backend'
        shutil.copytree(ROOT / 'backend', backend, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', 'uploads'))
        (backend / 'uploads').mkdir(exist_ok=True)
        shutil.copy2(HERE / 'oracle_inprocess_all_test.py', backend / 'tests' / 'test_zz_oracle_inprocess_all.py')
        for source in (FOLDER / 'oracle_options.py',
                       FOLDER.parent / '2026-11-06-standard-quantities' / 'oracle.py'):
            target = backend / 'tests' / 'qo' / source.parent.name / source.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        result = subprocess.run([sys.executable, str(FOLDER / 'engine-evidence' / 'run_source.py'),
                                 str(backend), str(out), LABEL, 'tests/test_zz_oracle_inprocess_all.py'])
        return result.returncode
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


if __name__ == '__main__':
    raise SystemExit(main())
