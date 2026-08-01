"""単価マスタサービス（2026-07-28 フェーズ1-5）

内訳書の単価列を自動で埋める組織別マスタの読み書き。
item_key 体系: CORE:{仕上げ}:{部位} / SPECIAL:{型} / AUX:{名称} / HW:{名称}
"""
import logging
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import UnitPrice
from src.services.special_formwork_service import SPECIAL_LABELS, SPECIAL_TYPES

logger = logging.getLogger(__name__)

# 既定カタログ: 管理画面に最初から並べる行（価格は未設定＝内訳書は手入力のまま）。
# 檀社長の単価表ヒアリング（G-4）後に体系ごと拡張する
_CORE_FT = [("NORMAL", "普通型枠"), ("EXPOSED", "打放型枠")]
_CORE_LT = [("FOUNDATION", "基礎部"), ("ABOVE_GROUND", "地上部"),
            ("EQUIPMENT_FOUNDATION", "設備基礎")]
_AUX_ITEMS = [("運搬費", "m²"), ("躯体補修費", "m²"),
              ("打継目地棒", "m"), ("誘発目地棒", "m"), ("止水板", "m")]

# 打込み金物手間（2026-08-01 段階1 で追加）。
# 欠けていたことによる実害: 内訳書は HW:{型} で単価を引き（
# internal_breakdown_export_service.py:558）、引けないと「単価未設定」の赤が立つ。
# ところがカタログに HW 行が無いため管理画面（GET /api/admin/unit-prices →
# list_with_catalog）にも行が出ず、**単価を登録する手段が存在しなかった**。
# 結果、金物手間の行は金額 0 円のまま合計に入り続け、その警告は永久に消せなかった。
#
# 「カタログ外だから警告しない」で消す道は取らない。金額 0 円で合計に入る事実は
# 変わらず、警告を消せば取りこぼしが見えなくなるだけ（＝この製品が潰してきた沈黙そのもの）。
# 直し方は「登録できるようにする」の一択。
#
# 型の一覧は入力欄 frontend/src/components/properties/EmbeddedHardwareSection.tsx の
# HARDWARE_TYPES と対で、単位は「箇所」。⚠ 入力欄に型を足したらここにも足すこと
# （足し忘れると、その型だけ再び登録手段の無い赤になる）。
_HW_ITEMS = ["タラップ", "マンホール", "床下点検口", "人通口上部手掛け"]

CATALOG: list[tuple[str, str, str]] = (
    [(f"CORE:{ft}:{lt}", f"{ft_label} {lt_label}", "m²")
     for ft, ft_label in _CORE_FT for lt, lt_label in _CORE_LT]
    + [(f"SPECIAL:{t}", SPECIAL_LABELS[t], "m²") for t in SPECIAL_TYPES]
    + [(f"AUX:{name}", name, unit) for name, unit in _AUX_ITEMS]
    + [(f"HW:{name}", name, "箇所") for name in _HW_ITEMS]
)


class UnitPriceService:

    @staticmethod
    async def get_price_map(db: AsyncSession, organization_id: UUID) -> dict[str, float]:
        """item_key → 単価（円）。価格未設定の行は含めない"""
        rows = (await db.execute(
            select(UnitPrice).where(UnitPrice.organization_id == organization_id)
        )).scalars().all()
        return {r.item_key: r.price for r in rows if r.price is not None}

    @staticmethod
    async def list_with_catalog(db: AsyncSession, organization_id: UUID) -> list[dict]:
        """既定カタログ＋登録済み行のマージ一覧（管理画面表示用・カタログ順）"""
        rows = {r.item_key: r for r in (await db.execute(
            select(UnitPrice).where(UnitPrice.organization_id == organization_id)
        )).scalars().all()}

        merged: list[dict] = []
        seen = set()
        for key, label, unit in CATALOG:
            row = rows.get(key)
            merged.append({
                "item_key": key,
                "label": row.label if row else label,
                "unit": row.unit if row else unit,
                "price": row.price if row else None,
            })
            seen.add(key)
        # カタログ外の登録行（HW 等・将来の拡張）も末尾に出す
        for key, row in rows.items():
            if key not in seen:
                merged.append({"item_key": key, "label": row.label,
                               "unit": row.unit, "price": row.price})
        return merged

    @staticmethod
    async def upsert_bulk(
        db: AsyncSession, organization_id: UUID, items: list[dict],
    ) -> int:
        """一括更新。price=None は「未設定に戻す」として保存する"""
        existing = {r.item_key: r for r in (await db.execute(
            select(UnitPrice).where(UnitPrice.organization_id == organization_id)
        )).scalars().all()}
        catalog_by_key = {k: (label, unit) for k, label, unit in CATALOG}

        saved = 0
        for item in items:
            key = (item.get("item_key") or "").strip()
            if not key or len(key) > 64:
                continue
            price = item.get("price")
            price = float(price) if price is not None and price != "" else None
            label = (item.get("label") or catalog_by_key.get(key, (key, ""))[0])[:64]
            unit = (item.get("unit") or catalog_by_key.get(key, ("", "m²"))[1])[:16]

            row = existing.get(key)
            if row is not None:
                row.price = price
                row.label = label
                row.unit = unit
            else:
                db.add(UnitPrice(id=uuid4(), organization_id=organization_id,
                                 item_key=key, label=label, unit=unit, price=price))
            saved += 1

        await db.commit()
        return saved
