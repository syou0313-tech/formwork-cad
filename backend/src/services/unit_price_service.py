"""単価マスタサービス（2026-07-28 フェーズ1-5）

内訳書の単価列を自動で埋める組織別マスタの読み書き。
item_key 体系:
    CORE:{型枠種別}:{部位区分}                             ← 部位を問わない既定（旧キー）
    CORE:{型枠種別}:{部位区分}:{部位グループ}              ← 部位別（段階3-1）
    CORE:{型枠種別}:{部位区分}:{部位グループ}:{階高区分}   ← 支保工の階高別（段階3-2）
    SPECIAL:{型} / AUX:{名称} / HW:{名称}

**旧キーは廃止しない**。内訳書は「階高別 → 部位別 → 部位を問わない既定」の順に引き、
細かい方が未登録なら1つ手前のキーの単価がそのまま効く（登録済みの単価が無効化されない）。
キーの組み立て・フォールバックの規則は breakdown_axes.py が持つ。
**キーを f-string で組まない**（連結は build_item_key の中だけ・軸を足したとき
カタログだけ旧い形のまま取り残されて「登録できない赤」が生まれるのを防ぐ）。

## 労務比率（2026-08-03 段階3-5）

各行の price は **材工共**（労務＋材料＋経費）。法定福利費は「労務費 × 率」で出すのが
標準見積書の作法なので、その労務ぶんを取り出せるように行ごとの `labor_ratio`（0〜1）を持つ。
    労務費 = 金額 × labor_ratio 、 材料費等 = 金額 × (1 - labor_ratio)

設計上の決めごと（ここを緩めると根拠の無い金額が動く）:
  - **既定値を置かない**。未設定は None のまま。実値は檀社長の単価表ヒアリング（G-4）
    待ちで未確定。0.5 のような「それらしい値」を仕込むと、誰も決めていない比率で
    法定福利費という金額が動き出す。未設定の間は内訳書が労務費を空欄にし、
    法定福利費を計上せず「労務比率未設定」と明示する（0 円で黙って通さない）。
  - **比率は単価と同じ行に持つ**。労務単価を `LABOR:{軸}` の絶対額で別に持つ道は
    採らなかった（材工共 < 労務 の値が入ると材料費が負になり、その矛盾が
    誰にも見えないまま金額へ流れる。比率なら 0〜1 の範囲検査だけで矛盾しない）。
  - **比率はフォールバックさせない**。単価が旧キーに落ちた行は、**その落ちた先の行の**
    比率を使う（internal_breakdown_export_service）。部位別の比率を部位共通の単価へ
    掛けるのは、別の単価の内訳を推測で当てはめることになる。
"""
import logging
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import UnitPrice
from src.services.breakdown_axes import (
    CORE_KEY_PREFIX,
    CORE_PRICE_AXES,
    FORMWORK_TYPE_LABELS,
    ITEM_KEY_MAX_LEN,
    LOCATION_TYPE_LABELS,
    PROVISIONAL_MARK,
    build_item_key,
    catalog_part_groups,
    part_group_label,
    support_height_bands,
)
from src.services.special_formwork_service import SPECIAL_LABELS, SPECIAL_TYPES

logger = logging.getLogger(__name__)

# 既定カタログ: 管理画面に最初から並べる行（価格は未設定＝内訳書は手入力のまま）。
# 檀社長の単価表ヒアリング（G-4）後に体系ごと拡張する。
# ラベルは breakdown_axes の正典を読む（別定義にすると内訳書と管理画面で名前がずれる）
_CORE_FT = [(k, FORMWORK_TYPE_LABELS[k]) for k in ("NORMAL", "EXPOSED")]
_CORE_LT = [(k, LOCATION_TYPE_LABELS[k])
            for k in ("FOUNDATION", "ABOVE_GROUND", "EQUIPMENT_FOUNDATION")]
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


def _core_row(
    ft: str, ft_label: str, lt: str, lt_label: str,
    part_group: str | None = None,
    band: str | None = None, band_label: str = "",
) -> tuple[str, str, str]:
    """コア型枠のカタログ1行 (item_key, 表示名, 単位)

    キーは **build_item_key に組ませる**（正典 breakdown_axes.CORE_PRICE_AXES）。
    ここで f-string を書くと、軸を足したときにカタログだけ旧い形で取り残され、
    内訳書が引くキーが管理画面に出ない＝「登録手段の無い赤」が生まれる。
    値が None の軸で連結は打ち切られるので、part_group=None なら旧2軸キー、
    band=None なら3軸キーがそのまま出る。
    """
    axes = {
        "formwork_type": ft, "location_type": lt,
        "part_group": part_group, "support_height_band": band,
    }
    label = f"{ft_label} {lt_label}"
    if part_group is None:
        label += "（部位共通）"
    else:
        # ラベルは part_group_label に引かせる。PART_GROUP_LABELS を直に引くと
        # "OTHER:{型}"（部位グループを割り当てていない部材種別）で KeyError になる
        label += f" {part_group_label(part_group)}"
        # 階高区分は刻みが未確定（檀社長ヒアリング G-4 未回答）なので、
        # 行の名前そのものに「仮」を出す。別の場所に注記を置くと刻みを
        # 設定で変えたときに文言だけ古いまま残る
        if band is not None:
            label += f" {band_label}（{PROVISIONAL_MARK}）"
    return (build_item_key(CORE_KEY_PREFIX, axes, CORE_PRICE_AXES), label, "m²")


CATALOG: list[tuple[str, str, str]] = (
    # 部位を問わない既定（旧キー）。部位別が未登録のとき内訳書はここへ落ちる。
    # 先に並べるのは、まずこの6行だけ入れれば全行に金額が出るため
    [_core_row(ft, ft_label, lt, lt_label)
     for ft, ft_label in _CORE_FT for lt, lt_label in _CORE_LT]
    # 部位別（2026-08-03 段階3-1）。入れた部位だけ上の既定より優先される。
    # 部位グループの一覧は catalog_part_groups()＝**内訳書が実際に作りうるもの**。
    # PART_GROUP_ORDER をそのまま回すと、素の「その他」（到達しない死に行）が出る一方で
    # 実在する OTH / OPN の `OTHER:{型}` が出ず、登録手段の無い赤が残る（段階3 是正）
    + [_core_row(ft, ft_label, lt, lt_label, pg)
       for ft, ft_label in _CORE_FT
       for lt, lt_label in _CORE_LT
       for pg in catalog_part_groups()]
    # 支保工の階高区分別（2026-08-03 段階3-2）。入れた区分だけ部位別より優先される。
    # 全部位ぶん出すのは、**どの部位に階高の割増が付くかがまだ決まっていない**ため
    # （檀社長ヒアリング未回答）。こちらで部位を絞ると、絞った根拠が無いまま
    # 「その部位には階高別単価を入れられない」を製品仕様にしてしまう。
    # 入れなければ従来どおり部位別・旧キーへ落ちるので、行が増えても金額は動かない
    + [_core_row(ft, ft_label, lt, lt_label, pg, band, band_label)
       for ft, ft_label in _CORE_FT
       for lt, lt_label in _CORE_LT
       for pg in catalog_part_groups()
       for band, band_label in support_height_bands()]
    + [(f"SPECIAL:{t}", SPECIAL_LABELS[t], "m²") for t in SPECIAL_TYPES]
    + [(f"AUX:{name}", name, unit) for name, unit in _AUX_ITEMS]
    + [(f"HW:{name}", name, "箇所") for name in _HW_ITEMS]
)


# 労務比率の許容範囲（2026-08-03 段階3-5）。
# 1 を超える＝労務費が材工共単価を上回る、負＝労務費がマイナス。どちらも実在しない。
# 検査は api/admin.py（人が入れる唯一の入口）で行い、範囲外は 400 で弾く。
# **黙って丸めない**（0.9 のつもりで 90 と打った値を 1.0 に丸めると、
# 入力ミスが「労務比率100%」という確定値として金額に効く）。
LABOR_RATIO_MIN = 0.0
LABOR_RATIO_MAX = 1.0

# upsert_bulk へ渡す dict に labor_ratio のキー自体が無いときの目印。
# 「キーが無い＝触らない」「キーがあって None＝未設定に戻す」を区別する。
# 区別しないと、labor_ratio を知らない古い呼び出し（スクリプト等）が
# 単価を保存するたびに入力済みの比率を全部消す
_UNSET = object()


class UnitPriceService:

    @staticmethod
    async def get_price_map(db: AsyncSession, organization_id: UUID) -> dict[str, float]:
        """item_key → 単価（円）。価格未設定の行は含めない"""
        rows = (await db.execute(
            select(UnitPrice).where(UnitPrice.organization_id == organization_id)
        )).scalars().all()
        return {r.item_key: r.price for r in rows if r.price is not None}

    @staticmethod
    async def get_labor_ratio_map(
        db: AsyncSession, organization_id: UUID,
    ) -> dict[str, float]:
        """item_key → 労務比率（0〜1）。**未設定の行は含めない**（2026-08-03 段階3-5）

        含めないことが仕様。呼び出し側は `map.get(key)` が None なら
        「まだ誰も入れていない」として労務費を出さない。ここで 0.0 を埋めると
        「労務費 0 円」と「労務比率が未設定」が区別できなくなり、
        法定福利費が黙って過小（0 円）で通る。
        """
        rows = (await db.execute(
            select(UnitPrice).where(UnitPrice.organization_id == organization_id)
        )).scalars().all()
        return {r.item_key: r.labor_ratio for r in rows if r.labor_ratio is not None}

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
                # 労務比率（段階3-5）。カタログに既定値は無い＝未登録は必ず None。
                # 管理画面はこの列を入力欄として描く（入力する場所がここ）
                "labor_ratio": row.labor_ratio if row else None,
            })
            seen.add(key)
        # カタログ外の登録行（HW 等・将来の拡張）も末尾に出す
        for key, row in rows.items():
            if key not in seen:
                merged.append({"item_key": key, "label": row.label,
                               "unit": row.unit, "price": row.price,
                               "labor_ratio": row.labor_ratio})
        return merged

    @staticmethod
    async def upsert_bulk(
        db: AsyncSession, organization_id: UUID, items: list[dict],
    ) -> int:
        """一括更新。price=None は「未設定に戻す」として保存する

        labor_ratio（段階3-5）は **キーの有無で意味が変わる**:
            キーが無い   … 触らない（入力済みの比率を消さない）
            キーがあり値 … その値を保存する（範囲検査は api/admin.py が済ませている）
            キーがあり None … 未設定に戻す
        price と同じ「無ければ None」にしないのは、labor_ratio を知らない
        既存の呼び出し（保守スクリプト等）が単価を保存するたびに
        入力済みの比率を全部消してしまうため。
        """
        existing = {r.item_key: r for r in (await db.execute(
            select(UnitPrice).where(UnitPrice.organization_id == organization_id)
        )).scalars().all()}
        catalog_by_key = {k: (label, unit) for k, label, unit in CATALOG}

        saved = 0
        for item in items:
            key = (item.get("item_key") or "").strip()
            if not key:
                continue
            if len(key) > ITEM_KEY_MAX_LEN:
                # 長すぎるキーは DB に入らない。黙って捨てると
                # 「保存しました（N 件）」と出たのに値が入っていない状態になるため、
                # せめてログに残す（軸を足したときの最初の兆候がここに出る）
                logger.warning(
                    "単価キーが長すぎるため保存しません（%d 文字 > %d）: %s",
                    len(key), ITEM_KEY_MAX_LEN, key)
                continue
            price = item.get("price")
            price = float(price) if price is not None and price != "" else None
            label = (item.get("label") or catalog_by_key.get(key, (key, ""))[0])[:64]
            unit = (item.get("unit") or catalog_by_key.get(key, ("", "m²"))[1])[:16]
            ratio = item.get("labor_ratio", _UNSET)
            if ratio is not _UNSET:
                ratio = float(ratio) if ratio is not None and ratio != "" else None

            row = existing.get(key)
            if row is not None:
                row.price = price
                row.label = label
                row.unit = unit
                if ratio is not _UNSET:
                    row.labor_ratio = ratio
            else:
                db.add(UnitPrice(id=uuid4(), organization_id=organization_id,
                                 item_key=key, label=label, unit=unit, price=price,
                                 labor_ratio=None if ratio is _UNSET else ratio))
            saved += 1

        await db.commit()
        return saved
