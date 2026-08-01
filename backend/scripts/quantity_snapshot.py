"""数量スナップショット（段階0-1・「測る道具」）

なぜ作るか:
    金額直結の欠陥を直す前に、「変える前後の数量を同じ物差しで比べられる状態」を
    先に作る。毎回その場しのぎの SQL を書くと比較軸（採用規則・丸め桁・並び順）が
    ぶれ、「直したつもりで別の部材の金額を壊した」を検知できない。

採用値（adopted_area）の確定規則:
    calculation_service.py の CASE（読込ハイブリッド）と完全一致させる。
    これが API `GET /api/projects/{id}/calculation` と内訳書が使う契約数量の SSoT。
        ロック部材        = formwork_area（人間確定値）
        HYBRID_B_TYPES   = formwork_area_sfcgal（幾何B。NULL なら formwork_area へフォールバック）
        それ以外          = formwork_area（積算A。特殊型枠7種・形状特異型）
    ※ estimation_service.py:288-306 の書込側規則と同一だが、
      「ロック中かつ formwork_area が NULL」の異常系だけ挙動が違う。
      書込側は新計算値へフォールバックし、読込側（=本スクリプト）は 0.0 になる。
      本スクリプトは「API が返す数量」を測る道具なので読込側に合わせる。

丸め桁（比較軸を固定するため必須）:
    adopted_area          = jis_round(値, 2)  … 契約数量の精度。API の per-member 丸めと同一
    formwork_area(A式)    = 小数4桁の固定表記 … 契約精度の下 2 桁まで見て「採用値に出ない
    formwork_area_sfcgal  = 小数4桁の固定表記    微差」も追える。float の表記ゆれも同時に潰す

使い方:
    # 現在の保存値を読むだけ（DBを一切書き換えない・既定）
    python scripts/quantity_snapshot.py <project_id> -o /tmp/before.csv

    # 再計算してから取る（再現性の確認用・DBを書き換える。--yes が要る）
    python scripts/quantity_snapshot.py <project_id> -o /tmp/after.csv --recalc --yes

--recalc の安全装置（2026-08-01 追加）:
    --recalc は保存済みの契約数量を不可逆に上書きする（実測で 3583.32 → 3503.16 m2）。
    元に戻す手段が無いと「動かすつもりの無かった数量が動いた」を後から復元できないため、
    再計算の前に現在の保存値を必ず永続領域（backend/backups/quantity_snapshots/・git 管理外）
    へ書き出す。出力先を /tmp にしても退避先は残る。
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import os
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.calculation_constants import HYBRID_B_TYPES
from src.utils.jis_round import jis_round

# CSV の列は固定。順序を変えると過去のスナップショットと突合できなくなるため、
# 列の追加・削除・並べ替えは「過去 CSV を全部取り直す」覚悟がある時だけ行う。
COLUMNS: tuple[str, ...] = (
    "member_id",
    "name",
    "type",
    "floor_name",
    "formwork_area",         # A式（積算式エンジンの保存値）
    "formwork_area_sfcgal",  # B式（幾何/SFCGAL の保存値）
    "adopted_area",          # 採用値（契約数量。読込ハイブリッドの確定値）
    "area_source",           # locked / geometry_b / estimation_a
    "formwork_type",
    "location_type",
)

# 丸め桁。数値は「桁を固定した文字列」で書き出す（0.1 と 0.10 を別物にしないため）
ADOPTED_DIGITS = 2
RAW_DIGITS = 4

# 合計行の member_id。実部材の UUID と衝突しない値
TOTAL_ROW_ID = "TOTAL"

# --recalc の直前に現在値を退避する先。/tmp ではなくリポジトリ配下（.gitignore の
# backups/ 配下＝追跡対象外）に置く。セッション用の一時領域だと再計算前の値が消える
BACKUP_DIR = Path(__file__).resolve().parent.parent / "backups" / "quantity_snapshots"


@dataclass(frozen=True)
class MemberQuantity:
    """部材1件の数量スナップショット（丸め適用済み）"""

    member_id: str
    name: str
    type: str
    floor_name: str
    formwork_area: float | None
    formwork_area_sfcgal: float | None
    adopted_area: float
    area_source: str
    formwork_type: str
    location_type: str


# 読込ハイブリッドの CASE は calculation_service.py と同一文言を保つ。
# 片方だけ直すと「API の合計とスナップショットの合計が合わない」が起きる。
_SNAPSHOT_SQL = text("""
    SELECT
        m.id::text                        AS member_id,
        m.name                            AS name,
        m.type                            AS type,
        f.name                            AS floor_name,
        m.formwork_area                   AS formwork_area,
        m.formwork_area_sfcgal            AS formwork_area_sfcgal,
        CASE
            WHEN COALESCE(m.is_locked, false)
                THEN COALESCE(m.formwork_area, 0.0)
            WHEN m.type IN :b_types
                THEN COALESCE(m.formwork_area_sfcgal, m.formwork_area, 0.0)
            ELSE COALESCE(m.formwork_area, 0.0)
        END                               AS adopted_area,
        CASE
            WHEN COALESCE(m.is_locked, false) THEN 'locked'
            WHEN m.type IN :b_types AND m.formwork_area_sfcgal IS NOT NULL THEN 'geometry_b'
            ELSE 'estimation_a'
        END                               AS area_source,
        m.formwork_type::text             AS formwork_type,
        m.location_type::text             AS location_type
    FROM members m
    JOIN floors f ON m.floor_id = f.id
    WHERE f.project_id = :project_id
      AND COALESCE(m.is_deleted, false) = false
    -- 並び順も比較軸の一部。同名部材が多いので最後に id を入れて一意に固定する
    ORDER BY f.elevation, m.type, m.name, m.id
""").bindparams(bindparam("b_types", expanding=True))


async def fetch_quantities(db: AsyncSession, project_id: UUID) -> list[MemberQuantity]:
    """保存値から部材別数量を読む（DBは書き換えない）"""
    result = await db.execute(
        _SNAPSHOT_SQL,
        {"project_id": project_id, "b_types": list(HYBRID_B_TYPES)},
    )
    rows: list[MemberQuantity] = []
    for r in result.fetchall():
        rows.append(MemberQuantity(
            member_id=r.member_id,
            name=r.name,
            type=r.type,
            floor_name=r.floor_name,
            # A/B の生値は「未計算(NULL)」と「0.00」を区別する。0埋めすると
            # 計算漏れが「数量ゼロの部材」に化けて見えなくなる
            formwork_area=(
                None if r.formwork_area is None else jis_round(float(r.formwork_area), RAW_DIGITS)
            ),
            formwork_area_sfcgal=(
                None if r.formwork_area_sfcgal is None
                else jis_round(float(r.formwork_area_sfcgal), RAW_DIGITS)
            ),
            adopted_area=jis_round(float(r.adopted_area), ADOPTED_DIGITS),
            area_source=r.area_source,
            formwork_type=r.formwork_type,
            location_type=r.location_type,
        ))
    return rows


def total_adopted_area(rows: list[MemberQuantity]) -> float:
    """採用値の合計。「部材単位で jis_round(2) → 単純和 → 最後に jis_round(2)」

    CalculationService.calculate_project_formwork の合計と同じ手順。
    先に合計してから丸めると API 値と 0.01 単位でずれる。
    """
    return jis_round(sum(r.adopted_area for r in rows), ADOPTED_DIGITS)


def _fmt(value: float | None, digits: int) -> str:
    """桁を固定した文字列にする。None（未計算）は空文字"""
    if value is None:
        return ""
    return f"{value:.{digits}f}"


def _to_csv_row(row: MemberQuantity) -> list[str]:
    return [
        row.member_id,
        row.name,
        row.type,
        row.floor_name,
        _fmt(row.formwork_area, RAW_DIGITS),
        _fmt(row.formwork_area_sfcgal, RAW_DIGITS),
        _fmt(row.adopted_area, ADOPTED_DIGITS),
        row.area_source,
        row.formwork_type,
        row.location_type,
    ]


def _total_csv_row(rows: list[MemberQuantity]) -> list[str]:
    """合計行。A/B も合計するが、未計算(NULL)は加算対象から外す"""
    a_sum = jis_round(sum(r.formwork_area or 0.0 for r in rows), RAW_DIGITS)
    b_sum = jis_round(sum(r.formwork_area_sfcgal or 0.0 for r in rows), RAW_DIGITS)
    return [
        TOTAL_ROW_ID,
        f"合計 ({len(rows)} 部材)",
        "",
        "",
        _fmt(a_sum, RAW_DIGITS),
        _fmt(b_sum, RAW_DIGITS),
        _fmt(total_adopted_area(rows), ADOPTED_DIGITS),
        "",
        "",
        "",
    ]


def write_csv(rows: list[MemberQuantity], out_path: Path) -> None:
    """部材行＋合計行を CSV に書き出す（UTF-8 BOM 付き＝Excel でそのまま開ける）"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8-sig", newline="") as fp:
        writer = csv.writer(fp)
        writer.writerow(COLUMNS)
        for row in rows:
            writer.writerow(_to_csv_row(row))
        writer.writerow(_total_csv_row(rows))


async def recalculate(db: AsyncSession, project_id: UUID) -> dict:
    """再計算（書込B→書込A）。Celery タスク calculate_project_geometries と同じ順序

    片方だけ回すと採用値が A/B ちぐはぐになるため、必ず両方をこの順で回す。
    force_recalc=True でキャッシュ（geometry_hash 一致でスキップ）を無効化する。
    """
    from src.services.estimation_service import EstimationService
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    spatial = await SpatialCalculationServiceV2.run_optimized_pipeline(
        db=db, project_id=project_id, task_id=None, force_recalc=True
    )
    estimation = await EstimationService.calculate_project(db, project_id)
    return {
        "spatial": spatial,
        "estimation_total": estimation["summary"]["total_formwork"],
    }


async def read_current_rows(project_id: UUID) -> list[MemberQuantity]:
    """現在の保存値を読むだけ（DBを一切書き換えない）

    読込専用セッションはコミットしない（get_db_session は終了時に commit するため使わない）。
    「読むだけのはずが書いていた」を構造的に起こさないための選択。
    """
    from src.db.session import async_session_maker

    async with async_session_maker() as db:
        rows = await fetch_quantities(db, project_id)
        await db.rollback()
    return rows


def backup_path_for(project_id: UUID, backup_dir: Path,
                    now: datetime | None = None) -> Path:
    """再計算前の退避先。同じプロジェクトを何度回しても上書きしないよう時刻を入れる"""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return backup_dir / f"{project_id}_{stamp}_before-recalc.csv"


async def _backup_before_recalc(project_id: UUID, backup_dir: Path) -> tuple[int, Path]:
    """再計算の前に現在の保存値を永続領域へ退避する

    戻り値: (部材数, 退避先パス)。部材が0件なら退避せず (0, パス) を返す。
    """
    rows = await read_current_rows(project_id)
    path = backup_path_for(project_id, backup_dir)
    if not rows:
        return 0, path
    write_csv(rows, path)
    return len(rows), path


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="部材別数量をCSVに書き出す（変更前後の比較用スナップショット）",
    )
    parser.add_argument("project_id", help="対象プロジェクトのUUID")
    parser.add_argument("-o", "--out", required=True, help="出力先CSVパス")
    mode = parser.add_mutually_exclusive_group()
    # 既定は読込専用。--read-only は「明示したい人のため」の no-op フラグで、
    # --recalc と同時指定したら argparse がエラーにする（取り違え防止）
    mode.add_argument(
        "--read-only", action="store_true",
        help="DBを一切書き換えず現在の保存値を読むだけ（既定）",
    )
    mode.add_argument(
        "--recalc", action="store_true",
        help="再計算してから取る（保存済みの契約数量を不可逆に書き換える・--yes が要る）",
    )
    parser.add_argument(
        "--yes", action="store_true",
        help="--recalc の確認を省略する（自動実行用。付けないと再計算しない）",
    )
    parser.add_argument(
        "--backup-dir", default=str(BACKUP_DIR),
        help=f"--recalc 前の退避先ディレクトリ（既定 {BACKUP_DIR}）",
    )
    args = parser.parse_args(argv)

    project_id = UUID(args.project_id)
    out_path = Path(args.out)

    if args.recalc:
        # 不可逆な書き換えなので、確認 → 退避 → 実行 の順を崩さない。
        # 確認は「人が居るか」で挙動を変えない（自動実行で黙って通ると意味が無い）
        if not args.yes:
            print(
                "--recalc は保存済みの契約数量を上書きします（元に戻せません）。\n"
                "実行するなら --yes を付けてください。\n"
                "現在値を見るだけなら --recalc を外してください（既定が読込専用）。",
                file=sys.stderr,
            )
            return 2

        count, backup = await _backup_before_recalc(project_id, Path(args.backup_dir))
        if count == 0:
            print(f"部材が0件です（project_id={project_id} が存在しないか、全て削除済み）。"
                  "再計算は行いませんでした", file=sys.stderr)
            return 2
        print(f"再計算前の保存値を退避: {backup}（{count} 部材）", flush=True)

        from src.db.session import async_session_maker

        async with async_session_maker() as db:
            print(f"再計算中... project_id={project_id}（159部材規模で60秒前後）", flush=True)
            info = await recalculate(db, project_id)
            print(f"  幾何B: {info['spatial'].get('formwork_updated')} 部材更新 "
                  f"/ {info['spatial'].get('execution_time_ms')} ms", flush=True)
            print(f"  積算A: 合計 {info['estimation_total']} m2", flush=True)

    rows = await read_current_rows(project_id)

    if not rows:
        print(f"部材が0件です（project_id={project_id} が存在しないか、全て削除済み）",
              file=sys.stderr)
        return 2

    write_csv(rows, out_path)
    print(f"部材数: {len(rows)}")
    print(f"採用値合計: {total_adopted_area(rows):.2f} m2")
    print(f"出力: {out_path}")
    if args.recalc:
        # 何が動いたかを必ず確認できる導線を出す（退避先を捨てさせないため）
        print(f"再計算で何が動いたか: python scripts/quantity_diff.py {backup} {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
