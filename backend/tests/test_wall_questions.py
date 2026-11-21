"""壁の質問の表（C4・2026-11-21・src/services/wall_questions.py と GET /api/projects/{id}/wall-questions）。

守りたいこと:
- 区間の行の出どころ（伏図の帯・軸組図の読み・人の答え）を 1 つの表にまとめ、どれか 1 つにあれば行にする
- 推奨の答えは軸組図の下書きだけ。人の答えとは別の欄に持ち、違えば印を付ける（答えにも計算にも入れない）
- 下書きにならない区間は理由を返す。軸組図の階が案件の階に当たらない区間は行にせず、数と理由を残す（黙って捨てない）
- 区間の今の状態は、答えから壁を作る段取り（plan_answered_walls）と同じ判定
- 読むだけ（案件の設定を書かない）。他社の案件は 404

手計算の形は tests/test_wall_answer_sync.py と同じ（2 階・通り Y1 の X1〜X2・柱の面の間 5.4m・上の大梁の下端は FL から 3.3m）。
軸組図の記録は tests/test_elevation_wall_drafts.py と同じ縮尺（紙の上の 1mm ＝ 100mm）。腰壁の組 0〜650mm・幅 300〜5,700mm
（柱の面の間 5,400mm を覆う）→ 下書き 腰壁 650。
"""
from uuid import uuid4

from src.db.models import Floor, Project
from src.services import elevation_walls as E
from src.services.wall_answers import SETTING_KEY, answer_key
from src.services.wall_questions import question_rows

from tests.test_wall_answer_sync import FRAME, FRAME_MEMBERS, KEY, _answer, _band, _marked, _record

FLOORS = [{"id": "f1", "name": "1F", "elevation": 0.0}, {"id": "f2", "name": "2F", "elevation": 4.0},
          {"id": "f3", "name": "3F", "elevation": 8.0}]
MM_PER_PT = 2540 / 72


def _elevation(pieces_by_line, floor="2FL"):
    """軸組図の 1 頁（compact_record の形）。pieces_by_line = {通り: {区間: [(線の数, 始め, 終わり, 下端, 上端)]}}"""
    elevations = []
    for line, bays in pieces_by_line.items():
        rows = [[bay, *piece] for bay, pieces in bays.items() for piece in pieces]
        elevations.append({"name": line, "grids": [["X1", 100.0], ["X2", 100.0 + 6000 / MM_PER_PT]],
                           "floors": {floor: 0, "3FL": 4000},
                           "stories": [{"floor": floor, "upper": "3FL", "height_mm": 4000, "pieces": rows}]})
    return {"version": E.READER_VERSION, "status": "ok", "reason": None,
            "measures": {"dimension_mm_per_pt": MM_PER_PT, "hatch_step_pt": 20.0, "hatch_angle_deg": 45.0},
            "piece_columns": list(E.PIECE_COLUMNS), "elevations": elevations}


KOSHI = {"X1-X2": [(5, 300, 5700, 0, 650)]}


def _records(elevation=None, bands=None):
    record = _record(*(bands if bands is not None else [_band(0.0, 6.0, 0.0)]))
    if elevation is not None:
        record["pages"]["43"] = {"elevation_walls": elevation}
    return {"d1": record}


def _table(answers=None, members=FRAME_MEMBERS, records=None, floors=FLOORS, pending=None):
    return question_rows(floors=floors, answers=answers or {}, members=list(members), shifts={},
                         records=records if records is not None else _records(_elevation({"Y1": KOSHI})),
                         frames={"d1": {3: FRAME}}, pending_drawings=pending)


def _row(table, key=KEY):
    [row] = [r for r in table["rows"] if r["key"] == key]
    return row


def test_band_section_with_elevation_draft_is_one_unanswered_row_with_a_recommendation():
    table = _table()
    assert len(table["rows"]) == 1
    row = _row(table)
    assert (row["floor_id"], row["floor_name"], row["line"], row["start"], row["end"]) == ("f2", "2F", "Y1", "X1", "X2")
    assert row["sources"] == ["band", "elevation"]
    assert row["answer"] is None and row["state"] == "unanswered"
    assert row["recommended"] == {"kind": "koshi", "koshi_mm": 650, "koshi_from": "floor"}
    assert row["recommended_from"] == {"drawing_id": "d1", "pages": [43]} and row["recommended_ask"] is None
    assert table["summary"]["by_state"]["unanswered"] == 1 and table["summary"]["recommended"] == 1
    assert table["summary"]["elevation_pages"] == 1 and table["unmapped_floors"] == []


def test_answer_state_and_difference_from_the_recommendation():
    same = _row(_table({KEY: _answer()}))                          # 腰壁 650（推奨と同じ）
    assert same["state"] == "will_build" and same["differs"] is False
    assert same["answer"]["kind"] == "koshi" and same["answer"]["koshi_mm"] == 650.0
    assert same["sources"] == ["band", "elevation", "answer"]
    other = _row(_table({KEY: _answer(koshi_mm=1150.0)}))          # 人は 1,150 と答えた → 人の答えのまま・印だけ
    assert other["state"] == "will_build" and other["differs"] is True
    assert other["answer"]["koshi_mm"] == 1150.0 and other["recommended"]["koshi_mm"] == 650
    built = _row(_table({KEY: _answer()}, FRAME_MEMBERS + [_marked()]))   # 前に作った壁がそのまま
    assert built["state"] == "built"


def test_section_without_band_keeps_the_row_and_says_why_there_is_no_recommendation():
    # 軸組図にだけある区間（伏図の帯が無い Y2）→ 物差しが無いので下書きにしない。理由を返す
    table = _table(records=_records(_elevation({"Y1": KOSHI, "Y2": KOSHI})))
    row = _row(table, answer_key("f2", "Y2", "X1", "X2"))
    assert row["sources"] == ["elevation"] and row["recommended"] is None
    assert row["recommended_ask"]["code"] == "no_faces:unmatched"
    assert "伏図の壁の帯" in row["recommended_ask"]["reason"]
    # 1 本だけの線（網掛けか分からない）も理由つき
    stray = _row(_table(records=_records(_elevation({"Y1": {"X1-X2": [(1, 300, 5700, 0, 650)]}}))))
    assert stray["recommended"] is None and stray["recommended_ask"]["code"] == "no_group"


def test_elevation_floor_not_in_the_project_is_counted_not_dropped():
    table = _table(records=_records(_elevation({"Y1": KOSHI}, floor="5FL")))
    assert table["unmapped_floors"] == [{"name": "5FL", "why": "no_floor", "sections": 1}]
    assert _row(table)["sources"] == ["band"]                      # 伏図の帯の行は残る（推奨なし）
    twice = [*FLOORS, {"id": "f2b", "name": "2階", "elevation": 4.0}]
    table = _table(floors=twice)
    assert table["unmapped_floors"] == [{"name": "2FL", "why": "many_floors", "sections": 1}]


def test_answer_without_a_section_in_the_drawings_stays_visible():
    lost = answer_key("f2", "Y9", "X1", "X2")
    table = _table({lost: _answer(line="Y9")}, records=_records(bands=[]))
    row = _row(table, lost)
    assert row["sources"] == ["answer"] and row["state"] == "unmatched" and row["answer"]["kind"] == "koshi"


def test_answer_that_cannot_build_carries_the_reason():
    # 腰壁の答えの区間に、印の無い既にある全高の壁が重なる → 作らずに聞く（existing_wall）
    wall = {**FRAME_MEMBERS[0], "id": "w9", "type": "WAL", "width": 5.4, "depth": 0.2, "height": 3.3,
            "pos_x": 3.0, "pos_y": 0.0, "pos_z": 1.65}
    row = _row(_table({KEY: _answer()}, FRAME_MEMBERS + [wall]))
    assert row["state"] == "ask" and row["state_code"] == "existing_wall" and row["state_reason"]


# ---------------------------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------------------------
async def test_get_reads_without_writing_and_hides_other_organizations(
        client, async_db_session, test_organization, test_user, auth_cookies, other_organization, other_user):
    db = async_db_session
    project = Project(id=uuid4(), name="壁の質問", organization_id=test_organization.id, created_by=test_user.id,
                      settings={})
    floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=4.0)
    key = answer_key(str(floor.id), "YA2", "XA3", "XA4")
    project.settings = {SETTING_KEY: {key: {"floor_id": str(floor.id), "line": "YA2", "start": "XA3", "end": "XA4",
                                            "kind": "full", "reason": "", "by": str(test_user.id), "at": "x"}}}
    stranger = Project(id=uuid4(), name="他社", organization_id=other_organization.id, created_by=other_user.id,
                       settings={})
    db.add_all([project, floor, stranger])
    await db.commit()
    before = dict(project.settings)

    response = await client.get(f"/api/projects/{project.id}/wall-questions", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    body = response.json()
    [row] = body["rows"]
    assert row["key"] == key and row["state"] == "unmatched" and row["answer"]["kind"] == "full"
    assert body["summary"]["answered"] == 1
    await db.refresh(project)
    assert project.settings == before and project.calculation_stale_reason is None

    assert (await client.get(f"/api/projects/{stranger.id}/wall-questions", cookies=auth_cookies)).status_code == 404
    assert (await client.get(f"/api/projects/{project.id}/wall-questions")).status_code == 401
