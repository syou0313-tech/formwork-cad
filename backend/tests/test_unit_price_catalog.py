"""単価カタログ（管理画面から登録できる項目の一覧）の回帰

守る仕様:
    内訳書が単価を引く item_key は、必ず管理画面に「単価を入れる行」として出る。
    これが崩れると、その行は金額 0 円のまま小計・総合計へ入り、
    「単価未設定」の警告だけが立って **消す手段が存在しない** 状態になる。

なぜ足したか（2026-08-01 段階1・実害）:
    打込み金物手間は internal_breakdown_export_service.py:558 で HW:{型} を引くのに、
    CATALOG には HW 行が1つも無かった（実測 18 件中 0 件）。
    管理画面 GET /api/admin/unit-prices は list_with_catalog を返すため行が出ず、
    登録できない → 赤が永久に消えない、という片肺だった。

    「カタログ外は警告しない」で消す道は取っていない。金額 0 円で合計に入る事実は
    変わらないため、それは取りこぼしを見えなくするだけになる。

このファイルの識別力（実測して書いている。書きっぱなしにしない）:
    unit_price_service.py の CATALOG から HW 行を落とすと 6 件が赤になる。
    最初に書いた版では 2 件しか赤にならなかった。原因は
    test_warning_clears_after_registration が upsert_bulk へ item_key を直接渡していたこと。
    upsert_bulk はカタログ外の key も受け付けるため、**管理画面に行が無くても通ってしまい**
    「登録できる」を確かめたことになっていなかった。
    人が触れるのは画面に描かれた行だけなので、list_with_catalog から拾う形に直した。
"""
from uuid import uuid4

import pytest

from src.db.models import Project
from src.services.internal_breakdown_export_service import (
    InternalBreakdownExportService,
    MISSING_PRICE_NOTE,
)
from src.services.unit_price_service import CATALOG, _HW_ITEMS, UnitPriceService

# item_key の DB 上の長さ（models.UnitPrice.item_key = String(64)）。
# upsert_bulk はこれを超える key を **黙って捨てる**（continue）ため、
# カタログ側が先に超えていないことをここで止める
ITEM_KEY_MAX_LEN = 64


class TestCatalogShape:
    """カタログ自体の壊れ（DB 不要）"""

    def test_keys_are_unique(self):
        """同じ item_key が2行あると、管理画面で片方の入力が消える"""
        keys = [key for key, _, _ in CATALOG]
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        assert not dupes, f"item_key が重複しています: {dupes}"

    def test_keys_fit_the_column(self):
        """item_key が upsert_bulk の長さ制限に収まること

        超えると保存要求が例外にもならず黙って捨てられ、
        「保存しました（N 件）」と出たのに値が入っていない状態になる。
        """
        too_long = [key for key, _, _ in CATALOG if len(key) > ITEM_KEY_MAX_LEN]
        assert not too_long, (
            f"item_key が {ITEM_KEY_MAX_LEN} 文字を超えています（保存が黙って捨てられる）: {too_long}"
        )

    def test_every_hardware_type_has_a_catalog_row(self):
        """打込み金物手間の全型に、単位「箇所」の行があること

        入力欄（frontend/src/components/properties/EmbeddedHardwareSection.tsx の
        HARDWARE_TYPES）に型を足してここへ足し忘れると、その型だけ
        「登録手段の無い赤」に戻る。
        """
        rows = {key: (label, unit) for key, label, unit in CATALOG}
        for name in _HW_ITEMS:
            key = f"HW:{name}"
            assert key in rows, f"{key} がカタログに無く、管理画面から単価を登録できません"
            assert rows[key][1] == "箇所", f"{key} の単位が「箇所」でない: {rows[key][1]}"


class TestEmbeddedHardwareIsRegisterable:
    """「管理画面から登録して赤を消せる」を、実際の経路で通して確かめる

    カタログ定数を読むだけの検査だと、経路のどこかが切れていても気づけない。
    ここは list_with_catalog（管理画面 GET が呼ぶ関数）→ upsert_bulk（PUT が呼ぶ関数）
    → get_price_map（内訳書が呼ぶ関数）→ 内訳書の行、まで実物で繋ぐ。
    """

    async def test_hardware_rows_appear_in_admin_list(
        self, async_db_session, test_organization,
    ):
        """管理画面の一覧に打込み金物手間の行が出ること（＝入力欄が存在する）"""
        items = await UnitPriceService.list_with_catalog(
            async_db_session, test_organization.id)
        hw = {i["item_key"] for i in items if i["item_key"].startswith("HW:")}
        assert hw == {f"HW:{n}" for n in _HW_ITEMS}, (
            "管理画面の一覧に打込み金物手間の行が出ていません（登録手段が無い）"
        )

    async def test_registered_price_is_readable_by_the_breakdown(
        self, async_db_session, test_organization,
    ):
        """管理画面で保存した単価が、内訳書が引く price_map に載ること"""
        saved = await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{"item_key": "HW:タラップ", "price": 3500}],
        )
        assert saved == 1
        price_map = await UnitPriceService.get_price_map(
            async_db_session, test_organization.id)
        assert price_map.get("HW:タラップ") == 3500.0

    @pytest.mark.parametrize("hardware_type", _HW_ITEMS)
    async def test_warning_clears_after_registration(
        self, async_db_session, test_organization, test_user, monkeypatch, hardware_type,
    ):
        """登録前は「単価未設定」、登録後は警告が消えること（全型）

        この製品の絶対原則（推測で金額を動かさない）側の確認も兼ねる:
        登録するまでは黙って 0 円にせず、必ず未設定として申告する。
        """
        from src.services import internal_breakdown_export_service as ibe_module

        project = Project(id=uuid4(), organization_id=test_organization.id,
                          name="単価カタログ回帰", created_by=test_user.id)
        async_db_session.add(project)
        await async_db_session.commit()

        async def fake_calc(db, project_id):
            return {
                "results": [],
                "summary": {
                    "by_type": {}, "by_classification": [], "special_formwork": [],
                    "auxiliary_items": [],
                    "embedded_hardware": [
                        {"type": hardware_type, "quantity": 2, "unit": "箇所"}],
                    "total_formwork": 0, "total_concrete": 0,
                },
            }

        monkeypatch.setattr(ibe_module.EstimationService, "calculate_project", fake_calc)

        def hardware_row(data):
            section = next(s for s in data["sections"] if s["key"] == "hardware")
            return section["rows"][0]

        before = hardware_row(await InternalBreakdownExportService.rows(
            async_db_session, project.id))
        assert before["unit_price_missing"] is True
        assert before["unit_price_note"] == MISSING_PRICE_NOTE

        # 人が単価を入れられるのは「管理画面に出た行」だけ。
        # ここで upsert_bulk へ直接 item_key を渡すと、画面に行が無くても通ってしまい
        # 「登録できる」を確かめたことにならない（カタログから HW を外しても緑のままになる）。
        # 実際に画面が描く一覧（list_with_catalog）から行を拾って、それを保存する。
        admin_rows = await UnitPriceService.list_with_catalog(
            async_db_session, test_organization.id)
        row = next((r for r in admin_rows if r["item_key"] == f"HW:{hardware_type}"), None)
        assert row is not None, (
            f"管理画面に HW:{hardware_type} の行が無く、人が単価を入力できません"
            "（＝この赤は消せない）"
        )
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{**row, "price": 3500}],
        )

        after = hardware_row(await InternalBreakdownExportService.rows(
            async_db_session, project.id))
        assert after["unit_price"] == 3500.0
        assert after["unit_price_missing"] is False, (
            f"{hardware_type} は単価を登録しても「単価未設定」が消えません"
        )
        assert after["unit_price_note"] is None
