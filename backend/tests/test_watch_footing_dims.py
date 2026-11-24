"""見張り「独立基礎の縦横と伏図の寸法線」（2026-11-24・決定 16・反省の台帳 45・描き方の知識 52）。

わざと作った小さな伏図の頁（顧客の図面は使わない・縮尺は 1mm＝頁の 0.00001）:
- 通り芯の交点 (0.5, 0.5) に独立基礎。横の寸法線「580」「220」（区間 800・線は基礎の上の外）、縦の寸法線「620」「980」
  （区間 1,600・線は基礎の右の外）。
- 基礎の上の柱の台の寸法線「555」「195」・「375」「375」は、基礎の四角の内側に線がある（基礎の寸法にしない）。
- 縦の「325」「4250」（床やピットの寸法との組合せ・縦横の比が 3 を超える）も基礎の寸法にしない。
- 通り芯の間の寸法「8500」「9000」「9000」は縮尺の票になるが、組の和が大きいので残さない。
守りたいこと:
- 頁の記録に縮尺と組が残り、基礎の縦横を 800×1,600 と読める。
- 1.6×1.6 と読んだ基礎を階ごとの 1 つの問いにし、量は数えすぎの側 2×(3.2−2.4)×0.45＝0.72㎡。推奨は「直す」で幅 0.8・
  奥行 1.6。頁の横が部材の Y の向きの時は入れ替える。読みが寸法線と同じなら聞かない。前の版の記録は比べない。
- 「直す」で縦横が変わり、確認の印が外れ、要再計算になり、疑いが消える。取り消すと縦横と根拠の文が戻る。
"""
from uuid import uuid4

from sqlalchemy import select

from src.db.models import Floor, Member, Project
from src.services.watches.fixes import SETTING_FIXES
from src.services.watches.footing_dims import (
    DIM_PAIRS_READER, KIND, dim_pairs_stale, dimension_pairs, footing_dims,
)

S = 1e-5           # 頁の割合 / mm
C = 0.5            # 通り芯の交点


def h(text, x, y):
    """横書きの数の語（中心 x, y）"""
    return {"text": text, "bbox_2d": [x - 0.002, y - 0.001, x + 0.002, y + 0.001]}


def v(text, x, y):
    """縦書きの数の語"""
    return {"text": text, "bbox_2d": [x - 0.001, y - 0.002, x + 0.001, y + 0.002]}


def chain(make, parts, start, line, axis):
    """通り芯からの寸法の並び（start から parts の区間を順に。語は区間の中央）"""
    out, at = [], start
    for part in parts:
        middle = at + part / 2 * S
        out.append(make(str(part), middle, line) if axis == "x" else make(str(part), line, middle))
        at += part * S
    return out


def page_words(cx=C, cy=C):
    return (
        chain(h, (580, 220), cx - 580 * S, cy - 1250 * S, "x")          # 基礎の横（線は基礎の上の外）
        + chain(v, (620, 980), cy - 620 * S, cx + 700 * S, "y")         # 基礎の縦（線は基礎の右の外）
        + chain(h, (555, 195), cx - 555 * S, cy + 600 * S, "x")         # 柱の台の横（線は基礎の四角の内側）
        + chain(v, (375, 375), cy - 375 * S, cx - 400 * S, "y")         # 柱の台の縦（線は基礎の四角の内側）
        + chain(v, (325, 4250), cy - 325 * S, cx + 1200 * S, "y")       # 床やピットとの組合せ（細長い）
        + chain(h, (8500, 9000, 9000), 0.1, 0.3, "x")                   # 通り芯の間（縮尺の票）
        + chain(v, (8500, 9000, 9000), 0.1, 0.3, "y")
        + [h("F2", cx + 0.003, cy - 0.003), h("1,800", 0.9, 0.9)]
    )


def test_the_page_keeps_the_scale_and_the_footing_sized_pairs():
    record = dimension_pairs(page_words())
    assert abs(record["dim_scale"]["x"] - S) < S * 0.01 and abs(record["dim_scale"]["y"] - S) < S * 0.01
    kept = {(p[0], p[1], p[2]) for p in record["dim_pairs"]}
    assert {("x", 580, 220), ("y", 620, 980), ("x", 555, 195), ("y", 375, 375), ("y", 325, 4250)} <= kept
    assert not any(p[1] + p[2] > 6000 for p in record["dim_pairs"])       # 通り芯の間の寸法は残さない
    pair = next(p for p in record["dim_pairs"] if p[:3] == ["x", 580, 220])
    assert abs(pair[3] - (C - 580 * S)) < 1e-6 and abs(pair[4] - (C + 220 * S)) < 1e-6


def test_a_page_without_enough_dimension_numbers_keeps_nothing():
    assert dimension_pairs([h("580", 0.5, 0.5), h("220", 0.505, 0.5), h("F1", 0.6, 0.6)]) == {}


FLOORS = [{"id": "f1", "name": "1F", "elevation": 0.0}]
DRAWINGS = [{"id": "d1", "filename": "基礎伏図.pdf"}]


def _records(reader=True):
    first = dimension_pairs(page_words())
    record = {"pages": {"1": first}}
    if reader:
        record["dim_pairs_reader"] = DIM_PAIRS_READER
    return {"d1": record}


def _footing(id_, w, d, x, y, box_center, **extra):
    bx, by = box_center
    return {"id": id_, "floor_id": "f1", "type": "FND", "name": id_[:2].upper(), "width": w, "depth": d, "height": 0.45,
            "pos_x": x, "pos_y": y, "source_drawing_id": "d1", "source_page": 1,
            "source_bbox": [bx - 0.017, by - 0.019, bx + 0.017, by + 0.019], **extra}


def _members(w=1.6, d=1.6, swapped=False):
    # 2 つ目の基礎（寸法線なし）は頁の向きを決めるための物。頁の横に 8.5m 離れる
    other = (0.0, 8.5) if swapped else (8.5, 0.0)
    return [_footing("f2", w, d, 0.0, 0.0, (C, C)),
            _footing("f1", 0.8, 0.8, other[0], other[1], (C + 8500 * S, C))]


def test_a_square_read_of_a_long_footing_is_asked_with_the_overcount():
    found, checks = footing_dims(_members(), FLOORS, DRAWINGS, _records())
    (row,) = found
    assert row.kind == KIND and row.recommended == "fix" and row.convention == 52
    assert row.high_m2 == 0.0 and row.over_high_m2 == 0.72
    (item,) = row.fix["members"]
    assert item["change"] == "size" and (item["from_w_m"], item["from_d_m"]) == (1.6, 1.6)
    assert (item["to_w_m"], item["to_d_m"]) == (0.8, 1.6)
    assert "「580+220」" in item["because"] and "「620+980」" in item["because"]
    assert any("読み 1,600×1,600 → 寸法線 800×1,600" in text for text in row.details)
    assert any("寸法線の 2 つの数の組が読めない独立基礎 1 個" in text for text in row.details)
    assert checks[0]["result"] == "suspect"


def test_the_page_turned_against_the_members_swaps_width_and_depth():
    found, _ = footing_dims(_members(swapped=True), FLOORS, DRAWINGS, _records())
    (item,) = found[0].fix["members"]
    assert (item["to_w_m"], item["to_d_m"]) == (1.6, 0.8)


def test_a_read_matching_the_dimension_lines_either_way_is_not_asked():
    for w, d in ((0.8, 1.6), (1.6, 0.8), (0.82, 1.58)):
        found, checks = footing_dims(_members(w, d), FLOORS, DRAWINGS, _records())
        assert found == [] and checks[-1]["result"] == "ok", (w, d)


def test_old_records_equipment_and_footings_without_a_page_box_are_not_compared():
    found, checks = footing_dims(_members(), FLOORS, DRAWINGS, _records(reader=False))
    assert found == [] and "寸法線の組を読む前の図面の記録 1 件" in checks[0]["detail"]
    assert dim_pairs_stale({}) and not dim_pairs_stale(_records()["d1"])
    members = [{**m, "source_bbox": None} for m in _members()]
    found, checks = footing_dims(members, FLOORS, DRAWINGS, _records())
    assert found == [] and "取込の頁の位置が無い独立基礎 2 個" in checks[0]["detail"]
    members = [{**m, "location_type": "EQUIPMENT_FOUNDATION"} for m in _members()]
    found, checks = footing_dims(members, FLOORS, DRAWINGS, _records())
    assert found == [] and checks[0]["detail"] == "独立基礎はありません"


def test_plan_pages_keep_the_pairs_and_the_drawing_record_carries_the_reader_mark(monkeypatch):
    from src.services.watches import drawing_words

    # 図名の文字が無い頁（小さな建物の基礎伏図）でも残す
    page = drawing_words.page_record(page_words())
    assert page is not None and page.get("title") is None
    assert ("x", 580, 220) in {tuple(p[:3]) for p in page["dim_pairs"]} and page["dim_scale"]
    monkeypatch.setattr(drawing_words, "document_words", lambda content, count: {1: [h("F1", 0.5, 0.5)]})
    record = drawing_words.read_drawing(b"%PDF", 1)
    assert record["dim_pairs_reader"] == DIM_PAIRS_READER
    assert not drawing_words.section_views_stale(record)
    assert drawing_words.section_views_stale({k: v for k, v in record.items() if k != "dim_pairs_reader"})


# ---- 直すと取り消し（API） ----

def _member(floor_id, name, type_, w, d, hgt, x, y, z, **extra):
    return Member(id=uuid4(), floor_id=floor_id, name=name, type=type_, width=w, depth=d, height=hgt,
                  pos_x=x, pos_y=y, pos_z=z, offset_z=z, **extra)


async def _project(db, organization, user):
    from src.db.models import Drawing
    from src.services.watches.drawing_words import record_drawing

    project = Project(id=uuid4(), name="独立基礎の縦横", organization_id=organization.id, created_by=user.id)
    first = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(project)
    await db.commit()
    db.add(first)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="基礎伏図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=1, path="/nonexistent", content_sha256="abc",
                      page_roles=[{"page": 1, "role": "FLOOR_PLAN", "title": "基礎伏図", "floor_label": "1F"}])
    db.add(drawing)
    await db.commit()
    long_one = _member(first.id, "F2", "FND", 1.6, 1.6, 0.45, 0.0, 0.0, -0.675, properties={},
                       source_drawing_id=drawing.id, source_page=1,
                       source_bbox=[C - 0.017, C - 0.019, C + 0.017, C + 0.019])
    other = _member(first.id, "F1", "FND", 0.8, 0.8, 0.45, 8.5, 0.0, -0.675, properties={},
                    source_drawing_id=drawing.id, source_page=1,
                    source_bbox=[C + 0.085 - 0.017, C - 0.019, C + 0.085 + 0.017, C + 0.019])
    db.add_all([long_one, other])
    await db.commit()
    record = {**_records()["d1"], "unreadable": []}
    await record_drawing(db, project.id, drawing.id, "abc", record)
    await db.commit()
    return project, long_one.id


def _url(project, tail=""):
    return f"/api/projects/{project.id}/watch{tail}"


def _row(data):
    found = [row for row in data["suspicions"] if row["kind"] == KIND]
    return found[0] if found else None


async def _read(db, member_id):
    return (await db.execute(select(Member).where(Member.id == member_id)
                             .execution_options(populate_existing=True))).scalar_one()


async def test_fix_sets_the_dimension_line_sizes_and_undo_puts_them_back(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project, footing_id = await _project(async_db_session, test_organization, test_user)
    response = await client.get(_url(project), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    row = _row(response.json())
    assert row is not None and row["recommended"] == "fix" and row["fix"]["count"] == 1

    stale = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                              json={"key": row["key"], "fingerprint": "old"})
    assert stale.status_code == 409

    response = await client.post(_url(project, "/fixes"), cookies=auth_cookies,
                                 json={"key": row["key"], "fingerprint": row["fingerprint"]})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["fixed"]["count"] == 1 and _row(data) is None

    footing = await _read(async_db_session, footing_id)
    assert (footing.width, footing.depth, footing.height) == (0.8, 1.6, 0.45)
    assert (footing.pos_x, footing.pos_y) == (0.0, 0.0)
    review = footing.properties["input_review"]
    assert "縦横 800×1600mm は伏図の寸法線" in review["note"] and footing.is_confirmed is False
    # 直した値の印（取込の「採用の値が読みと合わない」を、照合の印で解けるようにする・第 107 回）
    assert review["watch_fixed_values"] == {"width": 0.8, "depth": 1.6}
    await async_db_session.refresh(project)
    assert project.calculation_stale_at is not None
    (record,) = project.settings[SETTING_FIXES]
    (entry,) = record["members"]
    assert entry["before_dims"] == {"width": 1.6, "depth": 1.6} and entry["after_dims"] == {"width": 0.8, "depth": 1.6}

    response = await client.post(_url(project, f"/fixes/{record['id']}/undo"), cookies=auth_cookies)
    assert response.status_code == 200, response.text
    assert _row(response.json()) is not None
    back = await _read(async_db_session, footing_id)
    assert (back.width, back.depth) == (1.6, 1.6) and not back.properties.get("input_review")
