"""既存の隔離試験を使い、この段の証拠を同じ test-runs に残す。

python3 run_checks.py backend <label> [tests/test_...]
python3 run_checks.py ci <label>
公開環境には触れない。試験処理は completion-condition-1 の既存道具をそのまま使う。
"""
import importlib.util
import json
from pathlib import Path
import sys


def main():
    mode, *arguments = sys.argv[1:]
    runners = {"backend": "run_backend_tests.py", "ci": "run_ci_backend.py"}
    here = Path(__file__).resolve().parent
    source = here.parent / "completion-condition-1" / runners[mode]
    sys.argv = [str(source), *arguments]
    spec = importlib.util.spec_from_file_location("cad_isolated_checks", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.OUT = here / "test-runs"
    result = module.main()
    if mode == "ci":
        report = json.loads((module.OUT / f"ci-{module.LABEL}-result.json").read_text())
        return report.get("exit_code", 1) or int(bool(report.get("error")) or not report.get("cleaned"))
    return result


if __name__ == "__main__":
    raise SystemExit(main())
