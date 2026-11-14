"""v19の後の処理修正と説明文を、既存の事前・事後確認を保って反映する。

既存の見張り確認付きの道具を再利用する。変更は証拠と比較詳細の置き場だけ。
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


if __name__ == "__main__":
    base.D.main()
