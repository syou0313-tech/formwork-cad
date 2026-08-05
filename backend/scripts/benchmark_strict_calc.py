"""厳密積算ベンチマーク（多階対応・段階2-4／2026-08-02 改訂）

## なぜ書き換えたか
旧版は「最新プロジェクト1件を run_full_pipeline で回して秒数を出す」だけで、
(1) 実際に Celery が回すのは run_optimized_pipeline + EstimationService であって
    run_full_pipeline ではない（計測対象が本番経路と別物だった）
(2) 支配的コストである面接触計算（CALC_FACE_CONTACTS の SFCGAL 3D 交差）の
    回数も秒数も出ない
(3) 複数プロジェクトを並べて「階数に対して線形か」を判定できない
という3点で、段階2-1/2-2（接触相手・減算相手を同一階に限定）の効果を
実測する用途に使えなかった。

## 何を測るか
本番の積算タスク（src/tasks/calculation_tasks.py の calculate_project_geometries）が
実際に呼ぶ経路をそのまま回す:

    SpatialCalculationServiceV2.run_optimized_pipeline(force_recalc=True)
      → generate_solids → calculate_net_geometries_batch → verify_calculation
        → calculate_formwork_areas(→ compute_formwork_breakdown → CALC_FACE_CONTACTS)
    EstimationService.calculate_project

段階ごとの秒数は、パイプラインを書き写すのではなく **クラスのメソッドを計測用に
包んでから本物のパイプラインを呼ぶ** ことで取る。書き写すとパイプラインに段階が
増えた時に計測だけ古くなる（合計が段階の和と合わなくなる）ため。

面接触の「候補ペア数」は CALC_FACE_CONTACTS を単体で1回実行して数える。
これはパイプラインとは別の追加実行なので、合計秒数には入れない（二重計上しない）。
    - 行数        : 面 × 接触候補（接触なしの面も other_id=NULL で1行出る）
    - 交差実行回数: other_id が NULL でない行数 ＝ SFCGAL ST_3DIntersection の実行回数

## 秒数は1回の計測で結論を出せない
同じ1階フィクスチャの合計秒が 61.6 / 69.1 / 72.3 秒、面接触クエリ単体が
48.5 / 55.3 / 63.2 秒と、**同じデータ・同じコードでも実行ごとに ±25% 動く**
（2026-08-02 実測）。±20% で線形かどうかを判定する以上、1回きりの計測では
基準に選んだ1階が速い側へ振れただけで「線形でない」と出る。
線形判定を根拠として使うなら `--repeat 3` 以上で測り、中央値で比べること。
回数・候補ペア数は決定的な値なので1回で足りる（ばらつかない）。

## 使い方
    # 1階/3階/5階のフィクスチャを並べて線形性を見る（判定に使うなら --repeat 3）
    python scripts/benchmark_strict_calc.py \
        --project 05cb8240-86eb-43f6-85b8-690dc4fe1bb0 \
        --project 1b833a18-f503-47e8-a084-25c287e804d6 \
        --project cd781ad8-2f53-4851-a705-6d21e7081b7b \
        --repeat 3 --json-out /tmp/bench.json

    # 面接触の実行回数だけ知りたい（計算は回さない・DBを書き換えない）
    python scripts/benchmark_strict_calc.py --project <id> --probe-only

⚠ --probe-only 以外は **対象プロジェクトの数量を再計算して上書きする**。
基準プロジェクト（45e3180f-...）を対象にしないこと。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import sys
import time
from uuid import UUID

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from src.db.queries import spatial_queries as sq  # noqa: E402
from src.db.session import async_session_maker, engine  # noqa: E402
from src.services.spatial_calculation_service_v2 import (  # noqa: E402
    SpatialCalculationServiceV2,
)

# 回帰比較の土台になっている基準プロジェクト。数量を書き換えるモードでは触らせない
# （tests/test_baseline_snapshot.py の BASELINE_PROJECT_ID と同一）
BASELINE_PROJECT_ID = UUID("45e3180f-0de0-46a4-9c49-8ee8b5026b5d")

# 計測する段階（クラス属性名 → 表示名）。
# パイプライン側で段階名が変わったらここも変える。存在しない名前は起動時に落とす。
STAGES: tuple[tuple[str, str], ...] = (
    ("generate_solids", "ソリッド再生成"),
    ("calculate_net_geometries_batch", "ネット幾何(差分)"),
    ("verify_calculation", "検証"),
    ("calculate_formwork_areas", "型枠面積(接触計算込み)"),
    ("compute_formwork_breakdown", "└ 面接触の集計"),
)


class StageTimer:
    """クラスの staticmethod を計測用に差し替える（本物のパイプラインをそのまま回すため）"""

    def __init__(self, target: type, stages: tuple[tuple[str, str], ...]):
        self.target = target
        self.stages = stages
        self.elapsed: dict[str, float] = {name: 0.0 for name, _ in stages}
        self.calls: dict[str, int] = {name: 0 for name, _ in stages}
        self._orig: dict[str, object] = {}

    def __enter__(self) -> "StageTimer":
        # 途中で失敗しても、それまでに差し替えたメソッドは必ず戻す。
        # with 文は __enter__ が例外を出すと __exit__ を呼ばないため、
        # ここで戻さないと計測ラッパがプロセスに残り、以降の呼び出し
        # （同一 pytest プロセスの後続テストなど）が計測器越しに動く
        try:
            for name, _label in self.stages:
                orig = getattr(self.target, name, None)
                if orig is None:
                    raise AttributeError(
                        f"{self.target.__name__}.{name} が存在しない。"
                        "パイプラインの段階名が変わった可能性がある（STAGES を直すこと）"
                    )
                self._orig[name] = orig
                setattr(self.target, name, staticmethod(self._wrap(name, orig)))
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def _wrap(self, name: str, orig):
        async def wrapped(*args, **kwargs):
            t0 = time.perf_counter()
            try:
                return await orig(*args, **kwargs)
            finally:
                self.elapsed[name] += time.perf_counter() - t0
                self.calls[name] += 1
        return wrapped

    def __exit__(self, *exc) -> None:
        # pop しながら戻すので、__enter__ の失敗経路から呼ばれても
        # 二重に呼ばれても同じ結果になる（冪等）
        while self._orig:
            name, orig = self._orig.popitem()
            setattr(self.target, name, staticmethod(orig))


async def _counts(db: AsyncSession, project_id: UUID) -> dict:
    row = (await db.execute(text("""
        SELECT p.name,
               COUNT(DISTINCT f.id)                                        AS floors,
               COUNT(m.id) FILTER (WHERE COALESCE(m.is_deleted, false) = false) AS members
        FROM projects p
        LEFT JOIN floors f ON f.project_id = p.id
        LEFT JOIN members m ON m.floor_id = f.id
        WHERE p.id = :pid
        GROUP BY p.name
    """), {"pid": str(project_id)})).first()
    if row is None:
        raise SystemExit(f"プロジェクト {project_id} が見つかりません")
    return {"name": row[0], "floors": int(row[1] or 0), "members": int(row[2] or 0)}


async def probe_face_contacts(db: AsyncSession, project_id: UUID) -> dict:
    """CALC_FACE_CONTACTS を単体で1回だけ回し、候補ペア数と秒数を測る。

    パイプラインとは別の追加実行。合計秒数には足さない（同じ仕事を2回数えないため）。
    pg_temp のヘルパー関数はセッションローカルなので、ここで作り直す。
    """
    await db.execute(sq.CREATE_CALC_NORMAL_FUNC)
    await db.execute(sq.CREATE_CALC_AREA_FUNC)
    await db.execute(sq.CREATE_OUTWARD_NORMAL_FUNC)
    await db.execute(sq.CREATE_PRIORITY_FUNC)
    await db.execute(sq.CREATE_CONTACT_AREA_FUNC)
    # 高速経路の2関数（2026-08-06）。本番経路（compute_formwork_breakdown）と
    # 同じ顔ぶれを作らないと、ベンチだけ関数未定義で落ちる
    await db.execute(sq.CREATE_IS_AXIS_BOX_FUNC)
    await db.execute(sq.CREATE_FAST_CONTACT_FUNC)
    await db.commit()

    t0 = time.perf_counter()
    rows = (await db.execute(sq.CALC_FACE_CONTACTS, {"project_id": str(project_id)})).all()
    elapsed = time.perf_counter() - t0

    pairs = sum(1 for r in rows if r.other_id is not None)
    faces = len({(r.member_id, r.face_idx) for r in rows})
    undetermined = sum(
        1 for r in rows
        if r.other_id is not None and r.contact_area is not None and float(r.contact_area) < 0
    )
    # 区間演算で解けたペアと SFCGAL 3D交差へ回ったペアの内訳。
    # 秒数だけ見ても「なぜ速い/遅い」が分からないため必ず並べて出す
    fast_pairs = sum(1 for r in rows if getattr(r, "contact_method", None) == "fast")
    slow_pairs = sum(1 for r in rows if getattr(r, "contact_method", None) == "sfcgal")
    return {
        "rows": len(rows),
        "faces": faces,
        "contact_pairs": pairs,
        "fast_pairs": fast_pairs,
        "sfcgal_pairs": slow_pairs,
        "undetermined": undetermined,
        "seconds": elapsed,
        "ms_per_pair": (elapsed / pairs * 1000) if pairs else 0.0,
    }


async def _adopted_total(db: AsyncSession, project_id: UUID) -> float:
    """採用値（契約数量）の合計。ベンチ前後で壊れていないかの目視用。

    ::numeric に上げてから合計する（2026-08-06）。SUM(float8) は加算順序依存で、
    再計算の UPDATE が行の物理配置を変えるだけで最下位ビット（~1e-12）が揺れる。
    実測では部材157件の保存値が2回の再計算でビット単位まで一致しているのに、
    素の SUM だけが不一致で「数量の再現性が壊れている」という偽警告が出ていた。
    数量の物差しが順序でぶれてはいけないので、順序非依存の numeric で合計する。
    """
    row = (await db.execute(text("""
        SELECT COALESCE(SUM(COALESCE(m.formwork_area_sfcgal, m.formwork_area, 0)::numeric), 0)
        FROM members m JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
    """), {"pid": str(project_id)})).first()
    return float(row[0] or 0)


async def benchmark_project(project_id: UUID, probe_only: bool, run_index: int = 1) -> dict:
    async with async_session_maker() as db:
        info = await _counts(db, project_id)
        print(f"\n{'=' * 72}", file=sys.stderr)
        print(f"プロジェクト: {info['name']}  ({project_id})"
              + (f"  [{run_index}回目]" if run_index > 1 else ""), file=sys.stderr)
        print(f"階数 {info['floors']} / 部材 {info['members']}件", file=sys.stderr)
        print("-" * 72, file=sys.stderr)

        result: dict = {"project_id": str(project_id), **info}

        if not probe_only:
            timer = StageTimer(SpatialCalculationServiceV2, STAGES)
            t0 = time.perf_counter()
            with timer:
                pipeline = await SpatialCalculationServiceV2.run_optimized_pipeline(
                    db=db, project_id=project_id, task_id=None, force_recalc=True,
                )
            pipeline_sec = time.perf_counter() - t0

            # 本番タスクは積算式エンジン（書込A）も同一トリガーで回す。
            # 時間上限はこの合計に効くので、ベンチも同じ範囲を測る。
            from src.services.estimation_service import EstimationService
            t1 = time.perf_counter()
            est = await EstimationService.calculate_project(db, project_id)
            est_sec = time.perf_counter() - t1

            result["pipeline_seconds"] = pipeline_sec
            result["estimation_seconds"] = est_sec
            result["total_seconds"] = pipeline_sec + est_sec
            result["stages"] = {
                name: {"label": label, "seconds": timer.elapsed[name], "calls": timer.calls[name]}
                for name, label in STAGES
            }
            result["pipeline_result"] = {
                "net_updated": pipeline.get("net_updated"),
                "formwork_updated": pipeline.get("formwork_updated"),
                "mode": pipeline.get("mode"),
            }
            result["estimation_total_formwork"] = est["summary"]["total_formwork"]

            for name, label in STAGES:
                print(f"  {label:<28} {timer.elapsed[name]:8.2f}秒 "
                      f"({timer.calls[name]}回)", file=sys.stderr)
            print(f"  {'積算式エンジン(書込A)':<28} {est_sec:8.2f}秒", file=sys.stderr)
            print(f"  {'合計（本番タスク相当）':<28} "
                  f"{result['total_seconds']:8.2f}秒", file=sys.stderr)

        probe = await probe_face_contacts(db, project_id)
        result["face_contacts"] = probe
        result["adopted_total"] = await _adopted_total(db, project_id)

        print("-" * 72, file=sys.stderr)
        print(f"  面接触クエリ単体      : {probe['seconds']:.2f}秒", file=sys.stderr)
        print(f"  面数                  : {probe['faces']}", file=sys.stderr)
        print(f"  候補ペア数(行数)      : {probe['rows']}", file=sys.stderr)
        print(f"  接触判定の回数        : {probe['contact_pairs']} "
              f"({probe['ms_per_pair']:.1f} ms/回)", file=sys.stderr)
        print(f"  ├ 区間演算(高速経路)  : {probe['fast_pairs']}", file=sys.stderr)
        print(f"  └ SFCGAL 3D交差       : {probe['sfcgal_pairs']}"
              f"{'  ← 高速経路から外れたペア' if probe['sfcgal_pairs'] else ''}",
              file=sys.stderr)
        print(f"  判定不能(-1)          : {probe['undetermined']}", file=sys.stderr)
        print(f"  採用値合計            : {result['adopted_total']:.2f} m2", file=sys.stderr)
        return result


# 実行ごとにぶれる「秒数」の置き場所。中央値へ畳む対象はここに全部並べる。
# ここに載せ忘れた秒数は runs[0] の値が残るため、**合計と内訳の和が合わなくなる**
# （2026-08-02 是正: 旧版は total_seconds と face_contacts.seconds の2つだけを畳み、
#  pipeline_seconds / estimation_seconds / stages[*].seconds は1回目のままだった）。
_TIME_KEYS: tuple[str, ...] = (
    "total_seconds", "pipeline_seconds", "estimation_seconds",
)

# 同じデータ・同じコードなら実行ごとに変わってはいけない値（数量と回数）。
# 変わったらベンチが数量の揺れを隠していることになるので、畳まずに警告として残す。
_DETERMINISTIC_KEYS: tuple[str, ...] = (
    "adopted_total", "estimation_total_formwork", "members", "floors",
)
_DETERMINISTIC_FC_KEYS: tuple[str, ...] = (
    # fast/sfcgal の内訳も形（面と相手のジオメトリ）だけで決まるので、実行ごとに
    # 変わったら経路の判定が不安定ということ＝警告に出す（2026-08-06）
    "rows", "faces", "contact_pairs", "fast_pairs", "sfcgal_pairs", "undetermined",
)


def aggregate_runs(runs: list[dict]) -> dict:
    """同一プロジェクトの複数回計測を中央値へ畳む。

    なぜ要るか（2026-08-02 実測）: 同じ1階フィクスチャの合計秒が 61.6 / 69.1 / 72.3 秒、
    面接触クエリ単体が 48.5 / 55.3 / 63.2 秒と、同じデータでも実行ごとに ±25% 動く。
    ±20% の線形判定を1回きりの計測で下すと、**基準に選んだ1階が速い側に振れただけで
    「線形でない」と結論してしまう**（実際に1回目の計測でそうなった）。
    ばらつきを潰さずに中央値で比べ、幅（最小〜最大）も併せて残す。

    畳むときの不変条件（2026-08-02 是正）:
      1. 秒数は **すべて** 中央値にする。一部だけ畳むと「全体秒は中央値・内訳は1回目」
         という混在になる（旧実装がこれで、全体秒69.1に対し内訳の和が61.6だった）。
         ⚠ 中央値は指標ごとに別の回から来るので、畳んだ後の内訳の和は全体秒と
           厳密には一致しない。突き合わせたいときは samples の生データを見ること
      2. ms_per_pair は畳んだ秒数から計算し直す（秒と単価が食い違わないようにする）
      3. 数量（採用値・積算合計）と回数は畳まない。実行ごとに違ったら
         `warnings` に出す。数量の再現性はこの製品の生命線なので、
         ベンチが揺れを平均して隠してはいけない
    """
    # 入れ子の dict も複製する。浅いコピーのままだと中央値の書き戻しが
    # runs[0] の実測値を書き換え、「生の実測値を捨てない」約束が静かに破れる
    base = dict(runs[0])
    base["face_contacts"] = dict(runs[0]["face_contacts"])
    if "stages" in base:
        base["stages"] = {k: dict(v) for k, v in runs[0]["stages"].items()}

    def _record(key: str, samples: list[float]) -> float:
        median = statistics.median(samples)
        base.setdefault("samples", {})[key] = {
            "runs": samples, "min": min(samples), "max": max(samples), "median": median,
        }
        return median

    # 1) トップレベルの秒数
    for key in _TIME_KEYS:
        samples = [r[key] for r in runs if r.get(key) is not None]
        if samples:
            base[key] = _record(key, samples)

    # 2) 面接触クエリ単体の秒数
    fc_samples = [r["face_contacts"]["seconds"] for r in runs
                  if r.get("face_contacts", {}).get("seconds") is not None]
    if fc_samples:
        base["face_contacts"]["seconds"] = _record("face_contact_seconds", fc_samples)
        pairs = base["face_contacts"].get("contact_pairs") or 0
        # 秒だけ中央値・単価は1回目、を作らない
        base["face_contacts"]["ms_per_pair"] = (
            base["face_contacts"]["seconds"] / pairs * 1000 if pairs else 0.0
        )

    # 3) 段階別の秒数（内訳）
    for name in base.get("stages", {}):
        samples = [r["stages"][name]["seconds"] for r in runs
                   if name in r.get("stages", {})]
        if samples:
            base["stages"][name]["seconds"] = _record(f"stage:{name}", samples)

    # 4) 変わってはいけない値が変わっていたら黙って捨てずに残す
    warnings: list[str] = []
    for key in _DETERMINISTIC_KEYS:
        values = [r.get(key) for r in runs if r.get(key) is not None]
        if len(set(values)) > 1:
            warnings.append(f"{key} が実行ごとに違う: {values}（数量の再現性が壊れている）")
    for key in _DETERMINISTIC_FC_KEYS:
        values = [r["face_contacts"].get(key) for r in runs
                  if r.get("face_contacts", {}).get(key) is not None]
        if len(set(values)) > 1:
            warnings.append(f"face_contacts.{key} が実行ごとに違う: {values}")
    if warnings:
        base["warnings"] = warnings

    base["run_count"] = len(runs)
    return base


def print_table(results: list[dict]) -> None:
    """階数 × 候補ペア数 × 秒数 の一覧と、階数に対する線形性の判定"""
    print("\n" + "=" * 100)
    print("階数 × 候補ペア数 × 秒数")
    print("=" * 100)
    head = (f"{'階数':>4} {'部材数':>7} {'面数':>7} {'候補ペア':>9} {'3D交差':>8} "
            f"{'接触秒':>8} {'全体秒':>8} {'採用値m2':>11}")
    print(head)
    print("-" * 100)
    for r in results:
        fc = r["face_contacts"]
        print(f"{r['floors']:>4} {r['members']:>7} {fc['faces']:>7} {fc['rows']:>9} "
              f"{fc['contact_pairs']:>8} {fc['seconds']:>8.1f} "
              f"{r.get('total_seconds', float('nan')):>8.1f} {r['adopted_total']:>11.2f}")

    flagged = [r for r in results if r.get("warnings")]
    if flagged:
        print("\n★ 実行ごとに変わってはいけない値が動いた（数量の再現性の問題）")
        print("-" * 100)
        for r in flagged:
            for w in r["warnings"]:
                print(f"{r['floors']:>4}階 {w}")

    spread = [r for r in results if r.get("samples")]
    if spread:
        print("\n計測のばらつき（同じデータの繰り返し実行・中央値で判定する）")
        print("-" * 100)
        for r in spread:
            for key, s in r["samples"].items():
                runs = " / ".join(f"{v:.1f}" for v in s["runs"])
                print(f"{r['floors']:>4}階 {key:<22} {runs}  → 中央値 {s['median']:.1f}秒 "
                      f"(幅 {s['max'] - s['min']:.1f}秒)")

    base = next((r for r in results if r["floors"] == 1), None)
    if base is None or len(results) < 2:
        print("\n（1階の実測が無いため線形判定は行わない）")
        return

    print("\n" + "=" * 100)
    print("線形性の判定（1階の実測 × 階数 の ±20% 以内なら線形とみなす）")
    if base.get("run_count", 1) == 1:
        print("⚠ 1階の基準が1回だけの計測。同じデータでも実行ごとに±25%動く実測がある。"
              "判定を根拠にするなら --repeat 3 以上で測り直すこと")
    print("=" * 100)
    print(f"{'階数':>4} {'指標':<12} {'実測':>10} {'線形予測':>10} {'比':>7}  判定")
    print("-" * 100)
    verdict_all = True
    for r in results:
        n = r["floors"]
        if n == 1:
            continue
        for key, label, getter in (
            ("contact_pairs", "3D交差回数", lambda x: float(x["face_contacts"]["contact_pairs"])),
            ("contact_sec", "接触計算秒", lambda x: float(x["face_contacts"]["seconds"])),
            ("total_sec", "全体秒", lambda x: float(x.get("total_seconds") or 0.0)),
        ):
            actual = getter(r)
            expect = getter(base) * n
            if expect <= 0:
                continue
            ratio = actual / expect
            ok = 0.8 <= ratio <= 1.2
            verdict_all = verdict_all and ok
            print(f"{n:>4} {label:<12} {actual:>10.1f} {expect:>10.1f} "
                  f"{ratio:>6.2f}x  {'線形' if ok else '★線形でない'}")
    print("-" * 100)
    print("総合判定: " + ("線形（階数に比例）" if verdict_all
                          else "★線形でない（下振れ／上振れの内訳は上表を見ること）"))


async def main() -> int:
    parser = argparse.ArgumentParser(description="厳密積算ベンチマーク（多階対応）")
    parser.add_argument("--project", action="append", required=True,
                        help="計測対象プロジェクトID（複数指定可・階数の小さい順に並べる）")
    parser.add_argument("--probe-only", action="store_true",
                        help="面接触クエリだけ測る（積算を回さない＝DBを書き換えない）")
    parser.add_argument("--repeat", type=int, default=1,
                        help="各プロジェクトの計測回数（既定1）。同じデータでも実行ごとに"
                             "±25%動くため、線形判定を根拠にするなら3以上にして中央値で見る")
    parser.add_argument("--json-out", default=None, help="実測値のJSON出力先")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat は1以上")

    # 基準プロジェクトは回帰比較の土台（tests/test_baseline_snapshot.py）なので、
    # 破壊モード（数量を再計算して上書きする）では対象にできない。docstring の
    # 注意書きだけではいずれ事故る（コードで止める）
    if not args.probe_only and any(UUID(p) == BASELINE_PROJECT_ID for p in args.project):
        parser.error(
            f"基準プロジェクト {BASELINE_PROJECT_ID} は数量を上書きするモードでは測れません。"
            "--probe-only を付けるか、別のプロジェクトを指定してください")

    # 開発環境は DEBUG=true でエンジンの echo が入り、SQL 全文が1クエリごとに流れて
    # 実測値が埋もれる（ログ出力そのものも計測ノイズになる）。
    # echo は SQLAlchemy の InstanceLogger がロガーのレベルを迂回して判定するため
    # logging.setLevel では黙らない。エンジンの echo 属性を直接落とすのが唯一効く手。
    # DEBUG 環境変数を落とす方法は config の本番チェック（JWT_SECRET_KEY）に阻まれる。
    # import 時ではなく実行時に落とす（テストから import しても副作用を出さないため）
    engine.echo = False
    os.chdir(BASE_DIR)

    results = []
    for pid in args.project:
        runs = [await benchmark_project(UUID(pid), args.probe_only, i + 1)
                for i in range(args.repeat)]
        results.append(aggregate_runs(runs))

    results.sort(key=lambda r: r["floors"])
    print_table(results)

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fp:
            json.dump(results, fp, ensure_ascii=False, indent=2)
        print(f"\nJSON: {args.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
