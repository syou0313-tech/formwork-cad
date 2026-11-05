"""開口見込の面被覆helperを、独立WKTと手計算面積で検証する。

立体Booleanや実開口の期待数量は使わず、射影係数/同平面/内孔の契約を固定する。
"""
from math import sqrt

import pytest
from sqlalchemy import text

from src.db.queries import spatial_queries as sq


CASES = [
    pytest.param(
        "POLYGON Z ((0 0 0,2 0 0,2 2 0,0 2 0,0 0 0))",
        "TRIANGLE Z ((1 0 0,3 0 0,1 2 0,1 0 0))",
        1.5,  # 三角形2㎡からx>2の小三角形0.5㎡を除いた部分。
        id="xy-triangle-partial",
    ),
    pytest.param(
        "POLYGON Z ((5 0 0,5 2 0,5 2 2,5 0 2,5 0 0))",
        "POLYGON Z ((5 1 0,5 3 0,5 3 2,5 1 2,5 1 0))",
        2.0, id="yz-partial",
    ),
    pytest.param(
        "POLYGON Z ((0 7 0,2 7 0,2 7 2,0 7 2,0 7 0))",
        "POLYGON Z ((1 7 0,3 7 0,3 7 2,1 7 2,1 7 0))",
        2.0, id="xz-partial",
    ),
    pytest.param(
        "POLYGON Z ((0 0 0,2 0 2,2 2 2,0 2 0,0 0 0))",
        "POLYGON Z ((1 0 1,3 0 3,3 2 3,1 2 1,1 0 1))",
        2 * sqrt(2),  # x,zが各1m進む斜辺sqrt(2) × y方向2m。
        id="sloping-projection-scale",
    ),
    pytest.param(
        "POLYGON Z ((0 0 0,2 0 0,2 2 0,0 2 0,0 0 0))",
        "POLYGON Z ((0 0 .00001,2 0 .00001,2 2 .00001,0 2 .00001,0 0 .00001))",
        0.0, id="parallel-separated",
    ),
    pytest.param(
        "POLYGON Z ((0 0 0,2 0 0,2 2 0,0 2 0,0 0 0))",
        "POLYGON Z ((0 0 0,2 0 2,2 2 2,0 2 0,0 0 0))",
        0.0, id="projected-overlap-on-different-planes",
    ),
    pytest.param(
        "POLYGON Z ((0 0 0,2 0 0,2 2 0,0 2 0,0 0 0))",
        "POLYGON Z ((2 0 0,3 0 0,3 2 0,2 2 0,2 0 0))",
        0.0, id="edge-touch-only",
    ),
    pytest.param(
        "POLYGON Z ((0 0 0,4 0 0,4 4 0,0 4 0,0 0 0),"
        "(1 1 0,1 3 0,3 3 0,3 1 0,1 1 0))",
        "POLYGON Z ((0 0 0,4 0 0,4 4 0,0 4 0,0 0 0))",
        12.0,  # 外周16㎡ - 内孔4㎡。
        id="polygon-interior-hole",
    ),
]


async def _area(db, face, surface):
    return (await db.execute(text("""
        SELECT pg_temp.coplanar_overlap_area(
            ST_GeomFromText(:face, 0), ST_GeomFromText(:surface, 0))
    """), {"face": face, "surface": surface})).scalar_one()


@pytest.mark.parametrize("face,surface,expected", CASES)
async def test_coplanar_overlap_matches_independent_area(
    async_db_session, face, surface, expected,
):
    await async_db_session.execute(sq.CREATE_COPLANAR_OVERLAP_FUNC)
    assert await _area(async_db_session, face, surface) == pytest.approx(expected, abs=1e-10)
    # Triangle/穴がどちら側に来ても同じ幾何の交差であり、面積は対称である。
    assert await _area(async_db_session, surface, face) == pytest.approx(expected, abs=1e-10)


async def test_nonplanar_surface_is_not_projected_as_full_coverage(async_db_session):
    """最初の3点だけでは平面性の根拠にならず、浮いた4点目も検査する。"""
    await async_db_session.execute(sq.CREATE_COPLANAR_OVERLAP_FUNC)
    face = "POLYGON Z ((0 0 0,2 0 0,2 2 0,0 2 0,0 0 0))"
    warped = "POLYGON Z ((0 0 0,2 0 0,2 2 0,0 2 1,0 0 0))"
    assert await _area(async_db_session, face, warped) == 0
    assert await _area(async_db_session, warped, face) == 0
