"""床板の天端の凡例の見張り（2026-11-13・案 B）。合成の記録（凡例・升目）と部材で確かめる（顧客の図面は使わない）。

守りたいこと（壁打ちの決め 2026-11-13）:
- 質問は「頁（階）× 凡例の値」で 1 つ。はっきりした床板だけを「凡例の値に直す」に入れる
- 推奨は、梁の天端の既定（注記）と凡例の白が同じ基準の時だけ。確かめられない時は推奨なし。違う時は床板だけを
  動かさず（直し方を持たない）聞く
- 凡例どおりの床板は聞かない（確かめた項目に数を出し、「梁と床板の上下」から外す番号に入れる）
- 柄の境目・凡例に値の無い柄（水勾配による など）の床板は、値を入れずに聞く
- 直すとまわりの梁の天端より下になる床板は、同じ質問の内訳に出す（別の質問を重ねない）
- 凡例が読めない・位置合わせの梁が足りない頁は「取れない範囲」として確かめた項目に出す
"""
import copy

from src.services.slab_legend import CELL_PT, CODES
from src.services.watches.floor_coverage import boxes_from
from src.services.watches.slab_legend import slab_legend

FLOORS = [{"id": "f-2", "name": "2F", "elevation": 3.5}]
DRAWINGS = [{"id": "d1", "filename": "構造図.pdf"}]
SIZE = (1191.0, 842.0)


def page_of(x, y):
    """平面（m）→ 頁の割合（合成の図の縮尺: 1m ＝ 頁の幅の 1%）"""
    return 0.1 + x / 100.0, 0.9 - y / 100.0


def grid_with(regions):
    """升目: regions = [(柄の名前, x0, y0, x1, y1)]（平面の m）。ほかは白"""
    cols, rows = int(SIZE[0] // CELL_PT) + 1, int(SIZE[1] // CELL_PT) + 1
    cells = [[0] * cols for _ in range(rows)]
    for name, x0, y0, x1, y1 in regions:
        (px0, py1), (px1, py0) = page_of(x0, y0), page_of(x1, y1)
        for r in range(int(py0 * SIZE[1] // CELL_PT), int(py1 * SIZE[1] // CELL_PT) + 1):
            for c in range(int(px0 * SIZE[0] // CELL_PT), int(px1 * SIZE[0] // CELL_PT) + 1):
                cells[r][c] = CODES[name]
    out = []
    for row in cells:
        runs = []
        for code in row:
            if runs and runs[-1][0] == code:
                runs[-1][1] += 1
            else:
                runs.append([code, 1])
        out.append(",".join(f"{c}x{n}" for c, n in runs))
    return out


LEGEND_ROWS = [{"text": "2FL-10", "datum": "2FL", "offset_m": -0.01, "pattern": "blank"},
               {"text": "2FL-500", "datum": "2FL", "offset_m": -0.5, "pattern": "135-solid"},
               {"text": "水勾配による", "datum": None, "offset_m": None, "pattern": "135-dashed"}]


def record(default_offset=-0.01, error=None, regions=None, default=True):
    legend = {"heading": "6.スラブ天端は、下記による。", "rows": copy.deepcopy(LEGEND_ROWS)}
    if error:
        legend["error"] = error
    else:
        legend.update(cell_pt=CELL_PT, size=list(SIZE),
                      grid=grid_with(regions if regions is not None else
                                     [("135-solid", 6, 0, 18, 12), ("135-dashed", 30, 0, 42, 12)]))
    notes = {"default": [{"subject": "大梁および小梁", "datum": "2FL", "offset_m": default_offset,
                          "text": f"大梁および小梁天端は、2FL{round(default_offset * 1000)}とする。"}]} if default else {}
    return {"d1": {"pages": {"1": {"title": "2階伏図", "slab_legend": legend, "top_notes": notes}}, "unreadable": []}}


def beam(mid, x, y, length=6.0, along="x", top=-0.01):
    width, depth = (length, 0.4) if along == "x" else (0.4, length)
    px, py = page_of(x, y)
    return {"id": mid, "type": "GIR", "name": "G1", "floor_id": "f-2", "source_drawing_id": "d1", "source_page": 1,
            "pos_x": x, "pos_y": y, "width": width, "depth": depth, "height": 0.7, "pos_z": top - 0.35,
            "beam_reading": {"label": {"x": px + 0.003, "y": py - 0.002, "text": "G1"}}}


def slab(mid, x0, y0, x1, y1, top=0.0, name="S15"):
    return {"id": mid, "type": "SLB", "name": name, "floor_id": "f-2", "pos_x": (x0 + x1) / 2, "pos_y": (y0 + y1) / 2,
            "width": x1 - x0, "depth": y1 - y0, "height": 0.15, "pos_z": top - 0.075}


def members(**tops):
    """梁 8 本（位置合わせ用）と床板: 実線の網掛け（2FL-500）の中 2 枚・白の中 2 枚（1 枚は凡例どおり）・
    破線（水勾配による＝値なし）の中 1 枚・実線と白の境目 1 枚"""
    beams = [beam(f"b{i}", x, y) for i, (x, y) in enumerate([(3, 0), (9, 0), (15, 0), (21, 0), (3, 12), (9, 12),
                                                              (15, 12), (21, 12)])]
    beams += [beam("c1", 12, 6, length=12, along="y"), beam("c2", 24, 6, length=12, along="y")]
    slabs = [slab("in-1", 6, 0, 12, 6, tops.get("in-1", 0.0)), slab("in-2", 12, 6, 18, 12, tops.get("in-2", 0.0)),
             slab("white-1", 24, 0, 30, 6, tops.get("white-1", 0.0)), slab("white-ok", 24, 6, 30, 12, -0.01),
             slab("slope", 32, 0, 36, 6, 0.0), slab("edge", 16, 0, 20, 6, 0.0)]
    return beams + slabs


def run(recs, rows):
    return slab_legend(DRAWINGS, recs, rows, FLOORS, boxes_from(rows, FLOORS))


def keyed(found):
    return {row.key: row for row in found}


def test_questions_are_grouped_by_legend_value_and_recommended_when_the_datum_matches():
    found, checks, answered = run(record(), members())
    rows = keyed(found)
    solid = rows["slab_legend:fix:d1:1:2FL-500"]
    assert solid.recommended == "fix" and solid.fix["count"] == 2 and solid.convention == 18
    assert {m["id"] for m in solid.fix["members"]} == {"in-1", "in-2"}
    assert all(m["to_m"] == -0.5 and m["because"] == "凡例「6.スラブ天端は、下記による。」の右上がりの実線の斜線（2FL-500）"
               for m in solid.fix["members"])
    white = rows["slab_legend:fix:d1:1:2FL-10"]
    assert white.recommended == "fix" and [m["id"] for m in white.fix["members"]] == ["white-1"]
    # 凡例どおりの床板は聞かない（確かめた項目に数・「梁と床板の上下」から外す番号に入る）
    assert "white-ok" in answered and not any("white-ok" in str(r.fix) for r in found)
    assert {"in-1", "in-2", "white-1", "white-ok"} <= answered and "edge" not in answered
    # 境目と値の無い柄は、値を入れずに聞く
    edges = [row for key, row in rows.items() if key.startswith("slab_legend:edge:")]
    assert len(edges) == 1 and edges[0].fix is None and edges[0].recommended is None
    assert rows["slab_legend:none:d1:1"].fix is None and rows["slab_legend:none:d1:1"].recommended is None
    (check,) = checks
    assert check["result"] == "suspect" and "凡例どおり 1 枚" in check["detail"] and "同じ基準" in check["detail"]


def test_lowered_slabs_below_all_beams_are_shown_in_the_same_question():
    """2FL-500 に直すと、まわりの梁（2FL-10）よりすべて下になる床板は内訳に出す（別の質問は無い）"""
    found, _checks, _answered = run(record(), members())
    solid = keyed(found)["slab_legend:fix:d1:1:2FL-500"]
    assert any(line.startswith("直すと、まわりの梁の天端より下になる床板") and "490mm" in line for line in solid.details)
    assert sum(1 for row in found if row.key.startswith("slab_legend:fix:")) == 2


def test_datum_mismatch_does_not_move_slabs_alone():
    """梁の天端の既定が 2FL±0 で凡例の白が 2FL-10: 床板だけを凡例の値にしない（直し方なし・推奨なし）"""
    found, checks, _answered = run(record(default_offset=0.0), members())
    rows = keyed(found)
    assert not [k for k in rows if k.startswith("slab_legend:fix:")]
    datum = rows["slab_legend:datum:d1:1"]
    assert datum.fix is None and datum.recommended is None and "違う" in datum.title
    assert "既定と凡例の白が違う" in checks[0]["detail"]


def test_unknown_datum_keeps_the_fix_but_without_recommendation():
    found, _checks, _answered = run(record(default=False), members())
    rows = keyed(found)
    assert rows["slab_legend:fix:d1:1:2FL-500"].recommended is None
    assert rows["slab_legend:fix:d1:1:2FL-500"].fix["count"] == 2


def test_unreadable_legend_and_too_few_beams_are_unreadable_ranges():
    found, checks, answered = run(record(error="凡例の柄を線として見分けられない（同じ柄の行がある）"), members())
    assert found == [] and answered == set()
    assert checks[0]["result"] == "skipped" and checks[0]["detail"].startswith("取れない範囲: 凡例の柄を線として")
    few = [m for m in members() if m["type"] != "GIR" or m["id"] in ("b0", "b1", "b2")]
    found, checks, answered = run(record(), few)
    assert found == [] and "位置合わせの梁が足りない" in checks[0]["detail"]


def test_slabs_already_at_the_legend_value_are_not_asked():
    """全部が凡例どおりなら質問は無い（確かめた項目は「問題なし」）"""
    rows = members(**{"in-1": -0.5, "in-2": -0.5, "white-1": -0.01})
    rows = [m for m in rows if m["id"] not in ("slope", "edge")]
    found, checks, answered = run(record(), rows)
    assert found == [] and checks[0]["result"] == "ok" and "凡例どおり 4 枚" in checks[0]["detail"]
    assert answered == {"in-1", "in-2", "white-1", "white-ok"}
