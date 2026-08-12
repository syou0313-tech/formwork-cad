"""歩掛が「単価マスタに保存 → 内訳書の労務費」まで届くことの識別テスト

なぜ別ファイルか（2026-08-12 に実際に踏んだ事故の再発防止）:
    サービスの入口を差し替える単体テストは、**入口より手前の欠落**を検出できない。
    別途計上（G-2）では「settings を読むコードは書いたが summary の戻り値へ
    入れ忘れた」状態で単体テスト9件が全部緑のまま素通りした。

    歩掛も同じ形の事故を起こしうる:
      - unit_prices.productivity は保存できるのに、内訳書が読まない
      - 読んではいるが labor_fields へ渡していない
      - 労務単価（LABOR:標準）だけ別の経路で読み、画面と Excel が食い違う
    これを検出できるのは、DB に保存した単価マスタが内訳書の労務費になるところまで
    通す経路だけ。

このファイルが赤になる条件（実測で確認済み・下の各テストの docstring 参照）:
    - InternalBreakdownExportService.rows の productivity_map / labor_unit_price の
      読み取りを外す → 歩掛の行が労務比率の経路に落ちて労務費が変わる
    - UnitPriceService.get_productivity_map が productivity を返さない
      → man_days / labor_cost が None になる

固定する仕様:
    (1) 単価マスタに入れた歩掛と労務単価で「労務単価 × 歩掛 × 数量」が出る
    (2) 延べ人工（歩掛 × 数量）が行にも合計にも出る
    (3) 労務単価が未設定なら **労務費を出さない**（0 円で黙って通さない）
    (4) 歩掛を入れていない案件は従来どおり労務比率の式（既存案件の金額が動かない）
"""
import pytest
from uuid import uuid4

from src.db.models import Project, Floor, Member, UnitPrice
from src.services.estimation_service import EstimationService
from src.services.internal_breakdown_export_service import (
    InternalBreakdownExportService,
)
from src.services.unit_price_service import LABOR_UNIT_PRICE_KEY

# 壁 4.0m × 3.0m × 厚 0.2m を1枚だけ置いた案件を使う。
# 面積の実値は積算側の仕様（両面＋小口）で決まるので、テストは
# **数量そのもの**を rows() から読み、そこから期待値を組み立てる
# （面積を定数で書くと、積算の仕様変更でこのテストが偽陽性になる）
WALL_KEY_PREFIX = "CORE:"


async def _make_project(db_session, organization_id):
    project_id, floor_id = uuid4(), uuid4()
    db_session.add(Project(
        id=project_id, name="歩掛 読込テスト", organization_id=organization_id,
    ))
    db_session.add(Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0))
    db_session.add(Member(
        id=uuid4(), floor_id=floor_id, type="WAL", name="W1",
        pos_x=0.0, pos_y=0.0, pos_z=0.0,
        width=4.0, height=3.0, depth=0.2,
    ))
    await db_session.commit()
    # 内訳書は保存値の読み取り専用経路なので、先に積算して数量を保存する
    await EstimationService.calculate_project(db_session, project_id)
    return project_id


async def _put_prices(db_session, organization_id, rows):
    """単価マスタへ直接保存する（rows: [(item_key, price, ratio, productivity)]）"""
    for key, price, ratio, productivity in rows:
        db_session.add(UnitPrice(
            id=uuid4(), organization_id=organization_id, item_key=key,
            label=key, unit="m²", price=price,
            labor_ratio=ratio, productivity=productivity,
        ))
    await db_session.commit()


def _core_rows(result):
    for sec in result["sections"]:
        if sec["key"] == "core":
            return sec
    return None


async def _core_keys(db_session, project_id):
    """この案件のコア型枠の行が実際に引く単価キー（当たりキー候補の先頭）"""
    result = await InternalBreakdownExportService.rows(db_session, project_id)
    return [r["unit_price_key_expected"] for r in _core_rows(result)["rows"]]


@pytest.mark.asyncio
async def test_productivity_and_labor_unit_price_reach_the_breakdown(
    async_db_session, test_organization,
):
    """★本テストの主目的: 保存した歩掛と労務単価で労務費が出る

    内訳書が productivity_map / labor_unit_price を読まなくなると、
    行は労務比率の経路（この案件では比率未設定）に落ち、labor_cost が None に
    なってここが赤くなる。
    """
    project_id = await _make_project(async_db_session, test_organization.id)
    keys = await _core_keys(async_db_session, project_id)

    await _put_prices(async_db_session, test_organization.id, [
        (LABOR_UNIT_PRICE_KEY, 25000.0, None, None),   # 労務単価 25,000 円/人日
    ] + [(k, 6000.0, None, 0.25) for k in keys])       # 歩掛 0.25 人日/m²

    result = await InternalBreakdownExportService.rows(async_db_session, project_id)
    sec = _core_rows(result)
    assert sec is not None and sec["rows"], "コア型枠の行が出ていない"

    for row in sec["rows"]:
        qty = row["quantity"]
        assert row["productivity"] == 0.25, "歩掛が行に届いていない"
        # 延べ人工 = 歩掛 × 数量
        assert row["man_days"] == pytest.approx(qty * 0.25, rel=1e-6)
        # 労務費 = 労務単価 × 歩掛 × 数量（制度が基本とする式）
        assert row["labor_cost"] == pytest.approx(qty * 0.25 * 25000.0, rel=1e-6)
        assert row["labor_basis"] == "productivity"
        assert row["labor_unit_price_missing"] is False
        # 労務比率は使っていない（比率の欄に数字を出して二重の根拠を作らない）
        assert row["labor_ratio"] is None

    assert result["labor_unit_price"] == 25000.0
    assert result["man_days_total"] is not None
    assert result["labor_basis_counts"]["productivity"] == len(sec["rows"])
    # 労務費が出ているので法定福利費も出せる
    assert result["legal_welfare_blocked"] is False


@pytest.mark.asyncio
async def test_labor_unit_price_unset_blocks_the_amount_not_the_man_days(
    async_db_session, test_organization,
):
    """労務単価が未設定なら労務費は出さない。ただし延べ人工は出す

    金額を 0 円で通さないのは既存の作法どおり。
    人工数は数量と歩掛だけで決まり単価に左右されないので、
    「何人工か」は元請へ出せる状態を保つ（黙って全部消さない）。
    """
    project_id = await _make_project(async_db_session, test_organization.id)
    keys = await _core_keys(async_db_session, project_id)
    await _put_prices(async_db_session, test_organization.id,
                      [(k, 6000.0, None, 0.25) for k in keys])   # 労務単価を入れない

    result = await InternalBreakdownExportService.rows(async_db_session, project_id)
    for row in _core_rows(result)["rows"]:
        assert row["labor_cost"] is None, "労務単価が無いのに労務費が出ている"
        assert row["labor_unit_price_missing"] is True
        assert row["man_days"] is not None, "人工数まで消してしまっている"

    assert result["labor_unit_price"] is None
    assert result["labor_unit_price_missing_count"] == len(_core_rows(result)["rows"])
    # 直す場所を名指しする（件数だけでは利用者は直せない）
    assert "労務単価" in result["labor_unit_price_hint"]
    assert result["legal_welfare_blocked"] is True
    assert "労務単価" in result["legal_welfare_note"]


@pytest.mark.asyncio
async def test_productivity_wins_over_labor_ratio_and_says_so(
    async_db_session, test_organization,
):
    """歩掛と労務比率が両方入っていたら歩掛を採り、そのことを申告する

    制度が基本とする式が「単価 × 歩掛 × 作業量」であるため歩掛を採る。
    黙って一方を無視すると「比率を入れたのに金額が合わない」になる。
    """
    project_id = await _make_project(async_db_session, test_organization.id)
    keys = await _core_keys(async_db_session, project_id)
    await _put_prices(async_db_session, test_organization.id, [
        (LABOR_UNIT_PRICE_KEY, 20000.0, None, None),
    ] + [(k, 6000.0, 0.6, 0.2) for k in keys])   # 比率 0.6 と歩掛 0.2 の両方

    result = await InternalBreakdownExportService.rows(async_db_session, project_id)
    rows = _core_rows(result)["rows"]
    for row in rows:
        qty = row["quantity"]
        assert row["labor_basis"] == "productivity"
        assert row["labor_ratio_ignored"] is True
        # 比率式なら 数量 × 6000 × 0.6、歩掛式なら 数量 × 0.2 × 20000。
        # 後者になっていることを金額で確かめる（片方だけ実装しても通らない）
        assert row["labor_cost"] == pytest.approx(qty * 0.2 * 20000.0, rel=1e-6)
    assert result["labor_basis_counts"]["ratio_ignored"] == len(rows)


@pytest.mark.asyncio
async def test_without_productivity_the_legacy_ratio_path_is_untouched(
    async_db_session, test_organization,
):
    """歩掛を入れていない案件は従来どおり「金額 × 労務比率」

    既存案件の金額が 1 円も動かないことを固定する
    （歩掛の実装が既存の見積を書き換えてしまうと、過去の提出物と食い違う）。
    """
    project_id = await _make_project(async_db_session, test_organization.id)
    keys = await _core_keys(async_db_session, project_id)
    await _put_prices(async_db_session, test_organization.id,
                      [(k, 6000.0, 0.6, None) for k in keys])

    result = await InternalBreakdownExportService.rows(async_db_session, project_id)
    for row in _core_rows(result)["rows"]:
        qty = row["quantity"]
        assert row["labor_basis"] == "ratio"
        assert row["labor_cost"] == pytest.approx(qty * 6000.0 * 0.6, rel=1e-6)
        assert row["productivity"] is None
        assert row["man_days"] is None
    assert result["man_days_total"] is None
    assert result["labor_basis_counts"]["productivity"] == 0
    assert result["legal_welfare_blocked"] is False
