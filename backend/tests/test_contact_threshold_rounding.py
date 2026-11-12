"""一般接触の表示・判定境界を、独立の面積列で固定する。"""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from src.db.queries import spatial_queries as sq
from src.services.calculation_constants import CalculationMode
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial


@pytest.mark.parametrize("area,deducted", [(.99, False), (1.0, False), (1.001, False),
                                           (1.004, False), (1.005, True), (1.01, True)])
@pytest.mark.parametrize("mode", [CalculationMode.STANDARD, CalculationMode.NET])
async def test_general_contact_display_boundary(area, deducted, mode):
    mid = uuid4()
    face = SimpleNamespace(member_id=mid, member_type="WAL", face_idx=1, face_kind="side",
                           face_area=5, other_id=uuid4(), other_type="COL", other_order_kind="COL",
                           contact_area=area)
    db = MagicMock()
    db.commit = AsyncMock()

    async def execute(query, params=None):
        result = MagicMock()
        result.all.return_value = []
        result.fetchall.return_value = []
        result.fetchone.return_value = SimpleNamespace(settings={})
        if query is sq.LIST_FLOORS_ORDERED:
            result.all.return_value = [(uuid4(), "1F")]
        if query is sq.CALC_FACE_CONTACTS_ONE_FLOOR:
            result.all.return_value = [face]
        return result

    db.execute = AsyncMock(side_effect=execute)
    areas, breakdown = await Spatial.compute_formwork_breakdown(db, uuid4(), mode)
    expected = deducted if mode == CalculationMode.STANDARD else True
    assert breakdown[str(mid)]["contacts"][0]["deducted"] is expected
    assert areas[mid] == pytest.approx(5 if not expected else round(5-area, 2), abs=.01)
