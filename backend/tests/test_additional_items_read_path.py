"""別途計上が「案件設定に保存 → 集計 → 内訳書の行」まで届くことの識別テスト

なぜ別ファイルか（実際に踏んだ事故の再発防止）:
    test_internal_breakdown_export.py の別途計上テストは、summary を直接組み立てて
    Excel 生成へ渡す（QuantityReadService を差し替える）。
    そのため **build_summary が settings を読んでも戻り値に入れ忘れている** 状態で
    全緑になる。2026-08-12 の実装で現にこれを踏み、実データで確認するまで
    9 件のテストが全部通っていた。

    「読み取りコードはあるが返していない」を検出できるのは、
    DB に保存した settings が内訳書の行になるところまで通す経路だけ。

このファイルが赤になる条件:
    estimation_service.build_summary の戻り値から "additional_items" を外すと、
    test_additional_items_reach_the_breakdown_through_the_db が
    「別途計上セクションが出ていない」で失敗する。

固定する仕様:
    (1) projects.settings に保存した別途計上が内訳書のセクションになる
    (2) 行に直接入れた単価・労務比率が使われる（単価マスタに無くても金額が出る）
    (3) 単価を入れていない行は「単価未設定」として数えられる（黙って 0 円にしない）
"""
import pytest
from uuid import uuid4

from src.db.models import Project, Floor, Member
from src.services.estimation_service import EstimationService
from src.services.internal_breakdown_export_service import (
    InternalBreakdownExportService,
)


async def _make_project(db_session, additional_items):
    """壁1枚と別途計上を持つ案件を作る（settings は DB へ実際に保存する）"""
    project_id, floor_id = uuid4(), uuid4()
    db_session.add(Project(
        id=project_id, name="別途計上 読込テスト",
        settings={"additional_items": additional_items},
    ))
    db_session.add(Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0))
    db_session.add(Member(
        id=uuid4(), floor_id=floor_id, type="WAL", name="W1",
        pos_x=0.0, pos_y=0.0, pos_z=0.0,
        width=4.0, height=3.0, depth=0.2,
    ))
    await db_session.commit()
    # 内訳書は保存値の読み取り専用経路なので、先に積算を実行して数量を保存する
    # （出力時に自動計算しないのは「いつ確定した数量か」を曖昧にしないため）
    await EstimationService.calculate_project(db_session, project_id)
    return project_id


def _section(result, key):
    for sec in result["sections"]:
        if sec["key"] == key:
            return sec
    return None


@pytest.mark.asyncio
async def test_additional_items_reach_the_breakdown_through_the_db(async_db_session):
    """★本テストの主目的: 保存した別途計上が内訳書の行として出る

    build_summary が settings を読んでも戻り値へ入れ忘れると、ここが赤くなる。
    summary を直接組み立てるテストでは、この事故を検出できない。
    """
    project_id = await _make_project(async_db_session, [
        {"name": "アンカーボルト取付", "spec": "M16", "quantity": 120,
         "unit": "ヶ所", "unit_price": 350, "labor_ratio": 0.8, "remark": "1〜3階分"},
    ])
    result = await InternalBreakdownExportService.rows(async_db_session, project_id)

    sec = _section(result, "additional")
    assert sec is not None, (
        "別途計上セクションが出ていない"
        "（build_summary の戻り値に additional_items が入っているか確認）")
    assert sec["title"] == "別途計上"
    assert len(sec["rows"]) == 1

    row = sec["rows"][0]
    assert row["name"] == "アンカーボルト取付"
    assert row["spec"] == "M16"
    assert row["quantity"] == 120
    assert row["unit"] == "ヶ所"
    assert row["remark"] == "1〜3階分"
    # 部材の積み上げでない行＝図面へ逆引きできないことを明示する
    assert row["traceable"] is False


@pytest.mark.asyncio
async def test_inline_price_and_ratio_are_used(async_db_session):
    """行に直接入れた単価・労務比率が使われる

    自由行は利用者がその場で名前を付けるので、単価マスタ（固定カタログ）に
    存在しない。行に直接入れられないと器として成立しない。
    """
    project_id = await _make_project(async_db_session, [
        {"name": "複雑形状割増", "quantity": 2, "unit": "式",
         "unit_price": 80000, "labor_ratio": 0.5},
    ])
    result = await InternalBreakdownExportService.rows(async_db_session, project_id)
    row = _section(result, "additional")["rows"][0]

    assert row["unit_price"] == 80000
    assert row["unit_price_missing"] is False
    assert row["labor_ratio"] == 0.5
    # うち労務費 = 数量 × 単価 × 労務比率 = 2 × 80000 × 0.5
    assert row["labor_cost"] == 80000.0
    assert row["labor_ratio_missing"] is False


@pytest.mark.asyncio
async def test_row_without_price_is_counted_as_missing(async_db_session):
    """単価を入れていない行は「単価未設定」として数える

    0 円で黙って合計に入れるのが、この製品が潰している沈黙そのもの。
    件数は他セクションと同じ関数（price_issue_note）を共有している。
    """
    project_id = await _make_project(async_db_session, [
        {"name": "インサート", "quantity": 10, "unit": "ヶ所"},
    ])
    result = await InternalBreakdownExportService.rows(async_db_session, project_id)
    sec = _section(result, "additional")

    assert sec["unit_price_missing_count"] == 1
    assert sec["rows"][0]["unit_price_missing"] is True
    assert sec["rows"][0]["unit_price_note"] == "単価未設定"


@pytest.mark.asyncio
async def test_no_settings_means_no_section(async_db_session):
    """別途計上が無ければセクションごと出ない＝既存案件の見え方は変わらない"""
    project_id = await _make_project(async_db_session, [])
    result = await InternalBreakdownExportService.rows(async_db_session, project_id)
    assert _section(result, "additional") is None


@pytest.mark.asyncio
async def test_safety_cost_note_is_returned_to_the_screen(async_db_session):
    """安全衛生経費の案内が画面にも返る（Excel と食い違わせない）

    率は Excel を開いた人がその場で入れる値なので画面では金額を出せない。
    それでも **行が Excel にあること** を画面が言わないと、
    「画面に無い＝この経費は無い」と読まれる。
    文言はサーバが1か所で持ち、Excel の備考と同じものを返す。
    """
    project_id = await _make_project(async_db_session, [])
    result = await InternalBreakdownExportService.rows(async_db_session, project_id)

    note = result.get("safety_cost_note", "")
    assert note, "安全衛生経費の案内が画面へ返っていない"
    # 率の意味（何を何で割った値か）と、積み上げたい場合の行き先を伝える
    assert "安全衛生経費" in note
    assert "別途計上" in note
