"""既存の formwork_b 根拠に「接触相手の符号」を後から入れる（段階3-4・2026-08-03）

なぜ要るか:
    控除内訳を画面に出しても、相手が `COL` `GIR` という**種別**しか記録されていないと
    「どの柱に食われたのか」を人が図面で確かめられない。検算の道具として足りない。
    そこで compute_formwork_breakdown は相手の id と符号（C1・G12 等）も
    記録するようにした。ただし**既に保存済みの根拠には符号が入っていない**。

何をするか / 何をしないか:
    やること  : 面接触をもう一度引き直し、**数字が完全に一致する部材だけ**
                calculation_reasons.input_values を「符号入りの同じ内訳」に差し替える。
    やらないこと: members の数量（formwork_area_sfcgal / effective_area / formwork_area）は
                **一切書かない**。採用値はこのスクリプトでは動かない。
                output_value / reasoning も書き換えない（根拠書PDFの文言を変えない）。

なぜ「一致する部材だけ」なのか:
    同じ種別・同じ接触面積の相手が複数いる（例: 1.38 m² の大梁が2本）ため、
    保存済みの内訳へ符号を「当てはめる」と、どちらの梁かを取り違え得る。
    取り違えた符号は、数字が合っているぶん**発見されない嘘**になる。
    だから当てはめではなく、「同一の計算結果である」ことを確かめたうえで
    その計算が持っている符号ごと入れ替える。確かめられない部材は手を付けず報告する。

使い方（既定は書き込まない）:
    docker compose -f docker-compose.dev.yml exec -T backend \
        python scripts/backfill_reason_contact_names.py <project_id>
    書き込むとき:
    ... python scripts/backfill_reason_contact_names.py <project_id> --apply
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List
from uuid import UUID

sys.path.append(str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from src.config import settings  # noqa: E402
from src.services.calculation_constants import CalculationMode  # noqa: E402
from src.services.spatial_calculation_service_v2 import (  # noqa: E402
    SpatialCalculationServiceV2,
)
from src.utils.jis_round import jis_round  # noqa: E402

# 一致判定に使う数値の許容差。JIS 丸め済みの値どうしなので本来は完全一致する
EPS = 1e-9

# 一致を確かめる集計値（ここが1つでも違えば別の計算結果とみなす）
_SCALAR_KEYS = (
    "gross_faces_area",
    "contact_deduction",
    "small_opening_addback",
    "slab_opening_deduction",
    "face_count",
    "undetermined_contacts",
)


def _as_dict(v: Any) -> Dict[str, Any]:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            return json.loads(v)
        except (ValueError, TypeError):
            return {}
    return {}


def _contact_key(c: Dict[str, Any]) -> tuple:
    """符号を除いた接触の同一性キー（保存済みには符号が無いので比較対象から外す）"""
    return (c.get("other_type"), c.get("contact_area"), bool(c.get("deducted")))


def _same_result(old: Dict[str, Any], new: Dict[str, Any]) -> str | None:
    """同一の計算結果か。違うなら理由の文字列を返す"""
    for k in _SCALAR_KEYS:
        a, b = old.get(k), new.get(k)
        if a is None and b is None:
            continue
        if a is None or b is None or abs(float(a) - float(b)) > EPS:
            return f"{k} が {a} → {b}"
    old_c = Counter(_contact_key(c) for c in old.get("contacts", []) or [])
    new_c = Counter(_contact_key(c) for c in new.get("contacts", []) or [])
    if old_c != new_c:
        return f"接触の内訳が違う（保存 {sum(old_c.values())} 件 / 再計算 {sum(new_c.values())} 件）"
    return None


async def main(project_id: UUID, apply: bool) -> int:
    url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(url)
    Session = async_sessionmaker(engine, expire_on_commit=False)

    updated: List[str] = []
    skipped: List[str] = []
    no_reason: List[str] = []
    already: List[str] = []

    async with Session() as db:
        rows = (await db.execute(text("""
            SELECT cr.id::text AS reason_id, cr.member_id::text AS member_id,
                   m.name AS member_name, cr.output_value, cr.input_values
            FROM calculation_reasons cr
            JOIN members m ON m.id = cr.member_id
            WHERE cr.project_id = CAST(:pid AS uuid)
              AND cr.calculation_type = 'formwork_b'
        """), {"pid": str(project_id)})).all()
        stored = {r.member_id: r for r in rows}
        print(f"保存済み formwork_b 根拠: {len(stored)} 件")

        print("面接触を引き直しています（数量は書きません）...")
        area_map, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
            db, project_id, CalculationMode.STANDARD
        )
        print(f"再計算で内訳が出た部材: {len(breakdown)} 件")

        for mid, new_bd in breakdown.items():
            r = stored.get(mid)
            if r is None:
                no_reason.append(mid)
                continue
            old_bd = _as_dict(r.input_values)
            new_area = jis_round(float(area_map[UUID(mid)]), 2)
            old_area = jis_round(float(r.output_value), 2)
            if abs(new_area - old_area) > 0.005:
                skipped.append(f"{r.member_name}({mid[:8]}): 採用値 {old_area} → {new_area}")
                continue
            diff = _same_result(old_bd, new_bd)
            if diff:
                skipped.append(f"{r.member_name}({mid[:8]}): {diff}")
                continue
            if all(c.get("other_name") for c in old_bd.get("contacts", []) or []) and \
                    old_bd.get("contacts"):
                already.append(mid)
                continue
            if not new_bd.get("contacts"):
                # 接触が無い部材は符号を入れる余地が無い（書き換える必要も無い）
                already.append(mid)
                continue
            if apply:
                await db.execute(text("""
                    UPDATE calculation_reasons
                    SET input_values = CAST(:iv AS jsonb)
                    WHERE id = CAST(:rid AS uuid)
                """), {"iv": json.dumps(new_bd, ensure_ascii=False), "rid": r.reason_id})
            updated.append(f"{r.member_name}({mid[:8]}): 接触 {len(new_bd['contacts'])} 件に符号を記録")

        for mid in stored:
            if mid not in breakdown:
                no_reason.append(f"{stored[mid].member_name}({mid[:8]}): 再計算で内訳が出なかった")

        if apply:
            await db.commit()
            print("\n書き込みました（members の数量は一切触っていません）")
        else:
            await db.rollback()
            print("\n--apply が無いので書き込んでいません（下は予定）")

    await engine.dispose()

    print(f"\n符号を記録: {len(updated)} 件")
    for line in updated[:10]:
        print(f"  - {line}")
    if len(updated) > 10:
        print(f"  ... 他 {len(updated) - 10} 件")
    print(f"対象外（接触なし・記録済み）: {len(already)} 件")
    print(f"手を付けなかった（数字が一致しない）: {len(skipped)} 件")
    for line in skipped[:20]:
        print(f"  ! {line}")
    print(f"根拠なし／内訳なし: {len(no_reason)} 件")
    for line in no_reason[:10]:
        print(f"  ? {line}")
    return 0


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("project_id")
    p.add_argument("--apply", action="store_true", help="実際に書き込む（既定は予定表示のみ）")
    a = p.parse_args()
    raise SystemExit(asyncio.run(main(UUID(a.project_id), a.apply)))
