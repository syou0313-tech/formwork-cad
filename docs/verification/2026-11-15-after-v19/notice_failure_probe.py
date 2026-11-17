"""隔離された処理担当だけに明示的に読み込む失敗注入。製品からは参照しない。"""
import json
from pathlib import Path

from src.services.estimation_service import EstimationService

original = EstimationService.calculate_project


async def calculate(db, project_id):
    control = Path("/probe-state/failure.json")
    setting = json.loads(control.read_text()) if control.exists() else {}
    if setting.get("fail") and setting.get("project") == str(project_id):
        raise RuntimeError("隔離試験: 形の計算後、積算式の保存前に失敗")
    return await original(db, project_id)


EstimationService.calculate_project = staticmethod(calculate)
