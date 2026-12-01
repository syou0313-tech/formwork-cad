from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s1_page_roles as s1
from src.services.harness_v2 import s2_grid as grid


def test_stroke_pattern_and_round_mark_reach_grid_reader(tmp_path):
    svg = tmp_path / "plan.svg"
    svg.write_text(
        '<svg viewBox="0 0 120 100">'
        '<g stroke-dasharray="12,2,1,2">'
        '<path stroke="black" d="M 10 50 L 100 50"/>'
        '</g>'
        '<path stroke="black" fill="none" '
        'd="M 105 50 C 105 57 116 57 116 50 C 116 43 105 43 105 50"/>'
        '</svg>'
    )
    raw = s0.scan_page_svg(svg, 1)
    data = s0.to_actual(raw, None, s0.PT_MM)
    assert data["line_styles"] == [{"線の番号": 0, "種類": "一点鎖線", "模様_紙pt": [12, 2, 1, 2]}]
    evidence = grid.grid_evidence({"data": data})
    assert evidence["丸の候補"][0]["範囲_紙pt"][0] > 100
    assert evidence["線種"][0]["種類"] == "一点鎖線"


def test_s1_handoff_does_not_adopt_unknown_role_or_guess_supporting_floor():
    unknown = {"number": "a", "s0": "drawing-a", "読む": True, "役目": None}
    plan = {"number": "b", "s0": "drawing-b", "読む": True, "役目": "床伏図・梁伏図",
            "役目の状態": "確定", "階": ["2階"], "階の状態": "確定", "支える柱": ["1階"]}
    row = {"page": 1, "使う": True, "図": [unknown, plan]}
    handoff = s1.foundation_inputs([row])
    assert not handoff["figures"]["drawing-a"]["読む"]
    assert handoff["questions"][0]["入力の型"] == "I3"
    assert handoff["figures"]["drawing-b"]["階の対応"] == [
        {"床の階": "2階", "支える柱": "1階"}
    ]


def test_s1_can_hand_a_restored_quantity_figure_back_to_scale_stage():
    item = {"number": "s1-f", "s0": "f", "読む": True, "役目": "床伏図・梁伏図", "役目の状態": "確定",
            "縮尺不要": {"判定": "外した", "状態": "確定", "後回し": {"組": "Q-scale"}}}
    figure = {"number": "f", "数量に使う": False, "no_scale": {"縮尺不要": True}}
    roles = s1.foundation_inputs([{"page": 1, "図": [item]}])["figures"]
    restored = s1.foundation_scale_input(figure, roles["f"])
    assert restored["数量に使う"] is True
    assert restored["deferred"] == {"組": "Q-scale"}
    assert figure["no_scale"]["縮尺不要"] is True
