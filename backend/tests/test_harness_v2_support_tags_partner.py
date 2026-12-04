"""同じ交点に確定した相手（台と独立基礎）の外周で、複数の四角を絞る。"""

from src.services.harness_v2.support_tags import _narrow_by_partner


def _box(x1, y1, x2, y2):
    return {"外周_mm": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]], "芯_mm": [(x1 + x2) / 2, (y1 + y2) / 2]}


def _row(kind, at, shapes=None, ring=None):
    value = {"種類": kind, "符号": "T", "交点": {"位置_mm": list(at)}, "外周_mm": ring, "探索の内訳": {}}
    if shapes:
        value.update(探索結果="複数", 位置の選択肢=shapes)
    return {"値": value, "状態": "不明" if shapes else "確定", "理由": "複数", "確かめ": "未"}


def test_pedestal_inside_the_confirmed_footing_outline_is_chosen():
    footing = _row("独立基礎", (0, 0), ring=_box(-200, -200, 600, 600)["外周_mm"])
    pedestal = _row("基礎の上の台", (0, 0), [_box(-70, -100, 440, 480), _box(-70, 480, 440, 1080)])
    _narrow_by_partner([footing, pedestal], 20)
    assert pedestal["状態"] == "確定" and pedestal["値"]["探索結果"] == "一つ"
    assert pedestal["値"]["位置_mm"] == [185.0, 190.0]
    assert pedestal["値"]["探索の内訳"]["相手との関係で絞る"]["絞った後の四角の数"] == 1


def test_footing_containing_the_confirmed_pedestal_is_chosen():
    pedestal = _row("基礎の上の台", (0, 0), ring=_box(0, 0, 500, 500)["外周_mm"])
    footing = _row("独立基礎", (0, 0), [_box(-300, -300, 800, 800), _box(300, 300, 1400, 1400)])
    _narrow_by_partner([pedestal, footing], 20)
    assert footing["状態"] == "確定" and footing["値"]["位置_mm"] == [250.0, 250.0]


def test_two_that_both_fit_stay_unknown_but_the_choices_are_kept():
    footing = _row("独立基礎", (0, 0), ring=_box(-500, -500, 2000, 2000)["外周_mm"])
    pedestal = _row("基礎の上の台", (0, 0), [_box(0, 0, 500, 500), _box(600, 600, 1100, 1100)])
    _narrow_by_partner([footing, pedestal], 20)
    assert pedestal["状態"] == "不明" and pedestal["値"]["探索結果"] == "複数"
    assert len(pedestal["値"]["位置の選択肢"]) == 2


def test_partner_at_another_crossing_does_not_decide():
    footing = _row("独立基礎", (9000, 0), ring=_box(8700, -300, 9300, 300)["外周_mm"])
    pedestal = _row("基礎の上の台", (0, 0), [_box(0, 0, 500, 500), _box(600, 600, 1100, 1100)])
    _narrow_by_partner([footing, pedestal], 20)
    assert pedestal["状態"] == "不明" and len(pedestal["値"]["位置の選択肢"]) == 2


def test_one_that_fits_among_three_narrows_to_two_and_stays_unknown():
    footing = _row("独立基礎", (0, 0), ring=_box(-100, -100, 1200, 700)["外周_mm"])
    pedestal = _row("基礎の上の台", (0, 0), [_box(0, 0, 500, 500), _box(600, 0, 1100, 500), _box(0, 600, 500, 1100)])
    _narrow_by_partner([footing, pedestal], 20)
    assert pedestal["状態"] == "不明" and len(pedestal["値"]["位置の選択肢"]) == 2
