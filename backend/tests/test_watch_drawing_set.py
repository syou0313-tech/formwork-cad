"""図面のそろいの見張りと図面の文字の手がかり（計画の追記 9 の段 2）。顧客の図面を使わない合成の頁で確かめる。

- 意匠図が 1 頁も無い（構造図だけ）→ 疑い（描き方 14）。意匠図の図名があれば問題なし。図名が分からなければ比べない
- 部材も伏図も無い階 → 疑い。ほかの階の部材がその高さに届く階は疑いにしない
- 注記（「RFL=4FL+4,200」）にあるのに階も伏図も無い階 → 疑い
- 柱・梁があるのに断面リストの頁も符号の表も無い → 疑い
- 図面の文字の手がかり: 言葉の見分け（ELEVATION は EV でない・全角の ＥＶ は EV）・図名・注記。記録は中身の指紋が同じ間だけ使う
"""
from src.services.watches import thresholds_from
from src.services.watches.drawing_set import drawing_set, normalize_floor
from src.services.watches.drawing_words import CUES, WORDS_VERSION, current_records, cue_pages, page_record
from src.services.watches.floor_coverage import measure_levels


def words(*lines, title=None):
    """1 行ごとに 1 語の合成の頁（座標は頁に対する割合）。title は図枠の「図名」の欄"""
    out = [{"text": text, "bbox_2d": [0.05, 0.05 + i * 0.03, 0.4, 0.07 + i * 0.03]} for i, text in enumerate(lines)]
    if title:
        out += [{"text": "図名", "bbox_2d": [0.80, 0.95, 0.84, 0.97]}, {"text": title, "bbox_2d": [0.85, 0.95, 0.98, 0.97]}]
    return out


def roles(*entries):
    return [dict(page=i + 1, **entry) for i, entry in enumerate(entries)]


FLOORS = [{"id": "1F", "name": "1F", "elevation": 0.0}, {"id": "2F", "name": "2F", "elevation": 4.0},
          {"id": "RF", "name": "RF", "elevation": 8.0}]
MEMBERS = [dict(id=f"{f}-{t}", floor_id=f, type=t, width=1, depth=1, height=1, pos_x=0, pos_y=0, pos_z=0)
           for f in ("1F", "2F", "RF") for t in ("COL", "GIR")]
STRUCTURAL = [{"id": "d1", "filename": "構造図.pdf", "page_count": 4, "content_sha256": "aaa", "page_roles": roles(
    {"role": "FLOOR_PLAN", "title": "1階伏図", "floor_label": "1F"},
    {"role": "FLOOR_PLAN", "title": "2階伏図", "floor_label": "2F"},
    {"role": "FLOOR_PLAN", "title": "R階伏図", "floor_label": "RF"},
    {"role": "SCHEDULE", "title": "大梁リスト"})}]


def run(drawings=STRUCTURAL, floors=FLOORS, members=MEMBERS, records=None, unread=(), schedules=0, boxes=None):
    return drawing_set(drawings, floors, members, records or {}, list(unread), schedules, boxes)


def test_structural_drawings_only_raise_the_architectural_question():
    suspicions, checks = run()
    assert [s.key for s in suspicions] == ["drawing_set:architectural"]
    found = suspicions[0]
    assert found.convention == 14 and found.high_m2 is None and found.recommended == "add"
    assert {o.value for o in found.options} == {"add", "none", "separate"}
    assert {c["target"]: c["result"] for c in checks}["断面リスト"] == "ok"


def test_an_architectural_title_settles_it_and_unknown_titles_are_skipped():
    drawings = [dict(STRUCTURAL[0]), {"id": "d2", "filename": "意匠図.pdf", "page_count": 1, "content_sha256": "bbb",
                                      "page_roles": roles({"role": "DETAIL", "title": "3階平面詳細図"})}]
    suspicions, checks = run(drawings)
    assert suspicions == [] and {c["target"]: c["result"] for c in checks}["意匠図"] == "ok"
    untitled = [{"id": "d1", "filename": "x.pdf", "page_count": 2, "content_sha256": "a", "page_roles": None}]
    suspicions, checks = run(untitled, members=[])
    assert {c["target"]: c["result"] for c in checks}["意匠図"] == "skipped"


def test_no_drawings_means_nothing_to_compare():
    suspicions, checks = run(drawings=[])
    assert suspicions == [] and [c["result"] for c in checks] == ["skipped"]


def test_an_empty_floor_without_a_plan_is_found_unless_other_members_reach_it():
    floors = FLOORS + [{"id": "3F", "name": "3F", "elevation": 12.0}]
    suspicions, _ = run(floors=floors)
    assert "drawing_set:floor:3F" in [s.key for s in suspicions]
    # 下の階の柱の上端がその高さに届く（上の床板を下の階に入れた案件）なら、疑いにしない
    members = [dict(id="c", floor_id="RF", type="COL", width=0.6, depth=0.6, height=4.0, pos_x=0, pos_y=0, pos_z=2.0)]
    boxes, _ = measure_levels(members, floors, thresholds_from({}))
    suspicions, checks = run(floors=floors, boxes=boxes)
    assert "drawing_set:floor:3F" not in [s.key for s in suspicions]
    assert {c["target"]: c["result"] for c in checks}["3F"] == "ok"


def test_a_level_in_the_notes_without_floor_or_plan_is_found():
    records = {"d1": {"version": WORDS_VERSION, "sha256": "aaa", "pages": {
        "3": {"levels": {"2F": "2FL=1FL+4,000", "PHF": "PHFL=RFL+3,500"}}}}}
    suspicions, _ = run(records=records)
    noted = [s for s in suspicions if s.key.startswith("drawing_set:noted:")]
    assert [s.key for s in noted] == ["drawing_set:noted:PHF"] and "PHFL=RFL+3,500" in noted[0].evidence


def test_frames_without_schedule_pages_or_read_symbols_are_found():
    drawings = [dict(STRUCTURAL[0], page_roles=STRUCTURAL[0]["page_roles"][:3])]
    suspicions, _ = run(drawings)
    assert "drawing_set:schedule" in [s.key for s in suspicions]
    suspicions, _ = run(drawings, schedules=12)
    assert "drawing_set:schedule" not in [s.key for s in suspicions]


def test_floor_names_are_normalized():
    assert {normalize_floor(v) for v in ("2階", "2F", "２Ｆ", "2FL")} == {"2F"}
    assert {normalize_floor(v) for v in ("R階", "屋上", "RF", "RFL")} == {"RF"}
    assert normalize_floor("基礎") == "基礎"


def test_cue_words_titles_and_level_notes_are_read_from_the_page_text():
    record = page_record(words("階段・EVホール", "パラペット H=600", "設備基礎（別紙）", "ELEVATION", "2FL=1FL+4,000",
                               "フラットデッキ", "ピットワーク", "化粧打放し", "箱抜き", "構造スリット", title="2階伏図"))
    assert set(record["cues"]) == {"stairs", "elevator", "parapet", "equipment_base", "deck", "insulation_form",
                                   "decorative", "box_out", "slit"}
    assert record["title"] == "2階伏図" and record["levels"] == {"2F": "2FL=1FL+4,000"}
    assert page_record(words("ELEVATION")) == {}            # 英字に挟まれた EV は見ない
    assert page_record(words("ＥＶ　ピット"))["cues"] == ["elevator"]   # 全角は NFKC でそろえる
    assert page_record(words("打放し"))["cues"] == ["exposed"]
    assert page_record([]) is None                          # 文字の層の無い頁
    assert {cue.key for cue in CUES} >= {"stairs", "parapet", "upstand", "elevator", "equipment_base"}


def test_records_are_used_only_while_the_drawing_content_is_the_same():
    drawings = [{"id": "d1", "filename": "a.pdf", "content_sha256": "new"}, {"id": "d2", "filename": "b.pdf",
                                                                              "content_sha256": "b"}]
    settings = {"drawing_words": {
        "d1": {"version": WORDS_VERSION, "sha256": "old", "pages": {"1": {"cues": ["stairs"]}}},
        "d2": {"version": WORDS_VERSION, "sha256": "b", "pages": {"2": {"cues": ["stairs", "parapet"]}}},
        "gone": {"version": WORDS_VERSION, "sha256": "x", "pages": {}}}}
    current, unread, failed = current_records(drawings, settings)
    assert list(current) == ["d2"] and [d["id"] for d in unread] == ["d1"] and failed == []
    assert cue_pages(current, drawings) == {"stairs": [("b.pdf", 2)], "parapet": [("b.pdf", 2)]}


def test_plan_titles_in_the_f_form_count_and_noted_levels_reached_by_members_are_fine():
    """「RF伏図」「2F梁伏図」も伏図の階に数える。注記の階の高さにほかの階の部材が届けば、階が無くても疑いにしない"""
    floors = [{"id": "1F", "name": "1F", "elevation": 0.0}, {"id": "4F", "name": "4F", "elevation": 12.0}]
    members = [dict(id="c", floor_id="4F", type="COL", width=0.6, depth=0.6, height=4.2, pos_x=0, pos_y=0, pos_z=2.1),
               dict(id="g", floor_id="1F", type="GIR", width=1, depth=1, height=1, pos_x=0, pos_y=0, pos_z=0)]
    records = {"d1": {"version": WORDS_VERSION, "sha256": "aaa", "pages": {
        "3": {"title": "RF伏図", "levels": {"RF": "RFL=4FL+4,200"}},
        "4": {"levels": {"4F": "4FL=1FL+12,000", "PHF": "PHFL=RFL+3,000"}}}}}
    drawings = [dict(STRUCTURAL[0], page_roles=STRUCTURAL[0]["page_roles"][3:])]
    boxes, _ = measure_levels(members, floors, thresholds_from({}))
    suspicions, checks = run(drawings, floors=floors, members=members, records=records, schedules=1, boxes=boxes)
    keys = [s.key for s in suspicions]
    assert "drawing_set:noted:RF" not in keys            # 「RF伏図」がある
    assert "drawing_set:noted:PHF" in keys               # PHF の高さ（19.2m）に届く部材は無い（4F の柱は 16.2m まで）
    assert "drawing_set:floor:4F" not in keys


def test_noted_level_is_settled_when_members_reach_its_height():
    floors = [{"id": "1F", "name": "1F", "elevation": 0.0}, {"id": "4F", "name": "4F", "elevation": 12.0}]
    members = [dict(id="c", floor_id="4F", type="COL", width=0.6, depth=0.6, height=4.2, pos_x=0, pos_y=0, pos_z=2.1)]
    records = {"d1": {"version": WORDS_VERSION, "sha256": "aaa", "pages": {
        "4": {"levels": {"4F": "4FL=1FL+12,000", "RF": "RFL=4FL+4,200"}}}}}
    drawings = [dict(STRUCTURAL[0], page_roles=[])]
    boxes, _ = measure_levels(members, floors, thresholds_from({}))
    suspicions, checks = run(drawings, floors=floors, members=members, records=records, schedules=1, boxes=boxes)
    assert "drawing_set:noted:RF" not in [s.key for s in suspicions]
    assert any(c["target"] == "注記の RF" and c["result"] == "ok" for c in checks)


def test_architectural_check_waits_for_unread_untitled_drawings_and_its_answer_does_not_go_stale():
    unread = [{"id": "d2", "filename": "意匠図.pdf", "page_count": 3, "content_sha256": "b", "page_roles": None}]
    suspicions, checks = run(STRUCTURAL + unread, unread=unread)
    assert "drawing_set:architectural" not in [s.key for s in suspicions]
    assert {c["target"]: c["result"] for c in checks}["意匠図"] == "skipped"
    first, _ = run()
    more = [dict(STRUCTURAL[0], page_roles=STRUCTURAL[0]["page_roles"] + [{"page": 5, "role": "SECTION", "title": "軸組図"}])]
    second, _ = run(more)
    fp = {s.key: s.fingerprint for s in first}
    assert fp["drawing_set:architectural"] == {s.key: s.fingerprint for s in second}["drawing_set:architectural"]


def test_words_are_read_from_a_real_pdf_once_and_pages_without_text_are_unreadable(tmp_path):
    """本物の PDF（試験の中で作る・英数字だけ）で、全頁を 1 回で読む。文字の無い頁は「読めない頁」"""
    from reportlab.pdfgen import canvas

    from src.services.watches.drawing_words import read_drawing

    path = tmp_path / "set.pdf"
    pdf = canvas.Canvas(str(path), pagesize=(842, 595))
    pdf.drawString(60, 500, "EV PIT")
    pdf.drawString(60, 480, "2FL=1FL+4,000")
    pdf.showPage()
    pdf.showPage()   # 文字の無い頁
    pdf.save()
    record = read_drawing(path.read_bytes(), 2)
    assert record["pages"]["1"]["cues"] == ["elevator"]
    assert record["pages"]["1"]["levels"] == {"2F": "2FL=1FL+4,000"}
    assert record["unreadable"] == [2]


def test_a_failed_text_read_is_a_drawing_error_not_unreadable_pages(monkeypatch):
    import subprocess

    from src.services.watches import drawing_words

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1)

    monkeypatch.setattr(subprocess, "run", timeout)
    import pytest
    with pytest.raises(ValueError, match="図面の文字を読めませんでした"):
        drawing_words.document_words(b"%PDF-1.4 fake", 3)
    assert drawing_words.document_words(b"not a pdf", 3) == {}


# ---------------------------------------------------------------------------- 図面に有る階が案件に無い（2026-11-14）
# 岐阜: 「R階伏図・PHR階伏図」の頁の塔屋（PHR）は、取込が図名の最初の階（RF）だけを取り込み、黙って落ちた。わざと抜く:
# 図名に階が 2 つ・頁の中の小さな図の題だけ・取込の記録の飛ばした階の 3 つの書き方で、案件に無い階を聞く
from src.services.watches.drawing_set import drawing_floors, floor_key  # noqa: E402

PH_PAGE = {"title": "R階伏図・PHR階伏図", "plan_extras": 1,
           "level_offsets": [{"datum": "RF", "offset_m": 4.0, "text": "スラブ天端レベルは、RFL+4,000"}]}


def _records(**pages):
    return {"d1": {"version": WORDS_VERSION, "sha256": "aaa", "pages": pages}}


def test_a_second_floor_in_the_plan_title_that_the_project_lacks_is_asked_with_its_level_note():
    suspicions, checks = run(records=_records(**{"3": PH_PAGE}), schedules=1)
    found = [s for s in suspicions if s.key.startswith("drawing_set:drawing_floor:")]
    assert [s.key for s in found] == ["drawing_set:drawing_floor:PH"]
    assert found[0].handling == "ask" and found[0].low_m2 is None and found[0].high_m2 is None   # 量は不明
    assert "R階伏図・PHR階伏図" in found[0].evidence and "RFL+4,000" in found[0].evidence and "+4.00m" in found[0].evidence
    assert [o.value for o in found[0].options] == ["add", "none", "separate"] and found[0].recommended == "add"
    # 注記の階（1b）と二重に聞かない
    records = _records(**{"3": dict(PH_PAGE, levels={"PHR": "PHRFL=RFL+4,000"})})
    suspicions, _ = run(records=records, schedules=1)
    assert [s.key for s in suspicions if "PH" in s.key] == ["drawing_set:drawing_floor:PH"]


def test_a_small_plan_title_inside_the_page_alone_is_enough_and_the_project_floor_settles_it():
    page = {"title": "R階伏図", "plan_extras": 1, "sub_plans": [{"title": "PHR階伏図", "floors": ["PHRF"]}]}
    suspicions, _ = run(records=_records(**{"3": page}), schedules=1)
    assert "drawing_set:drawing_floor:PH" in [s.key for s in suspicions]
    # 案件に塔屋の階があれば聞かない（PHRF・PHR・PH・塔屋 は同じ階）
    for name in ("PH", "PHR", "PHRF", "塔屋"):
        floors = FLOORS + [{"id": "PH", "name": name, "elevation": 12.0}]
        suspicions, _ = run(floors=floors, records=_records(**{"3": page}), schedules=1)
        assert "drawing_set:drawing_floor:PH" not in [s.key for s in suspicions], name
    assert {floor_key(v) for v in ("PHRF", "PHR", "PH", "PHF", "塔屋", "PHR階")} == {"PH"}


def test_floor_names_in_kanji_match_the_spelling_in_the_plan_titles():
    """案件の階の名前「基礎階」「ピット階」「地下1階」「塔屋1階」を、図名の「基礎」「ピット」「B1階」「PH1階」と同じ階にする
    （2026-11-14 レビュー。そろえないと、案件に有る階を「図面に有る階が案件に無い」と聞く）。番号の違う階は分ける"""
    from src.services.drawing_text_reading import title_floors

    pairs = (("基礎階", "基礎伏図"), ("ピット階", "ピット階伏図"), ("地下1階", "B1階伏図"), ("B1", "B1階伏図"),
             ("塔屋1階", "PH1階伏図"), ("PH1F", "PH1階伏図"), ("基礎", "基礎伏図"), ("1F", "1階伏図"))
    for name, title in pairs:
        assert floor_key(name) == floor_key(title_floors(title)[0]), (name, title)
    assert len({floor_key(v) for v in ("B1F", "B2F", "PH1", "PH2", "PH", "1F")}) == 6
    floors = FLOORS + [{"id": "FD", "name": "基礎階", "elevation": -1.0}]
    page = {"title": "基礎伏図", "plan_extras": 1}
    suspicions, _ = run(floors=floors, records=_records(**{"3": page}), schedules=1)
    assert not [s for s in suspicions if s.key.startswith("drawing_set:drawing_floor:")]


def test_a_small_plan_title_that_is_part_of_the_page_title_text_is_still_its_own_floor():
    """図名「PHR階伏図」の頁の中の「R階伏図」・図名「12階伏図」の頁の中の「2階伏図」は、図名の文字の一部と同じでも別の階の
    小さな図（2026-11-14 レビュー。前は図名に含まれる文字だと飛ばしていた）。図名と同じ題・図名の階の題は数えない"""
    record = page_record(words("R階伏図", title="PHR階伏図"))
    assert record["sub_plans"] == [{"title": "R階伏図", "floors": ["RF"]}]
    record = page_record(words("2階伏図", title="12階伏図"))
    assert record["sub_plans"] == [{"title": "2階伏図", "floors": ["2F"]}]
    for title in ("R階伏図・PHR階伏図", "PHR階伏図"):
        assert "sub_plans" not in page_record(words("PHR階伏図", title=title)), title


def test_an_import_record_that_skipped_the_second_floor_is_asked_even_without_words():
    discards = [{"floor_id": "RF", "drawing_id": "d1", "page": 3, "skipped_floors": ["PHRF"]}]
    suspicions, _ = drawing_set(STRUCTURAL, FLOORS, MEMBERS, {}, [], 1, None, 0.5, discards)
    found = [s for s in suspicions if s.key == "drawing_set:drawing_floor:PH"]
    assert found and "取込の記録" in found[0].evidence and "3 頁" in found[0].evidence


def test_members_reaching_the_noted_height_settle_the_drawing_floor():
    # RF（8.0m）から +4.0m の高さ 12.0m に、ほかの階の部材（RF に入れた塔屋の壁）が届けば聞かない
    wall = dict(id="w", floor_id="RF", type="WAL", width=3.0, depth=0.2, height=4.0, pos_x=0, pos_y=0, pos_z=2.0)
    boxes, _ = measure_levels(MEMBERS + [wall], FLOORS, thresholds_from({}))
    suspicions, checks = run(records=_records(**{"3": PH_PAGE}), schedules=1, boxes=boxes)
    assert "drawing_set:drawing_floor:PH" not in [s.key for s in suspicions]
    assert any(c["target"] == "図面の PHRF" and c["result"] == "ok" for c in checks)


def test_several_drawing_floors_the_project_lacks_are_asked_as_one_question_before_any_import():
    """取込の前の案件（部材 0・公開環境の写しで 1 案件に 12 件並んだ・2026-11-14）。図面に有る階が案件に 2 つ以上無い時は、
    1 つの問いにまとめる。階ごとの確かめた項目は残す。部材のある案件は階ごとに聞く（下）。階が 1 つの時の鍵・題は前と同じ"""
    pages = {str(n): {"title": f"{n}階伏図", "plan_extras": 1} for n in range(4, 12)}
    pages["12"] = {"title": "R階伏図・PHR階伏図", "plan_extras": 1}
    per_floor, _ = run(records=_records(**pages), schedules=1)   # 部材のある案件は階ごと（答えが外れない）
    assert len([s for s in per_floor if s.key.startswith("drawing_set:drawing_floor:")]) == 9
    suspicions, checks = run(records=_records(**pages), schedules=1, members=[])
    found = [s for s in suspicions if s.key.startswith("drawing_set:drawing_floor:")]
    assert len(found) == 1
    question = found[0]
    labels = ["4F", "5F", "6F", "7F", "8F", "9F", "10F", "11F", "PHRF"]   # 建物の下から上の順
    assert question.location["floors"] == labels
    assert question.title == "図面に有る 9 の階（4F・5F・6F・7F・8F・9F ほか 3）が案件にありません"
    assert question.key == "drawing_set:drawing_floor:" + "+".join(["4F", "5F", "6F", "7F", "8F", "9F", "10F", "11F", "PH"])
    assert [o.value for o in question.options] == ["add", "none", "separate"] and question.recommended == "add"
    assert "・".join(labels) + "は型枠の対象外" == question.options[1].condition
    assert sum(1 for c in checks if c["target"].startswith("図面の ") and c["result"] == "suspect") == 9


def test_floors_in_titles_that_the_project_has_are_not_asked_and_old_records_are_reported():
    pages = {"1": {"title": "1階伏図", "plan_extras": 1}, "2": {"title": "2階伏図"},   # 2 頁は前の版の記録
             "3": {"title": "R階伏図", "plan_extras": 1}}
    suspicions, checks = run(records=_records(**pages), schedules=1)
    assert not [s for s in suspicions if s.key.startswith("drawing_set:drawing_floor:")]
    assert any(c["target"] == "頁の中の小さな図の題" and c["result"] == "skipped" for c in checks)
    assert set(drawing_floors(STRUCTURAL, _records(**pages), None)) == {"1F", "2F", "RF"}


def test_the_page_record_keeps_title_floors_level_offsets_symbols_and_callouts():
    page = words("1.スラブ天端レベルは、RFL+4,000とする。", "W18", "W18", "片持梁:cb50A", title="R階伏図・PHR階伏図")
    record = page_record(page)
    assert record["title_floors"] == ["RF", "PHRF"] and record["plan_extras"] == 1
    assert record["level_offsets"][0]["datum"] == "RF" and record["level_offsets"][0]["offset_m"] == 4.0
    assert record["symbols"] == {"W18": 2} and record["callouts"] == [{"symbol": "cb50A", "text": "片持梁:cb50A"}]
    # 伏図でない頁は符号を残さない
    other = page_record(words("W18", title="大梁リスト"))
    assert "symbols" not in other and "plan_extras" not in other
