"""意匠図の頁の仕分け（板 T-A1 の (1)・`reading/architectural.py` と頁の行き先の台帳）。

図面が意匠図かを図名の印から推し、意匠図の図名のある頁を構造図の役割（伏図・断面リスト・詳細図）の顔で数えず、
8 つの種類に分ける。構造図・構造図と意匠図の混ざった図面の台帳は変えない。数量の列は書き換えない。
"""
import pytest

from src.services.reading.architectural import KINDS, architectural_kind, document_kind, not_for_formwork
from src.services.reading.page_ledger import DESTINATIONS, page_ledger, summarize
from src.services.watches.pickup import pickup

# 岐阜の意匠図（128 頁）の図名から、種類ごとに 1〜2 つずつ（顧客の固有の名前は入れない）
ARCH_TITLES = [
    "表紙", "図面リスト(1)", "建築工事特記仕様書(1)", "仕上表(1)", "1階平面図", "立面図(1)", "断面図", "矩計(1)",
    "階段A詳細図", "外階段詳細図", "1階平面詳細図(1)", "R階平面詳細図(2)", "展開図(1)", "1階天井伏図", "外部建具表",
    "2階建具符号図", "部分詳細図(1)", "耐火リスト", "サインキープラン図(1)", "法令図(1)", "日影図(法定日影)", "仮設計画図",
]


@pytest.mark.parametrize("title, kind", [
    ("階段A詳細図", "stair_detail"), ("外階段詳細図", "stair_detail"),
    ("1階平面詳細図(1)", "plan_detail"), ("R階平面詳細図(2)", "plan_detail"),
    ("矩計(1)", "wall_section"), ("断面詳細図", "wall_section"),
    ("仕上表(3)", "finish_schedule"), ("内部仕上げ表", "finish_schedule"),
    ("展開図(2)", "interior_elevation"), ("図書館展開図", "interior_elevation"),
    ("立面図(1)", "elevation"),
    ("外部建具表", "fittings"), ("2階建具符号図", "fittings"), ("建具共通事項", "fittings"),
    ("1階平面図", "other"), ("断面図", "other"), ("部分詳細図(1)", "other"), ("表紙", "other"),
    ("１階　平面　詳細図", "plan_detail"),         # 全角・字間の空白は NFKC にして除いてから見る
])
def test_kind_from_title(title, kind):
    assert architectural_kind(title) == kind
    assert kind in KINDS


def test_no_title_has_no_kind():
    """図名の無い頁は種類を決めない（推測で埋めない）"""
    assert architectural_kind(None) is None and architectural_kind("  ") is None


def test_pages_that_do_not_carry_formwork():
    for title in ("表紙", "建築工事特記仕様書(1)", "敷地求積図", "1階天井伏図", "サイン詳細図(1)", "法令図(1)",
                  "日影図(法定日影)", "仮設計画図", "耐火リスト", "工事区分表"):
        assert not_for_formwork(title), title
    for title in ("1階平面図", "断面図", "部分詳細図(1)", "書架参考図(1)", "外構図"):
        assert not not_for_formwork(title), title     # 擁壁・書架架台基礎など型枠に効く物があり得る


def test_architectural_document_is_recognized_from_titles():
    kind = document_kind(ARCH_TITLES + [None, None])
    assert kind["kind"] == "architectural"
    assert kind["structural_pages"] == 0 and kind["architectural_pages"] >= 3


@pytest.mark.parametrize("titles", [
    ["基礎伏図"],                                                            # 1 頁の基礎伏図（小さな建物）
    ["基礎伏図", "2階伏図", "Y1通り軸組図", "大梁リスト", "柱リスト", "構造特記仕様書"],
    # 構造図と意匠図の混ざった 1 冊（意匠図の印 3・構造図の印 2）は意匠図にしない（今までの頁ごとの仕分けのまま）
    ["1階平面図", "立面図", "矩計図", "基礎伏図", "大梁リスト"],
    ["立面図", "1階天井伏図"],                                                # 印が少なすぎる
    [None, None, None],
])
def test_structural_or_mixed_documents_are_not_architectural(titles):
    assert document_kind(titles)["kind"] is None


def _arch_drawing(titles, page_roles=None):
    return ({"id": "a", "filename": "arch.pdf", "page_count": len(titles) + 1, "page_roles": page_roles},
            {"a": {"pages": {str(i): {"title": t} for i, t in enumerate(titles, start=1)},
                   "unreadable": [len(titles) + 1]}})


def test_ledger_sorts_architectural_pages_by_kind():
    drawing, records = _arch_drawing(ARCH_TITLES)
    by = {e["page"]: e for e in page_ledger([drawing], records, [])}
    for page, title in enumerate(ARCH_TITLES, start=1):
        row = by[page]
        assert row["role"] == "ARCHITECTURAL" and row["role_label"] == "意匠図"
        assert row["architectural_kind"] == architectural_kind(title)
        assert row["destination"] in DESTINATIONS and row["reason"]
        if not_for_formwork(title):
            assert row["destination"] == "not_for_members" and row["settled"], title
        else:
            assert row["destination"] == "architectural" and not row["settled"], title
    # 耐火リストは図名に「リスト」があっても断面リスト（部材を読む頁）にしない
    assert by[ARCH_TITLES.index("耐火リスト") + 1]["destination"] == "not_for_members"
    assert "腰壁・立上り" in by[ARCH_TITLES.index("矩計(1)") + 1]["reason"]
    # 文字の無い頁は今までどおり（図名が無いので種類を決めない）
    assert by[len(ARCH_TITLES) + 1]["destination"] == "no_text"
    assert "architectural_kind" not in by[len(ARCH_TITLES) + 1]


def test_saved_structural_role_does_not_win_on_an_architectural_drawing():
    """AI の頁の仕分けが意匠図の頁に構造図の役割（断面リスト・詳細図）を付けて保存していても、部材を読む頁にしない"""
    roles = [{"page": i, "role": "SCHEDULE" if t == "耐火リスト" else "DETAIL", "title": t}
             for i, t in enumerate(ARCH_TITLES, start=1)]
    drawing, records = _arch_drawing(ARCH_TITLES, roles)
    ledger = page_ledger([drawing], records, [])
    assert not [e for e in ledger if e["destination"] in ("members", "pending_reader")]


def test_page_with_imported_members_stays_a_member_page():
    """意匠図の図面でも、実際に部材を作った頁は部材を読んだ頁のまま数える（黙って行き先を変えない）"""
    roles = [{"page": i, "role": "FLOOR_PLAN" if i == 5 else "OTHER", "title": t} for i, t in enumerate(ARCH_TITLES, start=1)]
    drawing, records = _arch_drawing(ARCH_TITLES, roles)
    by = {e["page"]: e for e in page_ledger([drawing], records, [{"source_drawing_id": "a", "source_page": 5}])}
    assert by[5]["destination"] == "members" and by[5]["member_count"] == 1
    assert by[6]["destination"] == "architectural"


def test_summary_counts_architectural_kinds_and_pickup_says_it():
    drawing, records = _arch_drawing(ARCH_TITLES)
    counted = summarize(page_ledger([drawing], records, []))
    assert sum(counted["architectural"].values()) == len(ARCH_TITLES)
    assert counted["architectural"]["plan_detail"] == 2 and counted["architectural"]["fittings"] == 2
    assert counted["skipped"]["ARCHITECTURAL"] == len(ARCH_TITLES)
    _result, [check] = pickup([], [], [drawing], records, {})
    assert "意匠図 " in check["detail"] and "意匠図（読む段の準備中）" in check["detail"]


def test_structural_drawing_ledger_is_unchanged():
    """構造図の図面の意匠図の図名の頁（1 冊に 1 頁の平面詳細図）は、今までどおり role も行き先も変えない"""
    drawings = [{"id": "s", "filename": "s.pdf", "page_count": 4,
                 "page_roles": [{"page": 1, "role": "FLOOR_PLAN", "title": "基礎伏図"},
                                {"page": 2, "role": "SCHEDULE", "title": "大梁リスト"},
                                {"page": 3, "role": "OTHER", "title": "1階平面詳細図"},
                                {"page": 4, "role": "SECTION", "title": "Y1通り軸組図"}]}]
    rows = page_ledger(drawings, {}, [])
    assert [e["destination"] for e in rows] == ["members", "members", "architectural", "pending_reader"]
    assert [e["role"] for e in rows] == ["FLOOR_PLAN", "SCHEDULE", "OTHER", "SECTION"]
    assert not any(e.get("architectural_kind") for e in rows)
    assert summarize(rows)["architectural"] == {}
