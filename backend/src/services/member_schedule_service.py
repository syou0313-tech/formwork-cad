"""部材符号表サービス（AI 2段階読み取りの第1段・2026-07-28 フェーズ1-2）

役割:
- 断面リスト頁のAI読み取り結果を member_schedules へ保存（人間上書き行は保護）
- 伏図取込時に部材符号（name）で寸法を引当てる
"""
import logging
import re
import unicodedata
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import MemberSchedule

logger = logging.getLogger(__name__)

# 符号接頭辞→部材型の正典対応（プロンプトと同一。AI応答の member_type が壊れていた時の保険）
_TYPE_BY_PREFIX = (
    ("FG", "FGB"), ("CG", "GIR"), ("G", "GIR"), ("B", "BEM"),
    ("C", "COL"), ("W", "WAL"), ("S", "SLB"),
)
_ALLOWED_TYPES = {"COL", "GIR", "BEM", "WAL", "SLB", "FGB", "FND", "OTH"}


def normalize_symbol(symbol: str) -> str:
    """部材符号の正規化: 全角→半角・大文字化・空白/ハイフン類の除去。

    図面の「C-1」「Ｃ１」「C 1」を全て「C1」に寄せ、保存側と引当側で同じ鍵にする。
    """
    if not symbol:
        return ""
    s = unicodedata.normalize("NFKC", str(symbol)).upper()
    return re.sub(r"[\s\-‐－_・]", "", s)


def _infer_type(symbol: str, ai_type: str | None) -> str:
    if ai_type in _ALLOWED_TYPES:
        return ai_type
    # 階プレフィクス（2C1 等）を外してから接頭辞判定
    body = re.sub(r"^\d+", "", symbol)
    for prefix, t in _TYPE_BY_PREFIX:
        if body.startswith(prefix):
            return t
    return "OTH"


class MemberScheduleService:

    @staticmethod
    async def save_extracted(
        db: AsyncSession, project_id: UUID, schedules: list[dict], source_page: int | None = None,
    ) -> dict:
        """AI抽出結果を保存する。人間が上書きした行（is_manual）は再読取でも消さない。"""
        existing = {
            row.symbol: row
            for row in (await db.execute(
                select(MemberSchedule).where(MemberSchedule.project_id == project_id)
            )).scalars().all()
        }

        saved = 0
        skipped_manual = 0
        for s in schedules:
            symbol = normalize_symbol(s.get("symbol") or "")
            if not symbol:
                continue
            width_mm = s.get("width_mm")
            depth_mm = s.get("depth_mm")
            row_values = dict(
                member_type=_infer_type(symbol, s.get("member_type")),
                width=(float(width_mm) / 1000.0) if width_mm else None,
                depth=(float(depth_mm) / 1000.0) if depth_mm else None,
                remarks=(s.get("remarks") or None),
                source_page=source_page,
                confidence=float(s.get("confidence") or 0.8),
                is_manual=False,
            )
            row = existing.get(symbol)
            if row is not None:
                if row.is_manual:
                    skipped_manual += 1
                    continue
                for k, v in row_values.items():
                    setattr(row, k, v)
            else:
                db.add(MemberSchedule(id=uuid4(), project_id=project_id,
                                      symbol=symbol, **row_values))
            saved += 1

        await db.commit()
        return {"saved": saved, "skipped_manual": skipped_manual}

    @staticmethod
    async def apply_to_members(
        db: AsyncSession, project_id: UUID, members_data: list[dict],
    ) -> tuple[list[dict], int, int]:
        """伏図の部材リストに符号表の寸法を引当てる。

        - 完全一致を最優先
        - 一致しない場合のみ「符号表側の階プレフィクス付き符号（2C1）が
          部材符号（C1）で終わる」一意候補にフォールバック
          （候補が複数階分あって曖昧なら引当てない＝誤寸法より未確定を選ぶ）
        - 引当てた部材は確信度を 0.9 以上へ（寸法の根拠が符号表にあるため）

        戻り値: (members_data, 引当件数, 符号表の行数)。
        行数 0（表が未読込）と「表はあるが引当 0 件」を呼び出し側が区別し、
        前者は W_SCHEDULE_EMPTY 警告として人間に届ける（2026-07-30 WS-B）
        """
        rows = (await db.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == project_id)
        )).scalars().all()
        if not rows:
            return members_data, 0, 0

        by_symbol = {r.symbol: r for r in rows}
        matched = 0
        for m in members_data:
            symbol = normalize_symbol(m.get("name") or "")
            if not symbol:
                continue
            row = by_symbol.get(symbol)
            if row is None:
                suffix_hits = [r for r in rows
                               if r.symbol.endswith(symbol) and r.symbol != symbol
                               and re.fullmatch(r"\d+" + re.escape(symbol), r.symbol)]
                if len(suffix_hits) == 1:
                    row = suffix_hits[0]
            if row is None:
                continue
            if row.width is not None:
                m["width"] = row.width
            if row.depth is not None:
                m["depth"] = row.depth
            m["confidence"] = max(float(m.get("confidence") or 0.5), 0.9)
            m["_schedule_symbol"] = row.symbol
            matched += 1

        logger.info(f"符号表引当: {matched}/{len(members_data)} 件（表 {len(rows)} 行）")
        return members_data, matched, len(rows)
