"""v19の後の処理修正と説明文を、既存の事前・事後確認を保って反映する。

既存の見張り確認付きの道具を再利用し、証拠と比較詳細の置き場を指定する。
既存の計算見送りを明記した追加測定と原証拠の一致を公開前の必須条件にする。
全体試験の未保存差分、移行・依存の変更、比較版・退避の不一致を拒否する
条件はそのまま。具体的な引数と退避・戻し方は deploy-plan.md を参照。
"""
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "2026-11-13-slab-legend/deploy_slab_legend.py"
spec = importlib.util.spec_from_file_location("after_v19_deploy_base", SOURCE)
assert spec and spec.loader
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
base.D.HERE = HERE
base.D.REGRESSION_DETAIL = Path.home() / "backups/formwork-cad/after-v19-deploy/regression/regression-detail.json"

gate_spec = importlib.util.spec_from_file_location("after_v19_measurement_gate", HERE / "measurement_gate.py")
assert gate_spec and gate_spec.loader
gate = importlib.util.module_from_spec(gate_spec)
gate_spec.loader.exec_module(gate)
original_preflight = base.D.preflight


def preflight(arguments):
    """既存の事前確認を保ち、既存警告の分類と原証拠の固定を追加必須条件にする。"""
    problem, evidence = None, None
    try:
        assert arguments.regression == gate.RESULT_NAME, "指定された比較記録が候補測定ではない"
        assert Path(arguments.private).resolve() == Path.home() / "backups/formwork-cad/after-v19-deploy", "非公開証拠の保存先が違う"
        evidence = gate.verify_measurement(HERE, arguments.private)
        base.D.REGRESSION_DETAIL = Path(evidence["detail"])
    except (AssertionError, OSError, ValueError, KeyError, TypeError) as error:
        problem = "候補測定の分類証拠を確認できない: " + type(error).__name__ + ": " + str(error)
    facts = original_preflight(arguments)
    facts["measurement_quality"] = evidence
    if problem:
        facts["problems"].append(problem)
    return facts


base.D.preflight = preflight


if __name__ == "__main__":
    base.D.main()
