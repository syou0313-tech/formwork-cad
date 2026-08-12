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
from src.services.breakdown_axes import ITEM_KEY_MAX_LEN
from src.services.unit_price_service import (
    CATALOG,
    LABOR_UNIT_PRICE_KEY,
    _HW_ITEMS,
    UnitPriceService,
)

# ITEM_KEY_MAX_LEN は breakdown_axes（＝models.UnitPrice.item_key の長さの正典）から読む。
# ここに数値を書き写すと、列を広げたときにテストだけ古い値を見張り続ける
# （実際 2026-08-03 に 64 → 128 へ広げた）。
# upsert_bulk はこれを超える key を保存しないため、
# カタログ側が先に超えていないことをここで止める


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

    def test_every_member_type_is_classified(self):
        """API で作れる全部材種別が「部位グループ / 特殊型枠 / OTHER 送り」のどれかに入る

        どれにも入らない型ができると、その型の部材は内訳書で
        `CORE:…:OTHER:{型}` を引くのにカタログへ行が出ず、
        **単価を登録する手段の無い赤**になる
        （2026-08-03 段階3 検証で OTH / OPN が実際にそうだった）。
        正典は src/api/members.py の MemberType（ここに無い型は API から作れない）。
        """
        from typing import get_args

        from src.api.members import MemberType
        from src.services.breakdown_axes import (
            MEMBER_TYPE_TO_PART_GROUP,
            OTHER_MEMBER_TYPES,
        )
        from src.services.special_formwork_service import SPECIAL_TYPES

        classified = (set(MEMBER_TYPE_TO_PART_GROUP) | set(SPECIAL_TYPES)
                      | set(OTHER_MEMBER_TYPES))
        unclassified = sorted(set(get_args(MemberType)) - classified)
        assert not unclassified, (
            "部位グループにも特殊型枠にも OTHER_MEMBER_TYPES にも入っていない部材種別が"
            f"あります（単価を登録する手段が無い赤になります）: {unclassified}")

    def test_every_core_key_the_breakdown_looks_up_is_registerable(self):
        """内訳書が引く CORE キーが、候補も含めて全部カタログに出ること（2026-08-03 段階3-1）

        内訳書は「部位別 → 部位を問わない既定」の順に引く。両方ともカタログに無いと、
        その行は金額 0 円のまま合計へ入り、警告を消す手段が存在しなくなる
        （打込み金物手間で実際に起きた片肺と同じ構造）。

        2026-08-03 段階3 是正: 部位グループを PART_GROUP_ORDER から取っていたため、
        **未知型が実際に作る `OTHER:{型}` を1つも見ていなかった**（OTH / OPN が素通り）。
        ここは API で作れる部材種別（members.MemberType）を part_group_for に通した
        実物の部位グループを回す。
        """
        from typing import get_args

        from src.api.members import MemberType
        from src.services.breakdown_axes import (
            FORMWORK_TYPE_LABELS,
            LOCATION_TYPE_LABELS,
            core_item_key_candidates,
            part_group_for,
            support_height_bands,
        )
        from src.services.special_formwork_service import SPECIAL_TYPES

        # 特殊型枠7種は内訳書の「特殊型枠」セクション（SPECIAL:{型}）で別掲するため
        # コア型枠のキーは作らない
        part_groups = sorted({part_group_for(t) for t in get_args(MemberType)
                              if t not in SPECIAL_TYPES})
        assert "OTHER:OTH" in part_groups and "OTHER:OPN" in part_groups, (
            "この検査が OTHER:{型} を1つも見ていない（回す部位グループの作り方が壊れている）")

        catalog_keys = {key for key, _, _ in CATALOG}
        # 階高区分（2026-08-03 段階3-2）を含めて回す。None＝階高未設定の階も
        # 内訳書に出るので、その候補（区分なしのキー）も登録できる必要がある
        bands = [None] + [code for code, _ in support_height_bands()]
        missing = []
        for ft in FORMWORK_TYPE_LABELS:
            for lt in LOCATION_TYPE_LABELS:
                for pg in part_groups:
                    for band in bands:
                        axes = {"formwork_type": ft, "location_type": lt,
                                "part_group": pg, "support_height_band": band}
                        for key in core_item_key_candidates(axes):
                            if key not in catalog_keys:
                                missing.append(key)
        assert not missing, (
            "内訳書が引くのに管理画面から登録できない CORE キーがあります"
            f"（{len(missing)} 件）: {sorted(set(missing))[:5]}")

    def test_support_height_band_rows_are_marked_provisional(self):
        """階高区分の行は「仮」と分かる名前で出る（2026-08-03 段階3-2）

        刻み（〜3.5m / 3.5〜4.5m / 4.5m〜）は檀社長ヒアリング G-4 が未回答で未確定。
        確定値のような顔で単価を入れさせると、後で刻みが変わったときに
        「入れた単価がどの前提のものだったか」が誰にも分からなくなる。
        """
        from src.services.breakdown_axes import support_height_bands

        band_codes = [code for code, _ in support_height_bands()]
        band_rows = [(key, label) for key, label, _ in CATALOG
                     if key.startswith("CORE:") and key.rsplit(":", 1)[-1] in band_codes]
        assert band_rows, "階高区分の行が1つもカタログに出ていない（単価を登録できない）"
        not_marked = [key for key, label in band_rows if "仮" not in label]
        assert not not_marked, (
            f"「仮」表示の無い階高区分の行があります: {not_marked[:5]}")

    def test_legacy_two_axis_keys_are_kept(self):
        """旧キー（CORE:{型枠種別}:{部位区分}）をカタログから消さない

        部位別を足したからといって旧キーを外すと、既に単価を登録している組織の
        値が引けなくなり、内訳書の金額が全部 0 円になる。
        """
        catalog_keys = {key for key, _, _ in CATALOG}
        for ft in ("NORMAL", "EXPOSED"):
            for lt in ("FOUNDATION", "ABOVE_GROUND", "EQUIPMENT_FOUNDATION"):
                assert f"CORE:{ft}:{lt}" in catalog_keys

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

        # 2026-08-03 段階4-2: 内訳書の入力元が「計算実行」から「保存値の読み取り」へ変わった
        monkeypatch.setattr(
            ibe_module.QuantityReadService, "read_project_quantities", fake_calc)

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


class TestLaborRatioIsRegisterable:
    """労務比率（2026-08-03 段階3-5）を管理画面の経路で入れられること

    HW の片肺（引くキーの行が管理画面に無く、警告を消す手段が存在しなかった）と
    同じ構造をここでも防ぐ。比率を入れる場所が無ければ、法定福利費は永久に
    「労務比率未設定」のまま出せない。
    """

    async def test_admin_list_has_a_labor_ratio_field(
        self, async_db_session, test_organization,
    ):
        """管理画面の一覧に labor_ratio の欄が出る（未登録は None＝既定値を持たない）"""
        items = await UnitPriceService.list_with_catalog(
            async_db_session, test_organization.id)
        assert items, "カタログが空"
        assert all("labor_ratio" in i for i in items), (
            "労務比率の欄が無く、管理画面から入力できない")
        assert all(i["labor_ratio"] is None for i in items), (
            "未登録なのに労務比率の既定値が入っている（誰も決めていない比率で金額が動く）")

    async def test_saved_ratio_is_readable_by_the_breakdown(
        self, async_db_session, test_organization,
    ):
        """画面に出た行を保存すると、内訳書が引く labor_ratio_map に載る"""
        admin_rows = await UnitPriceService.list_with_catalog(
            async_db_session, test_organization.id)
        row = next(r for r in admin_rows
                   if r["item_key"] == "CORE:NORMAL:ABOVE_GROUND")
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{**row, "price": 6800, "labor_ratio": 0.55}])

        ratios = await UnitPriceService.get_labor_ratio_map(
            async_db_session, test_organization.id)
        assert ratios.get("CORE:NORMAL:ABOVE_GROUND") == 0.55

    async def test_saving_without_the_field_keeps_the_ratio(
        self, async_db_session, test_organization,
    ):
        """labor_ratio を含まない保存は比率を消さない

        比率を知らない呼び出し（保守スクリプト・古いクライアント）が単価を
        保存するたびに入力済みの比率が消えると、法定福利費が黙って出なくなる。
        """
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{"item_key": "CORE:NORMAL:FOUNDATION", "price": 6000,
              "labor_ratio": 0.4}])
        # labor_ratio のキー自体を持たない保存
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{"item_key": "CORE:NORMAL:FOUNDATION", "price": 6100}])

        ratios = await UnitPriceService.get_labor_ratio_map(
            async_db_session, test_organization.id)
        assert ratios.get("CORE:NORMAL:FOUNDATION") == 0.4
        prices = await UnitPriceService.get_price_map(
            async_db_session, test_organization.id)
        assert prices.get("CORE:NORMAL:FOUNDATION") == 6100.0

    async def test_explicit_null_clears_the_ratio(
        self, async_db_session, test_organization,
    ):
        """None を明示して送れば未設定へ戻せる（入れ直せない値にしない）"""
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{"item_key": "CORE:EXPOSED:FOUNDATION", "price": 7000,
              "labor_ratio": 0.6}])
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{"item_key": "CORE:EXPOSED:FOUNDATION", "price": 7000,
              "labor_ratio": None}])

        ratios = await UnitPriceService.get_labor_ratio_map(
            async_db_session, test_organization.id)
        assert "CORE:EXPOSED:FOUNDATION" not in ratios


class TestLaborRatioApiValidation:
    """労務比率の入力を API 境界で検査する（2026-08-03 段階3-5）

    範囲外を **黙って丸めない**。「90%」のつもりの 90 を 1.0 に丸めると、
    入力ミスがそのまま「労務比率100%」という確定値になり、法定福利費に効く。
    """

    async def test_out_of_range_is_rejected(self, client, auth_cookies):
        for bad in (1.5, -0.1, 90):
            res = await client.put(
                "/api/admin/unit-prices",
                json={"items": [{"item_key": "CORE:NORMAL:ABOVE_GROUND",
                                 "price": 6800, "labor_ratio": bad}]},
                cookies=auth_cookies,
            )
            assert res.status_code == 400, f"労務比率 {bad} が通ってしまう"
            # エラー本文は統一フォーマット（core/error_handlers.http_exception_handler）。
            # detail 直読みではなく error.message を見る
            assert "労務比率" in res.json()["error"]["message"]

    async def test_in_range_is_saved(self, client, auth_cookies, test_user):
        res = await client.put(
            "/api/admin/unit-prices",
            json={"items": [{"item_key": "CORE:NORMAL:ABOVE_GROUND",
                             "price": 6800, "labor_ratio": 0.55}]},
            cookies=auth_cookies,
        )
        assert res.status_code == 200, res.text
        listed = await client.get("/api/admin/unit-prices", cookies=auth_cookies)
        row = next(i for i in listed.json()["items"]
                   if i["item_key"] == "CORE:NORMAL:ABOVE_GROUND")
        assert row["labor_ratio"] == 0.55


class TestProductivityIsRegisterable:
    """歩掛と労務単価（2026-08-12 G-3 訂正3）を管理画面の経路で入れられること

    HW の片肺（内訳書が引くキーの行が管理画面に無く、警告を消す手段が
    存在しなかった）と同じ構造をここでも防ぐ。歩掛と労務単価を入れる場所が
    無ければ、制度が基本とする算出式は永久に使えない。
    """

    def test_labor_unit_price_row_is_in_the_catalog(self):
        """労務単価の行が管理画面のカタログに **先頭で** 出る

        ここが空だと歩掛をいくら入れても労務費が 1 円も出ないため、
        最初に目に入る位置に置く（探しに行かないと見つからない位置にしない）。
        """
        assert CATALOG[0][0] == LABOR_UNIT_PRICE_KEY, (
            "労務単価の行がカタログの先頭に無い")
        assert CATALOG[0][2] == "人日", "労務単価の単位が人日でない"

    async def test_admin_list_has_a_productivity_field(
        self, async_db_session, test_organization,
    ):
        """管理画面の一覧に productivity の欄が出る（未登録は None＝既定値なし）"""
        items = await UnitPriceService.list_with_catalog(
            async_db_session, test_organization.id)
        assert all("productivity" in i for i in items), (
            "歩掛の欄が無く、管理画面から入力できない")
        assert all(i["productivity"] is None for i in items), (
            "未登録なのに歩掛の既定値が入っている（誰も決めていない人工数で金額が動く）")

    async def test_saved_productivity_is_readable_by_the_breakdown(
        self, async_db_session, test_organization,
    ):
        """画面に出た行を保存すると、内訳書が引く productivity_map に載る"""
        admin_rows = await UnitPriceService.list_with_catalog(
            async_db_session, test_organization.id)
        row = next(r for r in admin_rows
                   if r["item_key"] == "CORE:NORMAL:ABOVE_GROUND")
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{**row, "price": 6800, "productivity": 0.25}])

        productivities = await UnitPriceService.get_productivity_map(
            async_db_session, test_organization.id)
        assert productivities.get("CORE:NORMAL:ABOVE_GROUND") == 0.25

    async def test_labor_unit_price_is_readable(
        self, async_db_session, test_organization,
    ):
        """労務単価は単価マスタの1行として保存・取得できる（新テーブルを作らない）"""
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{"item_key": LABOR_UNIT_PRICE_KEY, "label": "労務単価",
              "unit": "人日", "price": 24000}])
        assert await UnitPriceService.get_labor_unit_price(
            async_db_session, test_organization.id) == 24000.0

    async def test_zero_labor_unit_price_counts_as_unset(
        self, async_db_session, test_organization,
    ):
        """0 円の労務単価は未設定として扱う

        0 を通すと人工数だけ出て労務費が 0 円になり、
        「労務費 0 円の工事」が紙の上で成立してしまう。
        """
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{"item_key": LABOR_UNIT_PRICE_KEY, "label": "労務単価",
              "unit": "人日", "price": 0}])
        assert await UnitPriceService.get_labor_unit_price(
            async_db_session, test_organization.id) is None

    async def test_saving_without_the_field_keeps_the_productivity(
        self, async_db_session, test_organization,
    ):
        """productivity を含まない保存は歩掛を消さない（労務比率と同じ作法）"""
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{"item_key": "CORE:NORMAL:FOUNDATION", "price": 6000,
              "productivity": 0.3}])
        await UnitPriceService.upsert_bulk(
            async_db_session, test_organization.id,
            [{"item_key": "CORE:NORMAL:FOUNDATION", "price": 6100}])

        productivities = await UnitPriceService.get_productivity_map(
            async_db_session, test_organization.id)
        assert productivities.get("CORE:NORMAL:FOUNDATION") == 0.3


class TestProductivityApiValidation:
    """歩掛の入力を API 境界で検査する（範囲外を黙って丸めない）"""

    async def test_out_of_range_is_rejected(self, client, auth_cookies):
        for bad in (-0.1, 25, 1000):
            res = await client.put(
                "/api/admin/unit-prices",
                json={"items": [{"item_key": "CORE:NORMAL:ABOVE_GROUND",
                                 "price": 6800, "productivity": bad}]},
                cookies=auth_cookies,
            )
            assert res.status_code == 400, f"歩掛 {bad} が通ってしまう"
            assert "歩掛" in res.json()["error"]["message"]

    async def test_in_range_is_saved(self, client, auth_cookies):
        res = await client.put(
            "/api/admin/unit-prices",
            json={"items": [{"item_key": "CORE:NORMAL:ABOVE_GROUND",
                             "price": 6800, "productivity": 0.25}]},
            cookies=auth_cookies,
        )
        assert res.status_code == 200, res.text
        listed = await client.get("/api/admin/unit-prices", cookies=auth_cookies)
        row = next(i for i in listed.json()["items"]
                   if i["item_key"] == "CORE:NORMAL:ABOVE_GROUND")
        assert row["productivity"] == 0.25
