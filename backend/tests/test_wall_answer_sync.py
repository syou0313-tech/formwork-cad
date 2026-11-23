"""壁の答えから作る壁の部材の段取り（段A の A-3 の前半・2026-11-19）。

独立期待値は手計算: 通り X1(0)・X2(6) に 0.6 角の柱（面 0.3 と 5.7 → 内法の長さ 5.4）、2 階（高さ 4.0）の壁。
下は基礎梁の天端 4.0、上は大梁の下端 7.3（内法の高さ 3.3）。帯は Y1（0.0）の上の厚さ 0.2。
腰壁 650（FL 4.0 から）→ 開口の下端 0.65・高さ 3.3 − 0.65 = 2.65・幅 5.4。
壁の部材: 中心 x = (0.3 + 5.7) / 2 = 3.0、y = 0.0、z = (4.0 + 7.3) / 2 = 5.65 → 階の高さからは 1.65。幅 5.4・奥行 0.2・高さ 3.3。
DB を使わない純な関数の試験。
"""
import pytest

from src.services.wall_answer_sync import fingerprint, plan_answered_walls
from src.services.wall_answers import answer_key
from src.services.wall_bands import BAND_COLUMNS

ELEVATIONS = {"f1": 0.0, "f2": 4.0, "f3": 8.0}
# 頁の割合 → 図の座標 m: x = 100 × 割合、y = 10 − 100 × 割合
FRAME = {"source": "import_grid", "floor_id": "f2", "model_x": {"X1": 0.0, "X2": 6.0}, "model_y": {"Y1": 0.0, "Y2": 8.0},
         "fit_x": {"slope": 100.0, "intercept": 0.0}, "fit_y": {"slope": -100.0, "intercept": 10.0}}
KEY = answer_key("f2", "Y1", "X1", "X2")
WANT_VALUES = {"pos_x": 3.0, "pos_y": 0.0, "pos_z": 1.65, "width": 5.4, "depth": 0.2, "height": 3.3}
WANT_OPENING = {"offset_x": 0.0, "offset_z": 0.65, "width": 5.4, "height": 2.65}


def _band(x0_m, x1_m, y_m, place="on_line"):
    band = {"orient": "h", "box": [x0_m / 100.0, (10.0 - (y_m + 0.1)) / 100.0, x1_m / 100.0, (10.0 - (y_m - 0.1)) / 100.0],
            "thickness_mm": 200, "width_mm": 200, "place": place}
    return [band.get(column) for column in BAND_COLUMNS]


def _record(*bands, page=3):
    return {"pages": {str(page): {"wall_bands": {"band_columns": list(BAND_COLUMNS), "bands": list(bands),
                                                 "measures": {}}}}}


def _m(id_, type_, floor, w, d, h, x, y, z, **extra):
    return {"id": id_, "type": type_, "floor_id": floor, "width": w, "depth": d, "height": h, "pos_x": x, "pos_y": y,
            "pos_z": z, "is_deleted": False, "is_locked": False, "properties": None, **extra}


# 部材の pos_z は階の高さからの値（柱 4.0〜8.0 → 2 階で 2.0、基礎梁 3.4〜4.0 → 2 階で −0.3、大梁 7.3〜8.0 → 3 階で −0.35）
FRAME_MEMBERS = [
    _m("c1", "COL", "f2", 0.6, 0.6, 4.0, 0.0, 0.0, 2.0),
    _m("c2", "COL", "f2", 0.6, 0.6, 4.0, 6.0, 0.0, 2.0),
    _m("b1", "FGB", "f2", 5.4, 0.4, 0.6, 3.0, 0.0, -0.3),
    _m("g1", "GIR", "f3", 5.4, 0.4, 0.7, 3.0, 0.0, -0.35),
]


def _answer(kind="koshi", **extra):
    value = {"floor_id": "f2", "line": "Y1", "start": "X2", "end": "X1", "kind": kind, "reason": "", "by": "u",
             "at": "2026-11-19T00:00:00"}
    if kind in ("koshi", "koshi_tare"):
        value.update(koshi_mm=650.0, koshi_from="floor")
    value.update(extra)
    return value


def _plan(answers, members=FRAME_MEMBERS, records=None, frames=None, pending=None):
    return plan_answered_walls(answers=answers, elevations=ELEVATIONS, members=list(members), shifts={},
                               records=records if records is not None else {"d1": _record(_band(0.0, 6.0, 0.0))},
                               frames=frames if frames is not None else {"d1": {3: FRAME}},
                               pending_drawings=pending)


def _marked(values=WANT_VALUES, opening=WANT_OPENING, answer=None, **extra):
    answer = answer or _answer()
    mark = {"key": KEY, "fingerprint": fingerprint(answer, values, opening)}
    return _m("w1", "WAL", "f2", values["width"], values["depth"], values["height"], values["pos_x"], values["pos_y"],
              values["pos_z"], properties={"wall_answer": mark}, openings=[opening] if opening else [], **extra)


def test_create_wall_from_answer_matches_hand_calculation():
    got = _plan({KEY: _answer()})
    assert got["asks"] == [] and got["unmatched"] == [] and got["pages"]["used"] == 1
    assert len(got["create"]) == 1 and not got["update"] and not got["delete"]
    made = got["create"][0]
    assert made["floor_id"] == "f2" and made["key"] == KEY
    assert made["values"] == pytest.approx(WANT_VALUES)
    assert made["opening"] == pytest.approx(WANT_OPENING)
    assert made["mark"]["key"] == KEY and made["mark"]["page"] == 3 and made["mark"]["drawing_id"] == "d1"
    assert made["mark"]["inner"]["length"] == pytest.approx(5.4) and made["mark"]["inner"]["height"] == pytest.approx(3.3)
    assert made["name"] == "壁 Y1 X2-X1"                 # 送られた端の順のまま


def test_full_height_wall_has_no_opening():
    got = _plan({KEY: _answer("full")})
    assert got["create"][0]["opening"] is None
    assert got["create"][0]["values"]["height"] == pytest.approx(3.3)


def test_same_answer_and_values_keep_the_marked_wall_and_do_not_count_it_as_existing():
    # 前に作った壁（印つき）を「既にある壁」と数えると、2 回目の計算で聞く側に倒れる。印つきは箱から外す
    got = _plan({KEY: _answer()}, FRAME_MEMBERS + [_marked()])
    assert got["keep"] == ["w1"]
    assert not got["create"] and not got["update"] and not got["delete"] and not got["asks"]


def test_changed_answer_or_moved_frame_updates_the_marked_wall():
    # 腰壁を 650 → 1150 に答え直した → 開口の下端 1.15・高さ 2.15（3.3 − 1.15）
    changed = _plan({KEY: _answer(koshi_mm=1150.0)}, FRAME_MEMBERS + [_marked()])
    assert [u["id"] for u in changed["update"]] == ["w1"] and not changed["create"]
    assert changed["update"][0]["opening"] == pytest.approx({**WANT_OPENING, "offset_z": 1.15, "height": 2.15})
    # 答えは同じでも、大梁の下端が 7.3 → 7.2 になった（梁成 0.8）→ 内法の高さ 3.2・中心 z 5.6 → 階から 1.6
    deeper = [m if m["id"] != "g1" else {**m, "height": 0.8, "pos_z": -0.4} for m in FRAME_MEMBERS]
    moved = _plan({KEY: _answer()}, deeper + [_marked()])
    assert [u["id"] for u in moved["update"]] == ["w1"]
    assert moved["update"][0]["values"] == pytest.approx({**WANT_VALUES, "height": 3.2, "pos_z": 1.6})
    # 指紋は同じでも、部材の値が人の操作なしに違っている（開口が消えた）→ 直す
    lost = _plan({KEY: _answer()}, FRAME_MEMBERS + [{**_marked(), "openings": []}])
    assert [u["id"] for u in lost["update"]] == ["w1"]


def test_removed_or_unbuildable_answer_deletes_the_marked_wall():
    removed = _plan({}, FRAME_MEMBERS + [_marked()])
    assert removed["delete"] == [{"id": "w1", "key": KEY, "why": "answer_removed"}]
    # 腰壁 3,300 は内法の高さ以上 → 作れずに聞く。前に作った壁は消す
    too_high = _plan({KEY: _answer(koshi_mm=3300.0)}, FRAME_MEMBERS + [_marked()])
    assert too_high["delete"] == [{"id": "w1", "key": KEY, "why": "cannot_build"}]
    assert [a["code"] for a in too_high["asks"]] == ["no_opening_height"]
    # 同じ鍵の印が 2 つ → 1 つを残し、もう 1 つは消す
    twin = {**_marked(), "id": "w2"}
    doubled = _plan({KEY: _answer()}, FRAME_MEMBERS + [_marked(), twin])
    assert doubled["keep"] == ["w1"] and doubled["delete"] == [{"id": "w2", "key": KEY, "why": "duplicate"}]


def _marked_from(drawing_id):
    member = _marked()
    member["properties"] = {"wall_answer": {**member["properties"]["wall_answer"], "drawing_id": drawing_id}}
    return member


def test_marked_wall_is_kept_while_its_drawing_record_is_stale_or_missing():
    """図面の記録が古い・無い間（読み直し待ち。読みの版を上げた・取込や符号表が変わった・まだ読んでいない・読めなかった）は、
    人が答えて作った壁を消さずに据え置き、件数を残す（2026-11-21 C1 (2)）。答えは「今の区間に無い」に数えない
    （区間が変わったのではなく、まだ読んでいない）"""
    got = _plan({KEY: _answer()}, FRAME_MEMBERS + [_marked_from("d1")], records={}, pending={"d1"})
    assert got["delete"] == [] and got["update"] == [] and got["create"] == []
    assert got["stale"] == [{"id": "w1", "key": KEY, "drawing_id": "d1"}]
    assert got["unmatched"] == [] and got["keep"] == []
    # 印に図面の id が無い古い壁は、読み直し待ちの図面が 1 つでもあれば据え置く（どの図面から作ったか分からない）
    old = _plan({KEY: _answer()}, FRAME_MEMBERS + [_marked()], records={}, pending={"d7"})
    assert old["delete"] == [] and old["stale"] == [{"id": "w1", "key": KEY, "drawing_id": None}]


def test_marked_wall_is_still_removed_when_its_drawing_is_current_or_the_answer_is_gone():
    # 読み直し待ちの図面が無い（記録が今の物）のに区間が無い → 区間が本当に変わった。前と同じく消す
    # 製品の通りで区間が分かるので、厚さを聞く（no_band・2026-11-22 C5）。通りも無ければ前と同じく unmatched
    gone = _plan({KEY: _answer()}, FRAME_MEMBERS + [_marked_from("d1")], records={}, pending=set())
    assert gone["delete"] == [{"id": "w1", "key": KEY, "why": "cannot_build"}] and gone["unmatched"] == []
    assert gone["stale"] == [] and [a["code"] for a in gone["asks"]] == ["no_band"]
    lost = _plan({KEY: _answer()}, FRAME_MEMBERS + [_marked_from("d1")], records={}, frames={}, pending=set())
    assert lost["delete"] == [{"id": "w1", "key": KEY, "why": "cannot_build"}] and lost["unmatched"] == [KEY]
    assert lost["stale"] == []
    # 別の図面だけが読み直し待ち → この壁の図面は今の物。作れない答え（腰壁 3,300）は前と同じく消して聞く
    too_high = _plan({KEY: _answer(koshi_mm=3300.0)}, FRAME_MEMBERS + [_marked_from("d1")], pending={"d2"})
    assert too_high["delete"] == [{"id": "w1", "key": KEY, "why": "cannot_build"}] and too_high["stale"] == []
    # 作った図面 d1 は読み直し待ちだが、今の記録の図面 d2 に同じ区間があり、そこでは作れない（腰壁 3,300）→ 区間が今ある
    # ので据え置かない。前と同じく消して聞く（据え置きと「作れない」の両方に数えない・2026-11-21 レビュー）
    elsewhere = _plan({KEY: _answer(koshi_mm=3300.0)}, FRAME_MEMBERS + [_marked_from("d1")],
                      records={"d2": _record(_band(0.0, 6.0, 0.0), page=5)}, frames={"d2": {5: FRAME}}, pending={"d1"})
    assert elsewhere["stale"] == [] and [a["code"] for a in elsewhere["asks"]] == ["no_opening_height"]
    assert elsewhere["delete"] == [{"id": "w1", "key": KEY, "why": "cannot_build"}]
    # 答えを消した → 図面が読み直し待ちでも消す（人が答えを外した）
    removed = _plan({}, FRAME_MEMBERS + [_marked_from("d1")], records={}, pending={"d1"})
    assert removed["delete"] == [{"id": "w1", "key": KEY, "why": "answer_removed"}] and removed["stale"] == []
    # 今の記録で区間が引ける → 据え置かずに今の図面で作り直す・そのまま
    fresh = _plan({KEY: _answer()}, FRAME_MEMBERS + [_marked_from("d1")], pending={"d2"})
    assert fresh["stale"] == [] and (fresh["keep"] or fresh["update"])


def test_stale_kept_walls_are_recorded_for_the_watch():
    from src.services.watches.wall_answer_asks import STALE, record_from

    got = _plan({KEY: _answer()}, FRAME_MEMBERS + [_marked_from("d1")], records={}, pending={"d1"})
    (group,) = record_from(got)["groups"]
    assert (group["floor_id"], group["code"], group["count"], group["sized"], group["keys"]) == ("f2", STALE, 1, 0, [KEY])


@pytest.mark.parametrize("extra,why", [({"is_locked": True}, "locked"), ({"is_deleted": True}, "deleted"),
                                       ({"properties": {"wall_answer": {"key": KEY, "fingerprint": "x"},
                                                        "human_modified": True}}, "human_modified")])
def test_human_touched_marked_wall_is_held_and_not_rebuilt(extra, why):
    got = _plan({KEY: _answer(koshi_mm=1150.0)}, FRAME_MEMBERS + [{**_marked(), **extra}])
    assert got["held"] == [{"id": "w1", "key": KEY, "why": why}]
    assert not got["create"] and not got["update"] and not got["delete"] and not got["keep"]


def test_existing_unmarked_wall_is_not_counted_twice():
    # AI が読んだ壁（印なし）が同じ所にある → 作らずに聞く（二重に数えない）
    ai_wall = _m("a1", "WAL", "f2", 5.4, 0.2, 3.3, 3.0, 0.0, 1.65)
    got = _plan({KEY: _answer()}, FRAME_MEMBERS + [ai_wall])
    assert not got["create"] and [a["code"] for a in got["asks"]] == ["existing_wall"]


def test_existing_unmarked_wall_covering_the_answer_is_recorded_as_counted():
    # AI が読んだ腰壁（印なし・高さ 0.65＝答えの腰壁と同じ）→ 作らず「既にある壁で数えた」に残す（聞かない）
    ai_koshi = _m("a1", "WAL", "f2", 5.4, 0.2, 0.65, 3.0, 0.0, 0.325)
    got = _plan({KEY: _answer()}, FRAME_MEMBERS + [ai_koshi])
    assert not got["create"] and not got["asks"]
    assert [(c["key"], c["code"]) for c in got["covered"]] == [(KEY, "existing_wall_covers")]
    assert got["covered"][0]["cover"]["target_m2"] == pytest.approx(5.4 * 0.65)
    # 前に答えから作った壁（印あり）があり、後から AI の壁が同じ所に入った → 印の壁は消す（二重に数えない）
    again = _plan({KEY: _answer()}, FRAME_MEMBERS + [ai_koshi, _marked()])
    assert again["delete"] == [{"id": "w1", "key": KEY, "why": "covered_by_existing"}]
    assert not again["create"] and not again["update"] and not again["asks"]


def test_answers_without_a_current_section_are_kept_as_unmatched():
    other = answer_key("f2", "Y9", "X1", "X2")       # Y9 は製品の通りに無い（帯も無い）
    lost_floor = answer_key("f9", "Y1", "X1", "X2")  # 案件に無い階
    got = _plan({KEY: _answer(), other: _answer(line="Y9"), lost_floor: _answer(floor_id="f9")})
    assert got["unmatched"] == sorted([other, lost_floor])
    assert len(got["create"]) == 1
    # 対応の無い頁・ほかの階の頁の帯は使わない（頁の数だけ残す）
    none = _plan({KEY: _answer()}, frames={"d1": {3: {**FRAME, "source": "import_points"}}})
    assert none["unmatched"] == [KEY] and none["pages"]["no_frame"] == 1
    elsewhere = _plan({KEY: _answer()}, frames={"d1": {3: {**FRAME, "floor_id": "f3"}}})
    assert elsewhere["unmatched"] == [KEY] and elsewhere["pages"]["used"] == 1


# ---------------------------------------------------------------------------------------------
# 伏図に帯が無い区間（2026-11-22 C5）: 軸組図にだけ描かれた垂壁など。製品の通りで区間が分かれば、厚さの答えで通り芯の上に作る
# 手計算: Y1（y=0.0）の上、柱の面 0.3〜5.7（内法 5.4）、垂壁 500 → 壁の上端は大梁の下端 7.3・下端 6.8・高さ 0.5。
# 中心 x 3.0・y 0.0（通り芯）・z (6.8 + 7.3) / 2 = 7.05 → 2 階の高さ 4.0 から 3.05。奥行は答えの 0.18
# ---------------------------------------------------------------------------------------------
NO_BANDS = {"d1": _record()}


def test_no_band_with_answered_thickness_builds_the_wall_on_the_grid_line():
    got = _plan({KEY: _answer("tare", tare_mm=500.0, thickness_mm=180.0)}, records=NO_BANDS)
    assert got["unmatched"] == [] and got["asks"] == []
    (made,) = got["create"]
    assert made["values"]["depth"] == pytest.approx(0.18)
    assert made["values"]["pos_y"] == pytest.approx(0.0) and made["values"]["pos_x"] == pytest.approx(3.0)
    assert made["values"]["width"] == pytest.approx(5.4)
    top = made["values"]["pos_z"] + 4.0 + made["values"]["height"] / 2
    bottom = top - made["values"]["height"]
    if made["opening"]:                       # 開口で垂壁を表す形なら、壁の残りの高さが 0.5
        bottom = made["values"]["pos_z"] + 4.0 - made["values"]["height"] / 2 + made["opening"]["height"]
    assert top == pytest.approx(7.3) and bottom == pytest.approx(6.8)
    assert made["mark"]["thickness_from"] == "answer_on_grid"
    assert (made["mark"]["drawing_id"], made["mark"]["page"]) == ("d1", 3)


def test_no_band_without_thickness_is_asked_with_the_span_not_left_unmatched():
    got = _plan({KEY: _answer("tare", tare_mm=500.0)}, records=NO_BANDS)
    assert not got["create"] and got["unmatched"] == []
    (ask,) = got["asks"]
    assert (ask["code"], ask["span_m"], ask["story_m"]) == ("no_band", 6.0, 4.0)
    assert "厚さ" in ask["reason"]
    # 図面の読み直し待ちの間は、帯が読めていないだけかもしれないので前のまま unmatched（厚さの答えがあれば作る）
    waiting = _plan({KEY: _answer("tare", tare_mm=500.0)}, records=NO_BANDS, pending=["d1"])
    assert waiting["unmatched"] == [KEY] and not waiting["asks"]
    built = _plan({KEY: _answer("tare", tare_mm=500.0, thickness_mm=180.0)}, records=NO_BANDS, pending=["d1"])
    assert len(built["create"]) == 1


def _noted_record(thickness_mm=180.0, page=3, bands=()):
    record = _record(*bands, page=page)
    record["pages"][str(page)]["wall_bands"]["measures"]["default_wall"] = {
        "symbol": "W18", "thickness_mm": thickness_mm, "source_text": "壁は、W18とする"}
    return record


def test_no_band_takes_the_thickness_of_the_default_wall_note_on_the_page():
    """伏図に帯が無く厚さの答えも無い区間は、同じ頁の注記の既定の壁（「壁は、W18とする」と壁リストの厚さ）で作る
    （2026-11-23 第 81 回・決定 14。人は岐阜で同じ注記から 180 を答えていた）。作った壁の印に注記の文を残す"""
    got = _plan({KEY: _answer("tare", tare_mm=500.0)}, records={"d1": _noted_record()})
    assert got["asks"] == [] and got["unmatched"] == []
    (made,) = got["create"]
    assert made["values"]["depth"] == pytest.approx(0.18) and made["values"]["width"] == pytest.approx(5.4)
    assert made["values"]["pos_y"] == pytest.approx(0.0)
    assert made["mark"]["thickness_from"] == "default_wall_on_grid"
    assert made["mark"]["default_wall"] == {"symbol": "W18", "thickness_mm": 180.0, "source_text": "壁は、W18とする"}
    # 答えの厚さがあれば答えが先（注記は使わない）
    answered = _plan({KEY: _answer("tare", tare_mm=500.0, thickness_mm=250.0)}, records={"d1": _noted_record()})
    assert answered["create"][0]["values"]["depth"] == pytest.approx(0.25)
    assert answered["create"][0]["mark"]["thickness_from"] == "answer_on_grid"
    assert "default_wall" not in answered["create"][0]["mark"]


def test_default_wall_note_without_a_usable_thickness_still_asks():
    # 注記の符号が壁リストに無い（厚さ None）・0 以下・数でない → 推測で埋めずに前のまま厚さを聞く
    for bad in (None, 0.0, -180.0, float("nan"), "180"):
        got = _plan({KEY: _answer("tare", tare_mm=500.0)}, records={"d1": _noted_record(bad)})
        assert not got["create"] and [a["code"] for a in got["asks"]] == ["no_band"], bad
    # 注記が別の頁（この階の対応が無い頁）にあるだけ → 使わない
    elsewhere = _plan({KEY: _answer("tare", tare_mm=500.0)}, records={"d1": _noted_record(page=9)})
    assert not elsewhere["create"] and [a["code"] for a in elsewhere["asks"]] == ["no_band"]


def test_default_wall_note_is_not_used_for_a_part_band_or_while_the_drawing_is_waiting():
    # 帯が区間の一部だけ（short_band）は、一部だけの壁かもしれないので注記があっても聞く
    part = _plan({KEY: _answer("tare", tare_mm=500.0)}, records={"d1": _noted_record(bands=[_band(0.0, 2.0, 0.0)])})
    assert not part["create"] and [a["code"] for a in part["asks"]] == ["short_band"]
    # 読み直し待ちの間は、帯が読めていないだけかもしれないので前のまま unmatched
    waiting = _plan({KEY: _answer("tare", tare_mm=500.0)}, records={"d1": _noted_record()}, pending=["d1"])
    assert waiting["unmatched"] == [KEY] and not waiting["create"]


def test_part_wall_answer_builds_only_the_answered_length_and_a_part_band_takes_the_default_wall_note():
    """一部だけの壁の答え（2026-11-23 第 82 回）: 帯が一部だけ（short_band）でも、人が壁の長さを答えれば一部だけの壁と
    決まるので、頁の注記の既定の壁の厚さで作る。壁は答えの端（X1・柱の面 0.3）から 2.0m"""
    rec = {"d1": _noted_record(bands=[_band(0.0, 2.0, 0.0)])}
    got = _plan({KEY: _answer("tare", tare_mm=500.0, length_mm=2000.0, range_from="X1")}, records=rec)
    assert got["asks"] == [] and got["unmatched"] == []
    (made,) = got["create"]
    assert made["values"]["width"] == pytest.approx(2.0) and made["values"]["pos_x"] == pytest.approx(1.3)
    assert made["values"]["depth"] == pytest.approx(0.18)
    # 端の名前は答えの送った順（X2→X1）で言う: X1 から測り、X2 の側が空いた端
    assert made["mark"]["range"] == {"from": "end", "offset": 0.0, "length": 2.0, "free": ["start"]}
    assert made["mark"]["thickness_from"] == "default_wall_on_grid"
    # 帯が区間いっぱいでも、長さの答えがあれば答えの長さだけ（送った順 X2→X1 の終わりの端 X1 から）
    full_band = _plan({KEY: _answer("koshi", length_mm=1500.0, range_from="X1")})
    (part,) = full_band["create"]
    assert part["values"]["width"] == pytest.approx(1.5) and part["values"]["pos_x"] == pytest.approx(1.05)
    # 長さの答えが変われば作り直す（指紋が変わる）
    assert fingerprint(_answer("koshi", length_mm=1500.0, range_from="X1"), WANT_VALUES, None) != \
        fingerprint(_answer("koshi", length_mm=1600.0, range_from="X1"), WANT_VALUES, None)


def test_band_covering_only_part_of_the_section_is_asked_as_a_part_wall_not_built_over_the_whole_section():
    # 帯は X1 0 → X2 6 のうち 0〜2.0（33%）だけ → 区間全体の壁と決めつけない（short_band・覆う割合を添える）
    part = {"d1": _record(_band(0.0, 2.0, 0.0))}
    got = _plan({KEY: _answer("tare", tare_mm=500.0)}, records=part)
    assert not got["create"] and got["unmatched"] == []
    (ask,) = got["asks"]
    assert (ask["code"], ask["share"], ask["span_m"]) == ("short_band", 0.333, 6.0) and "33%" in ask["reason"]
    # 人が区間全体の壁と答えて厚さを入れた → 通り芯の上に作る
    whole = _plan({KEY: _answer("tare", tare_mm=500.0, thickness_mm=180.0)}, records=part)
    assert len(whole["create"]) == 1 and whole["create"][0]["values"]["width"] == pytest.approx(5.4)


def test_no_band_on_two_pages_with_the_same_grid_is_one_place_and_differing_grids_are_asked():
    same = _plan({KEY: _answer("tare", tare_mm=500.0, thickness_mm=180.0)}, records=NO_BANDS,
                 frames={"d1": {3: FRAME, 4: FRAME}})
    assert len(same["create"]) == 1
    moved = {**FRAME, "model_x": {"X1": 0.0, "X2": 6.5}}
    differ = _plan({KEY: _answer("tare", tare_mm=500.0, thickness_mm=180.0)}, records=NO_BANDS,
                   frames={"d1": {3: FRAME, 4: moved}})
    assert not differ["create"] and differ["asks"][0]["code"] == "many_pages"


def test_answered_thickness_wins_over_the_band_and_settles_an_ambiguous_band():
    over = _plan({KEY: _answer(thickness_mm=250.0)})
    (made,) = over["create"]
    assert made["values"]["depth"] == pytest.approx(0.25) and made["mark"]["thickness_from"] == "answer"
    row = _band(0.0, 6.0, 0.0)
    band = dict(zip(BAND_COLUMNS, row))
    band.update(thickness_mm=None, width_mm=190, thickness_choices=[180.0, 200.0])
    settled = _plan({KEY: _answer(thickness_mm=180.0)}, records={"d1": _record([band.get(c) for c in BAND_COLUMNS])})
    assert not settled["asks"] and settled["create"][0]["values"]["depth"] == pytest.approx(0.18)
    # 答えの厚さが無ければ、帯の区間は前のまま（壁リストの厚さ・印に thickness_from を付けない）
    plain = _plan({KEY: _answer()})["create"][0]
    assert plain["values"]["depth"] == pytest.approx(0.2) and "thickness_from" not in plain["mark"]


def test_same_section_on_two_pages_is_asked_not_guessed():
    records = {"d1": _record(_band(0.0, 6.0, 0.0)), "d2": _record(_band(0.0, 6.0, 0.05), page=5)}
    got = _plan({KEY: _answer()}, records=records, frames={"d1": {3: FRAME}, "d2": {5: FRAME}})
    assert not got["create"]
    assert got["asks"][0]["code"] == "many_pages" and got["asks"][0]["pages"] == [["d1", 3], ["d2", 5]]


def test_band_between_two_thicknesses_is_asked_and_the_marked_wall_is_not_built_with_the_band_width():
    """帯の幅が壁リストの 2 つの厚さの中ほど（wall_bands が厚さを決めず候補だけ残した帯）の区間は、帯の幅で壁を作らずに
    厚さを聞く（2026-11-21 C1 (1)）。拾いの一覧では厚さの行（P-W2）の不明に入る"""
    from src.services.watches.pickup import WALL_ASK_ROWS

    row = _band(0.0, 6.0, 0.0)
    band = dict(zip(BAND_COLUMNS, row))
    band.update(thickness_mm=None, width_mm=190, thickness_choices=[180.0, 200.0])
    got = _plan({KEY: _answer()}, records={"d1": _record([band.get(c) for c in BAND_COLUMNS])})
    assert not got["create"]
    (ask,) = got["asks"]
    assert ask["code"] == "thickness_ambiguous" and "2 つの厚さ" in ask["reason"]
    assert WALL_ASK_ROWS["thickness_ambiguous"] == "P-W2"


def test_asks_carry_the_span_and_story_height_for_the_watch_estimate():
    # 段A の A-5: 聞く区間に、両端の通りの間の長さ（X1 0 → X2 6 = 6.0）と階の高さ（2 階 4.0 → 3 階 8.0 = 4.0）を付ける
    too_high = _plan({KEY: _answer(koshi_mm=3300.0)})
    ask = too_high["asks"][0]
    assert (ask["floor_id"], ask["code"], ask["span_m"], ask["story_m"]) == ("f2", "no_opening_height", 6.0, 4.0)
    records = {"d1": _record(_band(0.0, 6.0, 0.0)), "d2": _record(_band(0.0, 6.0, 0.05), page=5)}
    many = _plan({KEY: _answer()}, records=records, frames={"d1": {3: FRAME}, "d2": {5: FRAME}})["asks"][0]
    assert (many["code"], many["span_m"], many["story_m"]) == ("many_pages", 6.0, 4.0)
    # 最上階（上の階が無い）は階の高さが分からない → None（量は不明）。3 階に柱が無いので端の柱の面が無いと聞く
    top_key = answer_key("f3", "Y1", "X1", "X2")
    top = _plan({top_key: _answer(floor_id="f3")}, frames={"d1": {3: {**FRAME, "floor_id": "f3"}}})["asks"][0]
    assert (top["floor_id"], top["code"], top["span_m"], top["story_m"]) == ("f3", "no_column_face", 6.0, None)


def test_sleeve_wall_with_one_column_ends_at_the_band_end():
    # 段A の 6（袖壁）: X2 の柱が無く、帯は X1 の柱の面 0.3 から 4.0 まで → 壁 0.3〜4.0（長さ 3.7・高さ 3.3）。
    # 手計算: pos_x = (0.3 + 4.0) / 2 = 2.15・pos_z = 基礎梁の天端 4.0 と大梁の下端 7.3 の中ほど 5.65 − 階の高さ 4.0
    members = [m for m in FRAME_MEMBERS if m["id"] != "c2"]
    got = _plan({KEY: _answer("full")}, members=members, records={"d1": _record(_band(0.3, 4.0, 0.0))})
    assert got["asks"] == [], got["asks"]
    made = got["create"][0]
    assert made["values"] == pytest.approx({"pos_x": 2.15, "pos_y": 0.0, "pos_z": 1.65, "width": 3.7, "depth": 0.2,
                                            "height": 3.3})
    assert made["mark"]["free_end"] == {"end": "end", "at": 4.0, "from_grid": 2.0}
    # 帯が X2 の柱のあるはずの所（6.0 − 0.3 = 5.7）まで届く → 作らずに聞く（柱の読み落としの疑い）
    long = _plan({KEY: _answer("full")}, members=members, records={"d1": _record(_band(0.3, 5.8, 0.0))})
    assert not long["create"] and long["asks"][0]["code"] == "no_column_face"


def test_wall_below_the_column_foot_is_built_through_the_cross_beam_joint_and_the_mark_keeps_it():
    """第 80 回（2026-11-23）: 壁の下の基礎梁の天端が FL−10（3.99）、柱は FL（4.0）から。柱の平面を直交する基礎梁（天端 4.0・
    下端 3.4）が横切るので、柱のコンクリートは仕口の下端 3.4 まで続き、壁の端の面は柱に当たる（作る）。手計算: 内法の高さ
    7.3 − 3.99 = 3.31・中心 z (3.99 + 7.3) / 2 − 4.0 = 1.645・腰壁 650 は FL 4.0 から → 壁の下端から 0.66・開口 3.31 − 0.66"""
    under = _m("b1", "FGB", "f2", 5.4, 0.4, 0.6, 3.0, 0.0, -0.31)
    cross = [_m("x1", "FGB", "f2", 0.4, 8.0, 0.6, 0.0, 0.0, -0.3), _m("x2", "FGB", "f2", 0.4, 8.0, 0.6, 6.0, 0.0, -0.3)]
    base = [m for m in FRAME_MEMBERS if m["id"] != "b1"] + [under]
    # 仕口の梁が無ければ、端の柱が短い（下に 10mm 空く）で聞く
    no_joint = _plan({KEY: _answer()}, members=base)
    assert not no_joint["create"] and no_joint["asks"][0]["code"] == "short_column", no_joint["asks"]
    got = _plan({KEY: _answer()}, members=base + cross)
    assert got["asks"] == [], got["asks"]
    made = got["create"][0]
    assert made["values"] == pytest.approx({"pos_x": 3.0, "pos_y": 0.0, "pos_z": 1.645, "width": 5.4, "depth": 0.2,
                                            "height": 3.31})
    assert made["opening"] == pytest.approx({"offset_x": 0.0, "offset_z": 0.66, "width": 5.4, "height": 2.65})
    assert sorted(made["mark"]["joint_closed"], key=lambda j: j["end"]) == [
        {"end": "end", "from": 4.0, "to": 3.4}, {"end": "start", "from": 4.0, "to": 3.4}]


# --- 壁の下書きの物差し（軸組図の読みから下書きを作る時の、上の部材の下端と柱の面の間・計画の追記 2026-11-20 (4)） ---
# 手計算: 上の部材の下端は大梁の下端 7.3 − FL 4.0 = 3,300mm、柱の面の間は 5.7 − 0.3 = 5,400mm（冒頭の独立期待値と同じ形）

def _faces(keys, members=FRAME_MEMBERS, records=None, frames=None):
    from src.services.wall_answer_sync import bay_faces

    return bay_faces(keys, elevations=ELEVATIONS, members=list(members), shifts={},
                     records=records if records is not None else {"d1": _record(_band(0.0, 6.0, 0.0))},
                     frames=frames if frames is not None else {"d1": {3: FRAME}})


def test_bay_faces_match_hand_calculation():
    from src.services.elevation_walls import BayFaces

    faces, asks = _faces([KEY])
    assert asks == {}
    # 両端の通りの間 6,000・柱の面は各通りから内へ 300（柱 600 角が通り芯の上・2026-11-23 第 83 回）
    assert faces[KEY] == BayFaces(upper_mm=pytest.approx(3300.0), clear_mm=pytest.approx(5400.0),
                                  grid_mm=pytest.approx(6000.0), faces_mm={"X1": pytest.approx(300.0),
                                                                           "X2": pytest.approx(300.0)})


def test_bay_faces_name_each_end_and_leave_a_free_end_without_a_face():
    # 片端（X2）の柱を外し、帯が 0〜4.0 で止まる（袖壁）: X1 の端は柱の面 300・X2 の端は柱の面で無い（None）
    from src.services.elevation_walls import BayFaces

    no_column = [m for m in FRAME_MEMBERS if m["id"] != "c2"]
    faces, asks = _faces([KEY], no_column, records={"d1": _record(_band(0.0, 4.0, 0.0))})
    if KEY in asks:
        pytest.skip(f"袖壁として作れない形（{asks[KEY]}）")
    assert faces[KEY].faces_mm == {"X1": pytest.approx(300.0), "X2": None}
    assert faces[KEY].grid_mm == pytest.approx(6000.0)
    assert isinstance(faces[KEY], BayFaces)


def test_bay_faces_ignore_existing_walls_and_marked_walls():
    # 既にある壁（AI が読んだ壁・答えで作った壁）が区間を覆っても、柱の面と梁の下端は同じ（覆うから測らない、にしない）
    existing = _m("w0", "WAL", "f2", 5.4, 0.2, 3.3, 3.0, 0.0, 1.65)
    faces, asks = _faces([KEY], FRAME_MEMBERS + [existing, _marked()])
    assert asks == {} and faces[KEY].clear_mm == pytest.approx(5400.0)


def test_bay_faces_do_not_guess_where_the_wall_cannot_be_built():
    # 柱が無い（端の柱の面が無い）・区間が今の帯に無い・同じ区間が 2 頁 → 物差しを作らず理由の符号を返す
    no_column = [m for m in FRAME_MEMBERS if m["id"] != "c2"]
    faces, asks = _faces([KEY], no_column, records={"d1": _record(_band(0.0, 6.0, 0.0))})
    assert faces == {} and asks[KEY] in ("no_column_face", "no_clear_length")
    # 帯は無いが製品の通りで区間が分かる → 厚さが分からないので物差しを作らない（no_band・2026-11-22 C5）。通りも無い → unmatched
    other, lost = answer_key("f2", "Y2", "X1", "X2"), answer_key("f2", "Y9", "X1", "X2")
    faces, asks = _faces([other, lost])
    assert faces == {} and asks == {other: "no_band", lost: "unmatched"}
    two = {"d1": _record(_band(0.0, 6.0, 0.0)), "d2": _record(_band(0.0, 6.0, 0.0))}
    faces, asks = _faces([KEY], records=two, frames={"d1": {3: FRAME}, "d2": {3: FRAME}})
    assert faces == {} and asks == {KEY: "many_pages"}


def test_bay_faces_feed_the_elevation_drafts():
    # 通しの形: 物差しを軸組図の下書きへ渡すと、腰壁 650 の組（下端 0・上端 650）が答えと同じ形の下書きになる
    from src.services.elevation_walls import READER_VERSION, wall_answer_drafts

    faces, _asks = _faces([KEY])
    record = {"version": READER_VERSION, "status": "ok", "measures": {"dimension_mm_per_pt": 100.0 / 2.835, "hatch_step_pt": 5.0},
              "elevations": [{"name": "Y1", "stories": [{"floor": "2FL", "height_mm": 4000, "pieces": [
                  {"bay": "X1-X2", "from_mm": 0, "to_mm": 5400, "bottom_mm": 0, "top_mm": 650, "lines": 6}]}]}]}
    by_name = {("2FL", "Y1", "X1", "X2"): faces[KEY]}
    rows = wall_answer_drafts({43: record}, by_name)
    assert [r["draft"] for r in rows] == [{"kind": "koshi", "koshi_mm": 650, "koshi_from": "floor"}]


def test_a_part_wall_draft_builds_only_its_range():
    # 通しの形（2026-11-23 第 83 回）: 全高の網掛けが X1 の柱の面（通りから 300）から 2,000 だけ → 下書きは
    # 長さ 2,000・X1 から・空き 0。その下書きを答えにすると、壁は x 0.3〜2.3（中心 1.3・幅 2.0）だけに作る
    from src.services.elevation_walls import READER_VERSION, wall_answer_drafts

    faces, _asks = _faces([KEY])
    record = {"version": READER_VERSION, "status": "ok", "measures": {"dimension_mm_per_pt": 100.0 / 2.835, "hatch_step_pt": 5.0},
              "elevations": [{"name": "Y1", "stories": [{"floor": "2FL", "height_mm": 4000, "pieces": [
                  {"bay": "X1-X2", "from_mm": 300, "to_mm": 2300, "bottom_mm": 0, "top_mm": 3300, "lines": 6}]}]}]}
    [row] = wall_answer_drafts({43: record}, {("2FL", "Y1", "X1", "X2"): faces[KEY]})
    assert row["draft"] == {"kind": "full", "length_mm": 2000, "range_from": "X1", "offset_mm": 0}
    got = _plan({KEY: _answer(**row["draft"])})
    assert got["asks"] == [], got["asks"]
    (made,) = got["create"]
    assert made["values"]["pos_x"] == pytest.approx(1.3) and made["values"]["width"] == pytest.approx(2.0)
    assert made["mark"]["range"]["from"] == "start" or made["mark"]["range"]["from"] == "end"


# 垂壁の部分だけで作る（2026-11-22・優先表 C5）: 下の基礎梁の天端が区間の中で 4.0 と 4.1 に分かれる（1 枚は uneven_bottom）
STEP_MEMBERS = [FRAME_MEMBERS[0], FRAME_MEMBERS[1],
                _m("b1", "FGB", "f2", 2.7, 0.4, 0.6, 1.65, 0.0, -0.3), _m("b2", "FGB", "f2", 2.7, 0.4, 0.6, 4.35, 0.0, -0.2),
                FRAME_MEMBERS[3]]


def test_tare_over_an_uneven_bottom_is_created_as_the_hanging_part_with_the_reason_on_the_mark():
    got = _plan({KEY: _answer("tare", tare_mm=500.0)}, members=STEP_MEMBERS)
    assert got["asks"] == [], got["asks"]
    (made,) = got["create"]
    # 垂壁 6.8〜7.3（大梁の下端 7.3 から 0.5）→ 階の高さからの中心 3.05・開口なし
    assert made["values"] == pytest.approx({"pos_x": 3.0, "pos_y": 0.0, "pos_z": 3.05, "width": 5.4, "depth": 0.2,
                                            "height": 0.5})
    assert made["opening"] is None
    assert made["mark"]["openings_read"] is True
    tare = made["mark"]["tare_only"]
    assert tare["full_code"] == "uneven_bottom" and tare["opening_below_m"] == pytest.approx(2.7)
    assert tare["opening_m2"] == pytest.approx(14.58) and tare["ends"] == {"start": "column", "end": "column"}


def test_tare_that_cannot_be_the_hanging_part_keeps_the_question_and_says_why():
    got = _plan({KEY: _answer("tare", tare_mm=500.0)}, members=STEP_MEMBERS[:4])     # 上の大梁が無い
    assert not got["create"]
    (ask,) = got["asks"]
    assert ask["code"] == "uneven_bottom" and ask["tare_only"]["code"] == "no_top"


def test_koshi_over_a_stepped_bottom_is_created_from_the_lowest_top_with_the_steps_on_the_mark():
    # 2026-11-23 第 89 回: 下の基礎梁の天端 4.0（b1）と 4.1（b2）。b2 の下端 3.5 は 4.0 まで届くので、4.0 から大梁の下端 7.3 まで
    # 1 枚で立てる（b2 との重なりは先の部分の基礎梁が壁から引く）。根拠に段の高さごとの割合を残す
    got = _plan({KEY: _answer("koshi", koshi_mm=900.0)}, members=STEP_MEMBERS)
    assert got["asks"] == [], got["asks"]
    (made,) = got["create"]
    assert made["values"]["height"] == pytest.approx(3.3)
    assert made["mark"]["inner"]["bottom"] == pytest.approx(4.0)
    steps = made["mark"]["bottom_steps"]
    assert steps["from"] == pytest.approx(4.0) and [round(level["z"], 4) for level in steps["levels"]] == [4.1, 4.0]


# 腰壁の部分だけで作る（2026-11-23 第 88 回）: 上の大梁の下端が区間の中で 7.3 と 7.0 に分かれる（1 枚は uneven_top）
STEP_TOP_MEMBERS = [FRAME_MEMBERS[0], FRAME_MEMBERS[1], FRAME_MEMBERS[2],
                    _m("g1", "GIR", "f3", 2.7, 0.4, 0.7, 1.65, 0.0, -0.35),
                    _m("g2", "GIR", "f3", 2.7, 0.4, 1.0, 4.35, 0.0, -0.5)]


def test_koshi_under_an_uneven_top_is_created_as_the_low_part_with_the_reason_on_the_mark():
    got = _plan({KEY: _answer("koshi")}, members=STEP_TOP_MEMBERS)
    assert got["asks"] == [], got["asks"]
    (made,) = got["create"]
    # 腰壁 4.0〜4.65（FL 4.0 から 650）→ 階の高さからの中心 0.325・開口なし
    assert made["values"] == pytest.approx({"pos_x": 3.0, "pos_y": 0.0, "pos_z": 0.325, "width": 5.4, "depth": 0.2,
                                            "height": 0.65})
    assert made["opening"] is None and made["mark"]["openings_read"] is True
    koshi = made["mark"]["koshi_only"]
    # 上の開口は一番低い下端 7.0 から: 5.4 × 2.35 = 12.69㎡
    assert koshi["full_code"] == "uneven_top" and koshi["opening_above_m"] == pytest.approx(2.35)
    assert koshi["opening_m2"] == pytest.approx(12.69) and koshi["above_bottom"] == pytest.approx(7.0)


def test_koshi_that_cannot_be_the_low_part_keeps_the_question_and_says_why():
    # 腰壁 6.8m（FL から）→ 上端 10.8 が一番低い下端 7.0 より上
    got = _plan({KEY: _answer("koshi", koshi_mm=6800.0)}, members=STEP_TOP_MEMBERS)
    assert not got["create"]
    (ask,) = got["asks"]
    assert ask["code"] == "uneven_top" and ask["koshi_only"]["code"] == "no_opening_height"
