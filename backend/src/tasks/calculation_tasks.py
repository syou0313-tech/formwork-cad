# Celery タスク: 計算ジョブ
# 翔理論: バックグラウンドで重い計算を実行しUIフリーズを防止

import asyncio
import logging
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from src.celery_app import celery_app
from src.config import settings
from src.tasks.task_recovery import RecoverableTask

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


async def claim_pending_background_task(db, task_db_id: str | UUID) -> bool:
    """PENDING行を1実行だけRUNNINGへ進める（Celeryの重複配送対策）。"""
    from sqlalchemy import update

    from src.db.models import BackgroundTask, TaskStatus

    claimed_id = (await db.execute(
        update(BackgroundTask)
        .where(BackgroundTask.id == UUID(str(task_db_id)))
        .where(BackgroundTask.status == TaskStatus.PENDING)
        .values(status=TaskStatus.RUNNING)
        .returning(BackgroundTask.id)
    )).scalar_one_or_none()
    await db.commit()
    return claimed_id is not None


async def complete_running_background_task(
    db,
    task_db_id: str | UUID,
    result: dict,
) -> bool:
    """RUNNINGの所有行だけをCOMPLETEDへ進める。中止・終端済み行は触らない。"""
    from sqlalchemy import update

    from src.db.models import BackgroundTask, TaskStatus

    completed_id = (await db.execute(
        update(BackgroundTask)
        .where(BackgroundTask.id == UUID(str(task_db_id)))
        .where(BackgroundTask.status == TaskStatus.RUNNING)
        .values(status=TaskStatus.COMPLETED, result=result, error=None)
        .returning(BackgroundTask.id)
    )).scalar_one_or_none()
    await db.commit()
    return completed_id is not None


async def fail_active_background_task(
    db,
    task_db_id: str | UUID,
    error_message: str,
) -> bool:
    """未終端の自taskだけをFAILEDへ進め、完了・中止結果を保持する。"""
    from sqlalchemy import update

    from src.db.models import BackgroundTask, TaskStatus

    failed_id = (await db.execute(
        update(BackgroundTask)
        .where(BackgroundTask.id == UUID(str(task_db_id)))
        .where(BackgroundTask.status.in_([TaskStatus.PENDING, TaskStatus.RUNNING]))
        .values(
            status=TaskStatus.FAILED,
            error=error_message,
            result={
                "progress": 0,
                "status": "failed",
                "message": f"エラー: {error_message}",
            },
        )
        .returning(BackgroundTask.id)
    )).scalar_one_or_none()
    await db.commit()
    return failed_id is not None


def build_ai_import_task_completion(result: dict) -> tuple[object, str | None, dict]:
    """単頁AI取込のpipeline結果をBackgroundTask終端値へ写像する。

    保存境界後のPARTIALはFAILEDへ潰さず、保存済み事実と復旧情報をそのままUIへ渡す。
    """
    from src.db.models import TaskStatus

    raw_status = result.get("status")
    is_failed = raw_status in ("FAILED", "REJECTED")
    task_status = TaskStatus.FAILED if is_failed else TaskStatus.COMPLETED
    validation = result.get("dimension_validation") or {}
    warnings_list = result.get("warnings") or []
    failure = result.get("error") or "AI解析に失敗しました"

    if raw_status == "REJECTED":
        message = f"取り込みを中止しました: {failure}"
        result_status = "rejected"
    elif is_failed:
        message = f"エラー: {failure}"
        result_status = "failed"
    elif raw_status == "PARTIAL":
        message = result.get("warning") or result.get("message") or "取込データは保存済みです"
        result_status = "partial"
    elif warnings_list:
        message = f"AI解析完了（警告{len(warnings_list)}件）"
        result_status = "warning"
    else:
        message = "AI解析完了"
        result_status = "success"

    warning = result.get("warning")
    if warning is None and validation.get("status") == "WARNING":
        warning = validation.get("message")
    if warning is None and warnings_list:
        warning = warnings_list[0]["message"]

    payload = {
        "progress": 100,
        "message": message,
        "status": result_status,
        "error_code": result.get("error_code"),
        "errors": result.get("errors"),
        "warnings": warnings_list,
        "members_created": result.get(
            "members_created", result.get("extracted_count", 0),
        ),
        "schedule_matched": result.get("schedule_matched", 0),
        "resolved_count": result.get("resolved_count", 0),
        "warning": warning,
        "data_committed": bool(result.get("data_committed", False)),
        "calculation_completed": bool(result.get("calculation_completed", False)),
        "snapshot_id": result.get("snapshot_id"),
        "tiled_import": result.get("tiled_import"),
        "tile_findings": result.get("tile_findings") or [],
        "cost_limit": result.get("cost_limit"),
    }
    task_error = (
        result.get("error_detail") or result.get("error")
        if is_failed
        else None
    )
    return task_status, task_error, payload


async def complete_running_ai_import_task(
    db,
    task_db_id: str | UUID,
    result: dict,
) -> bool:
    """RUNNINGの単頁取込だけを終端し、cancelled/terminalを上書きしない。"""
    from sqlalchemy import update

    from src.db.models import BackgroundTask, TaskStatus

    status, error, payload = build_ai_import_task_completion(result)
    changed = (await db.execute(
        update(BackgroundTask)
        .where(BackgroundTask.id == UUID(str(task_db_id)))
        .where(BackgroundTask.status == TaskStatus.RUNNING)
        .values(status=status, error=error, result=payload)
        .returning(BackgroundTask.id)
    )).scalar_one_or_none()
    await db.commit()
    return changed is not None


def _claim_pending_background_task_once(
    session_factory, task_db_id: str | UUID, *, runner: asyncio.Runner,
) -> bool:
    """claimで開いたpoolを、本処理と同じtask所有loopで利用する。"""
    async def claim() -> bool:
        async with session_factory() as db:
            return await claim_pending_background_task(db, task_db_id)

    return runner.run(claim())


def background_task_update_target(pid: str, rec_id: str | None):
    """background_tasks の更新対象を特定する。task_record_id があれば ID で厳密に特定。

    rec_id が無い場合は **None を返し、呼び出し側は background_tasks を更新しない**。
    旧実装の name-LIKE ("%pid%") フォールバックは `ai-import-batch-{pid}` 等の
    別系統タスク行まで巻き込み、取込の警告・中止マーカーを「計算完了」で
    丸ごと置換していた（2026-06-11 監査で本線は ID 化・2026-08-06 に残存経路の
    破壊を実データで実証: task_record_id なしの手動起動2回が実案件の取込記録を
    2度上書き）。LIKE で書くくらいなら書かない。record 無しの起動（スクリプト
    直呼び・旧形式メッセージ）は celery の戻り値とワーカーログだけを残す。
    """
    from src.db.models import BackgroundTask

    if rec_id:
        return BackgroundTask.id == rec_id
    logger.warning(
        "task_record_id なしで積算タスクが起動されたため "
        f"background_tasks は更新しない (project_id={pid})")
    return None


# 結果に載せる「立体計算できなかった部材」の一覧の上限（文に入れる名前は先頭の数件。残りは件数）
GEOMETRY_FAILED_LIST_LIMIT = 50


def _preparation_warning(base_defaults: dict | None, wall_sync: dict) -> str | None:
    """計算を続けた場合にも、反映できなかった入力とやり直しの必要性を伝える。"""
    failures = []
    if (base_defaults or {}).get("status") == "error":
        failures.append("底盤の既定を適用できませんでした")
    if wall_sync.get("status") == "error":
        failures.append("壁の答えから壁を作れませんでした")
    return "。".join(failures) + "。要再計算です" if failures else None


async def sync_walls_before_calculation(db, project_id: str) -> dict:
    """壁の答えから作る壁を部材へ入れる（`wall_answer_apply.sync_answered_walls`）。失敗は計算を止めずに
    ``{"status": "error"}`` で返す（取引は捨てる。部材は前のまま）"""
    from src.services.wall_answer_apply import sync_answered_walls

    try:
        return await sync_answered_walls(db, project_id)
    except Exception as exc:  # noqa: BLE001 — 計算は続け、結果と要再計算の印に残す
        logger.error("壁の答えから壁を作れませんでした: %s", exc, exc_info=True)
        await db.rollback()
        return {"status": "error", "changed": False, "error": type(exc).__name__}


async def apply_base_slab_defaults_before_calculation(db, project_id: str) -> dict:
    """記号 FS・耐圧スラブの床板に底盤の既定を当てて確定する（`base_slab_defaults`・決定 27）。失敗は計算を止めずに
    ``{"status": "error"}`` で返す（取引は捨てる。部材は前のまま＝今までどおり確かめに回る）"""
    from src.services.base_slab_defaults import apply_base_slab_defaults

    try:
        result = await apply_base_slab_defaults(db, project_id)
        if result.get("changed"):
            await db.commit()
        else:
            await db.rollback()      # 鍵を放す
        return result
    except Exception as exc:  # noqa: BLE001 — 計算は続け、結果に残す
        logger.error("底盤の既定を当てられませんでした: %s", exc, exc_info=True)
        await db.rollback()
        return {"status": "error", "changed": False, "error": type(exc).__name__}


def geometry_failure_message(failed_members: list[dict] | None) -> str | None:
    """立体計算できなかった部材がある時の、結果の文（無ければ None）。

    1 部材の立体差分の失敗では計算を止めない（2026-11-11）。その部材は数量が出ていないので、
    件数と名前を必ず人に見せる（黙って小計から外れた状態にしない）。
    文は取込の警告（W_CALC_MEMBERS_FAILED）と同じものを使う。
    """
    if not failed_members:
        return None
    from src.core.error_codes import user_message
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    return user_message(
        "W_CALC_MEMBERS_FAILED", count=len(failed_members),
        names=SpatialCalculationServiceV2.geometry_failed_names(failed_members))


async def run_legacy_geometry_fallback(
    db: "AsyncSession",
    project_id: UUID | str,
    calculation_started_at: datetime,
    *,
    allow_stale_clear: bool = True,
) -> dict[str, int | bool | str | None]:
    """optimized失敗後のgeometry fallbackを、staleを含む安全な順序で実行する。

    最初のsolid commitより前にstale markerと2D refreshを同じtransactionへ置く。
    したがってsolid生成失敗なら全てrollbackし、後段失敗ならcommit済みのcurrent
    2D/3Dとstale markerが残る。再実行時も同じ導出処理を繰り返せる冪等契約。
    hash保存とstale解除はgeometry・net・formworkの完了後にだけ行う。
    """
    from src.db.queries import spatial_queries as sq
    from src.services.calculation_staleness import clear_stale, mark_stale_if_clear
    from src.services.estimation_service import EstimationService
    from src.services.spatial_calculation_service_v2 import (
        SpatialCalculationServiceV2,
    )

    normalized_project_id = UUID(str(project_id))
    await db.rollback()
    try:
        # optimizedが最初のsolid commit前に失敗すると、その経路で立てたmarkerも
        # rollbackされる。fallback自身が同じmarkerを再度置いてから派生物をcommitする。
        await mark_stale_if_clear(
            db,
            normalized_project_id,
            "フォールバック形状再計算の開始",
            marked_at=calculation_started_at,
        )
        await SpatialCalculationServiceV2.refresh_derived_polygons_for_algorithm(
            db, normalized_project_id,
        )
        # refreshはflushのみ。このcommitでmarker・2D・3Dを一緒に確定する。
        await SpatialCalculationServiceV2.generate_solids(
            db, normalized_project_id,
        )

        n_upd = await SpatialCalculationServiceV2.calculate_net_geometries_optimized(
            db, normalized_project_id,
        )

        # 既存fallback契約: net処理が内部で握り潰したDBエラーのtransactionをリセットし、
        # formwork計算を使用可能なsessionで始める。
        await db.rollback()
        await db.begin()
        # 体積の照合（最適化の経路・取込の経路と同じ部品）。不合格の正味の立体から型枠を計算して、印を下ろし
        # 「計算完了」にしない（2026-11-15・処理担当の洗い出し b4: 最適化の経路が照合で落ちた後、照合の無い
        # この経路が数量を書いて印を下ろしていた）。不合格なら失敗の根拠を残し、印を立てたまま処理を失敗にする
        # （利用者に出る文は、呼ぶ側が投げ直す最適化の経路の失敗の文）
        await SpatialCalculationServiceV2.verify_or_record_failure(db, normalized_project_id)
        f_count = await SpatialCalculationServiceV2.calculate_formwork_areas(
            db, normalized_project_id,
        )

        estimation_ok = True
        estimation_error = None
        try:
            await EstimationService.calculate_project(db, normalized_project_id)
        except Exception as est_err:
            estimation_ok = False
            estimation_error = str(est_err)
            logger.error(f"EstimationService (書込A/fallback) failed: {est_err}")
            # A式のDB例外でtransactionがabortedでも、commit済みのB結果は保持し、
            # hash保存と「A失敗warning」の終端記録を続けられる状態へ戻す。
            await db.rollback()
            await db.begin()

        await db.execute(
            sq.UPDATE_GEOMETRY_HASHES,
            {"project_id": str(normalized_project_id)},
        )
        cache_ineligible_count = int((await db.execute(
            sq.COUNT_GEOMETRY_HASH_INELIGIBLE,
            {"project_id": str(normalized_project_id)},
        )).scalar_one())
        # 立体計算できなかった部材（ほかの部材は計算済み）。印を保存しないので上の件数にも入る
        failed_members = await SpatialCalculationServiceV2.geometry_failed_members(
            db, normalized_project_id,
        )

        stale_cleared = False
        if allow_stale_clear and estimation_ok and cache_ineligible_count == 0:
            stale_cleared = await clear_stale(
                db, normalized_project_id, calculation_started_at,
            )
        await db.commit()
    except Exception:
        # solid失敗時はmarker/refreshも未commit。後段失敗時はcommit済みmarkerを残した
        # まま、現在の未確定transactionだけを破棄してtask失敗へ伝播する。
        await db.rollback()
        raise

    return {
        "net_updated": n_upd,
        "formwork_updated": f_count,
        "estimation_ok": estimation_ok,
        "estimation_error": estimation_error,
        "cache_ineligible_count": cache_ineligible_count,
        "stale_cleared": stale_cleared,
        "geometry_failed_members": failed_members,
    }


# 積算（3D幾何生成＋面単位の接触計算）は部材数に比例して重い。
# 既定（celery_app の soft 300 / hard 600秒）ではなくこのタスク専用の上限を持たせる。
#
# ── なぜ既定では足りないか（測り直しで根拠が変わった経緯を残す）
# 2026-07-31 の初回実測: 159部材で面接触クエリだけ60秒・3D生成込みで既定の300秒を
#   超過し SoftTimeLimitExceeded で FAILED。これが 1800/2100 を入れた元の根拠。
# 2026-08-02 の測り直し: 同規模（157部材）で全体 61.6〜72.3秒。つまり**同じ規模で
#   4〜5倍速い**。食い違いの理由は測った経路が違うこと ——
#   旧測定は run_full_pipeline（座標解決・2D生成を含む取込後の全経路）、
#   新測定は Celery が実際に呼ぶ run_optimized_pipeline ＋ EstimationService。
#   したがって「157部材でも既定300秒で落ちる」は取込直後の全経路の話であり、
#   再計算だけなら既定でも収まる。**規模によらず必ず落ちる、ではない。**
#   それでも専用上限を置くのは、実案件（数百〜千部材）と取込直後の全経路の両方を
#   1つの上限で賄う必要があるため。
#
# ── 上限の根拠（2026-08-02 段階2-4 実測・scripts/benchmark_strict_calc.py）
# 同一階フィクスチャを1/3/5階に積んで本番と同じ経路（run_optimized_pipeline ＋
# EstimationService）を実走した実測値（合計秒は独立した実行の全サンプル）:
#     1階 157部材   3D交差  2,244回   全体 61.6 / 69.1 / 69.3 / 72.3秒（中央値 69.2）
#     3階 471部材   3D交差  6,732回   全体 180.5 / 198.7秒
#     5階 785部材   3D交差 11,220回   全体 353.6 / 429.0秒
# 3D交差の回数は階数に対して厳密に線形（×3 で3倍・×5 で5倍・ばらつきゼロ）。
# 秒数は同じデータ・同じコードでも実行ごとに ±25% 動くため、1回の計測では判定できない。
# 揃った条件で測り直した2巡目は 1階69.3 / 3階198.7 / 5階353.6秒 ＝ 線形（0.96〜1.07倍）。
#
# 上限は最悪サンプル 429.0秒 ÷ 785部材 ＝ 0.55 秒/部材 に
# 安全率2（他タスクとのDB競合を見込む）を掛けて置く:
#     soft 1800秒 ÷ (0.55 × 2) ≒ 1,600部材
# 実測が現行値（1800/2100）を上回る余裕を示したため、数値は動かさない。
# 根拠が「実案件は数百〜千部材だろう」という見込みから上の実測へ変わっただけである。
#
# ⚠ この 1,600部材は「157部材程度の階が約10層」という**分布の前提つき**である。
#    0.55 秒/部材 が成立するのは、接触・減算の相手を「立体の外接箱が交わる部材」に
#    絞っているからで（&&&・GiST nd 索引）、部材数そのものに比例するからではない。
#    段階2（2026-08-02）は相手を同一階に閉じ、全階が同じ高さの帯に重なっていた頃の
#    二乗の増え方（段階2以前の再現: 1階2,460 → 3階22,140(9.00x) → 5階61,500(25.00x)）を止めた。
#    2026-11-11 から高さの違う階の部材とも判定する（spatial_queries.floor_pair_sql）。増えるのは
#    階の境目で実際に接する・重なる組（上の階に登録した梁と下の階の柱・壁など）だけで、
#    高さが同じ階どうし（未設定で積み重なった案件）は判定しないので二乗には戻らない。
#    隔離 DB の合成 5 階（516 部材・柱・壁・梁・床板）の実測: 本番と同じ run_optimized_pipeline が
#    判定あり 130.1 秒・判定なし 125.0 秒・変更前 102.2/107.9 秒（0.25 秒/部材。秒数は ±25% 動く）。
#    記録は docs/verification/2026-11-11-quantity-options/engine-fixes-report.md。
#    大スパン工場・大規模平屋のように**1階へ1,600部材が載る案件は、この単価では
#    見積もれず 1800秒では解けない**。判断は「部材数」ではなく「階あたり部材数」で行う。
#
# ⚠ 実際に人が待てる上限は、この時間制限ではなく**画面側の待ち時間**で決まる。
#    厳密積算の起動経路は frontend/src/components/Sidebar.tsx の自前ポーリングで、
#    2026-08-02 に上限をサーバの hard time_limit と同じ35分へ揃え、打ち切り時は
#    spatialCalcApi.cancelTask を呼ぶようにした（旧値10分だと7階付近で画面だけが
#    先に落ち、サーバは走り続けてワーカー枠を占有していた）。
#    ここを上げるときは Sidebar.tsx 側も必ず一緒に見ること。
#
# 詰まったタスクがワーカー枠を占有する副作用について:
#    ⚠ 積算タスクには停滞検知が繋がっていない。5分無更新の停滞検知（STALL_MS）と
#      中止ボタンを持つのは frontend/src/services/importTaskWatcher.ts で、これを
#      使っているのは AI取込（ImportWizard / AIVisionImportPanel）だけである。
#      積算の2経路（Sidebar.tsx / hooks/useCalculation.ts）は自前ポーリングで、
#      人が能動的に止める手段は上記のタイムアウト時 cancelTask しか無い。
#      「停滞検知があるから安心」という前提で上限を上げないこと。
#    進捗は階単位で更新する（型枠面積の段階を階ごとに分割・spatial_calculation_service_v2）。
#    5階の実測ではこの段階だけで286〜344秒かかり、分割前は無更新のままだった。
#
# ── 2026-11-11: 上限を設定 CALCULATION_TASK_TIME_LIMIT_SECONDS（既定 24 時間＝実質なし）にした
#    翔さん「今の所は時間の制限は設けません。実行出来る様にして下さい」。実務の構造図（伏図 6 枚・
#    約 1,800 部材）は、2 階ぶん 904 部材で 18 分 47 秒かかり、30 分に収まらなかった（上の「1 階へ多くの
#    部材が載る案件は解けない」に当たる規模）。Celery は処理ごとの「上限なし」を指定できない
#    （None は全体の既定 5 分へ戻る）ので 24 時間を置く。取込（IMPORT_TASK_TIME_LIMIT_SECONDS）と同じ形。
#    画面（Sidebar.tsx）は 35 分での打ち切りをやめ、進捗が変わらなくなった時だけ知らせる。
#    人が止める手段は画面の「積算を中止」（cancelTask。2026-08 の S10 で追加済み）。
#    計算の間は CALCULATION_PROGRESS_NOTE_INTERVAL_SECONDS ごとに経過を進捗へ書く（下の keep_noting）。
@celery_app.task(bind=True, name="calculate_project_geometries", base=RecoverableTask,
                 soft_time_limit=settings.CALCULATION_TASK_TIME_LIMIT_SECONDS,
                 time_limit=settings.CALCULATION_TASK_TIME_LIMIT_SECONDS + 60)
def calculate_project_geometries(
    self,
    project_id: str,
    force_recalc: bool = False,
    task_record_id: str | None = None,
):
    """
    プロジェクトの3D幾何計算をバックグラウンドで実行

    翔理論 Phase 1: パフォーマンス改善版
    - 最適化パイプライン使用（バッチ計算・キャッシュ戦略）
    - 進捗サービス連携
    - エラー時のフォールバック

    Args:
        project_id: プロジェクトID
        force_recalc: キャッシュを無視して強制再計算
    """
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from src.config import settings
    from src.services.calculation_staleness import (
        clear_stale,
        is_stale,
        mark_stale_if_clear,
    )
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    from src.services.progress_service import ProgressService
    from src.services.task_progress import NullProgressReporter, TaskProgressReporter

    # タスクIDを生成（進捗追跡用）
    task_id = f"celery-{self.request.id}" if self.request.id else f"calc-{project_id}"
    logger.info(f"Starting optimized calculation for project: {project_id} (task_id: {task_id})")

    def update_celery_state(*, state: str, meta: dict) -> None:
        """結果backendの一時障害で、DB上の業務結果まで失敗へ倒さない。"""
        try:
            self.update_state(state=state, meta=meta)
        except Exception:
            logger.warning("Celery result state update failed", exc_info=True)

    async def run_optimized_calculation(
        db: AsyncSession,
        calculation_started_at: datetime,
        reporter,
        wall_sync: dict,
        base_defaults: dict | None = None,
    ) -> dict:
        preparation_warning = _preparation_warning(base_defaults, wall_sync)
        if preparation_warning:
            # 別経路へ切り替える前・処理が止まる前にも印を残す。元の入力変更理由は上書きしない。
            await mark_stale_if_clear(
                db, project_id, preparation_warning, marked_at=calculation_started_at,
            )
            await db.commit()
        try:
            result = await SpatialCalculationServiceV2.run_optimized_pipeline(
                db=db,
                project_id=UUID(project_id),
                task_id=task_id,
                # 壁の答えで部材を変えた時は、幾何のキャッシュで素通りさせない
                # 底盤の既定を当てた時も同じ（区分の順序が変わり、隣の梁・壁の切り方が変わる）
                force_recalc=(force_recalc or bool(wall_sync.get("changed"))
                              or bool((base_defaults or {}).get("changed"))),
                calculation_started_at=calculation_started_at,
                # B系統だけでmarkerを下ろさず、A系統成功後にだけ下ろす。
                defer_stale_clear=True,
            )
            logger.info(f"Optimized pipeline completed: {result}")

            # 特殊型枠等で唯一の値を持つA式も、B幾何と同じtriggerで更新する。
            from src.services.estimation_service import EstimationService

            await reporter.report("ESTIMATION", 97, "積算式の数量を計算中...")
            try:
                estimation = await EstimationService.calculate_project(
                    db, UUID(project_id),
                )
                result["estimation_a"] = {
                    "total_formwork": estimation["summary"]["total_formwork"],
                    "calculated": len(estimation.get("results", [])),
                }
                logger.info(
                    f"EstimationService (書込A) completed: {result['estimation_a']}")
            except Exception as estimation_error:
                # Bは各段階でcommit済み。Aの未確定変更とaborted transactionだけを
                # 捨て、完了warningとerror detailを同じtask行へ確定できるようにする。
                await db.rollback()
                logger.error(f"EstimationService (書込A) failed: {estimation_error}")
                # cache hitはB pipelineが再計算markerを立てる前にreturnするため、
                # clean案件でもA失敗の事実をDBへ残す。既存・並行の入力変更markerは
                # mark_stale_if_clearのNULL条件で上書きしない。
                await mark_stale_if_clear(
                    db,
                    project_id,
                    "A式の積算に失敗（B系統のみ完了・要再計算）",
                    marked_at=calculation_started_at,
                )
                await db.commit()
                result["estimation_a"] = {"error": str(estimation_error)}

            result["wall_answers"] = wall_sync
            result["base_slab_defaults"] = base_defaults
            estimation_error = (result.get("estimation_a") or {}).get("error")
            if estimation_error:
                result["stale_cleared"] = False
                logger.warning("積算式(書込A)が失敗したため要再計算の印は下ろさない")
            elif preparation_warning:
                result["stale_cleared"] = False
                logger.warning(preparation_warning)
            elif result.get("skipped"):
                result["stale_cleared"] = False
                logger.info("キャッシュヒットのため要再計算の印は下ろさない")
            elif result.get("cache_ineligible_count", 0) > 0:
                result["stale_cleared"] = False
                logger.warning(
                    "parameterと整合しない形状が残るため要再計算の印は下ろさない "
                    f"(count={result['cache_ineligible_count']})")
            else:
                cleared = await clear_stale(db, project_id, calculation_started_at)
                await db.commit()
                result["stale_cleared"] = cleared
                if not cleared and await is_stale(db, project_id):
                    logger.info(
                        "計算中に入力が変わったため要再計算の印を残した "
                        f"(project={project_id})")
        except Exception as calc_error:
            logger.error(f"Optimized calculation failed: {calc_error}")
            logger.info("Falling back to legacy pipeline...")
            await reporter.report("FALLBACK", 5, "別の計算経路で再試行中...")
            try:
                fallback_result = await run_legacy_geometry_fallback(
                    db, project_id, calculation_started_at,
                    allow_stale_clear=not preparation_warning,
                )
            except Exception as fallback_error:
                logger.error(f"Fallback also failed: {fallback_error}")
                raise calc_error

            estimation_ok = bool(fallback_result["estimation_ok"])
            estimation_error = fallback_result.get("estimation_error")
            cache_ineligible_count = int(
                fallback_result.get("cache_ineligible_count", 0),
            )
            failed_members = list(fallback_result.get("geometry_failed_members") or [])
            if not estimation_ok:
                result_status = "warning"
                message = (
                    "B系統の幾何計算は完了しましたが、A式の積算に失敗しました。"
                    "要再計算です（フォールバック）"
                )
            elif failed_members:
                result_status = "warning"
                message = geometry_failure_message(failed_members)
            elif cache_ineligible_count > 0:
                result_status = "warning"
                message = (
                    "フォールバック計算は完了しましたが、形状の不整合が残っています。"
                    "要再計算です"
                )
            else:
                result_status = "success"
                message = "計算完了（フォールバック）"
            if preparation_warning:
                message = preparation_warning if result_status == "success" else f"{message} {preparation_warning}"
                result_status = "warning"

            task_result = {
                "progress": 100,
                "message": message,
                "status": result_status,
                "mode": "legacy_fallback",
                "estimation_a": (
                    {"status": "success"}
                    if estimation_ok else {"error": estimation_error}
                ),
                "stale_cleared": bool(fallback_result.get("stale_cleared")) and not preparation_warning,
                "cache_ineligible_count": cache_ineligible_count,
                "geometry_failed_count": len(failed_members),
                "geometry_failed_members": failed_members[:GEOMETRY_FAILED_LIST_LIMIT],
                "wall_answers": wall_sync,
                "base_slab_defaults": base_defaults,
            }
            if task_record_id is not None:
                completed = await complete_running_background_task(
                    db, task_record_id, task_result,
                )
                if not completed:
                    logger.info(
                        "積算taskは中止または終端済みのためfallback完了を書き込まない: %s",
                        task_record_id,
                    )
            else:
                # legacy配送は業務transactionだけを確定し、task台帳へ書かない。
                await db.commit()

            update_celery_state(
                state="SUCCESS",
                meta={"status": message, "progress": 100},
            )
            return {
                "status": result_status,
                "project_id": project_id,
                "mode": "legacy_fallback",
                "net_updated": fallback_result["net_updated"],
                "formwork_updated": fallback_result["formwork_updated"],
                "estimation_ok": estimation_ok,
                "estimation_error": estimation_error,
            }

        estimation_error = (result.get("estimation_a") or {}).get("error")
        cache_ineligible_count = int(result.get("cache_ineligible_count", 0))
        failed_members = list(result.get("geometry_failed_members") or [])
        if estimation_error:
            result_status = "warning"
            message = (
                "B系統の幾何計算は完了しましたが、A式の積算に失敗しました。"
                "要再計算です"
            )
        elif failed_members:
            result_status = "warning"
            message = geometry_failure_message(failed_members)
        elif cache_ineligible_count > 0:
            result_status = "warning"
            message = (
                "幾何計算は完了しましたが、形状の不整合が残っています。要再計算です"
            )
        else:
            result_status = "success"
            message = "計算完了"
        if preparation_warning:
            message = preparation_warning if result_status == "success" else f"{message} {preparation_warning}"
            result_status = "warning"

        task_result = {
            "progress": 100,
            "message": message,
            "status": result_status,
            "execution_time_ms": result.get("execution_time_ms"),
            "mode": result.get("mode", "optimized"),
            "estimation_a": result.get("estimation_a"),
            "stale_cleared": bool(result.get("stale_cleared")),
            "cache_ineligible_count": cache_ineligible_count,
            "geometry_failed_count": len(failed_members),
            "geometry_failed_members": failed_members[:GEOMETRY_FAILED_LIST_LIMIT],
            "wall_answers": wall_sync,
            "base_slab_defaults": base_defaults,
        }
        if task_record_id is not None:
            completed = await complete_running_background_task(
                db, task_record_id, task_result,
            )
            if not completed:
                logger.info(
                    "積算taskは中止または終端済みのため完了を書き込まない: %s",
                    task_record_id,
                )
        else:
            await db.commit()

        update_celery_state(
            state="SUCCESS",
            meta={
                "status": message,
                "progress": 100,
                "cache_hit": bool(result.get("skipped")),
                "execution_time_ms": result.get("execution_time_ms"),
            },
        )
        return {
            "status": result_status,
            "project_id": project_id,
            "result": result,
        }

    async def run_task_lifecycle() -> dict:
        async_db_url = settings.DATABASE_URL.replace(
            "postgresql://", "postgresql+asyncpg://",
        )
        engine = create_async_engine(async_db_url)
        async_session = None
        progress_engine = None
        try:
            async_session = sessionmaker(
                engine, class_=AsyncSession, expire_on_commit=False,
            )
            async with async_session() as db:
                if task_record_id is not None:
                    claimed = await claim_pending_background_task(db, task_record_id)
                    if not claimed:
                        logger.warning(
                            "積算taskはPENDINGでないため重複・中止・終端配送を無視: %s",
                            task_record_id,
                        )
                        return {"status": "ignored", "project_id": project_id}

                # claimは重複配送を防ぐ。強制終了後の回収はRecoverableTaskの所有ロックと
                # 心拍を使い、処理担当の起動時・定期のtask_recoveryが中断にする。
                update_celery_state(
                    state="PROGRESS",
                    meta={"status": "計算開始", "progress": 0},
                )
                reporter = NullProgressReporter()
                if task_record_id is not None:
                    # pg_temp functions belong to the business connection. Keep
                    # progress commits in a separate pool, as the import worker does.
                    progress_engine = create_async_engine(async_db_url)
                    progress_sessions = sessionmaker(
                        progress_engine, class_=AsyncSession, expire_on_commit=False,
                    )
                    reporter = TaskProgressReporter(progress_sessions, UUID(str(task_record_id)))

                async def report_geometry(progress):
                    # B completion is intermediate; A still has to run.
                    phase = "GEOMETRY_COMPLETE" if progress.phase == "COMPLETED" else progress.phase
                    await reporter.report(phase, min(95, progress.percent), progress.message)

                async def keep_noting():
                    # 1 つの段（種類ごとの差分・階ごとの面の計算・積算式）が何分も続く間も、経過を進捗へ書く。
                    # 画面は実況（ai_note）の変化も進捗として数えるので、計算の途中で「止まった」と出ない。
                    # 処理担当が止まれば、この書込も止まる（画面はその時だけ知らせる）
                    loop = asyncio.get_running_loop()
                    started = loop.time()
                    interval = max(5, int(settings.CALCULATION_PROGRESS_NOTE_INTERVAL_SECONDS))
                    while True:
                        await asyncio.sleep(interval)
                        elapsed = int(loop.time() - started)
                        await reporter.note(
                            f"計算を続けています（{elapsed // 60}分{elapsed % 60:02d}秒経過）")

                # 壁の区間への答え（案件の設定 wall_answers）から作る壁を、形の計算の前に部材として入れる
                # （段A の A-3・2026-11-19）。開始の時刻より前に確定するので、ここで立った要再計算の印は
                # この計算が成功すれば下りる。失敗は計算を止めずに結果へ残し、印を下ろさない（答えが効いていない）
                await reporter.report("WALL_ANSWERS", 1, "壁の答えから壁を作っています...")
                # 記号 FS・耐圧スラブの床板は、人の答えを待たずに底盤の既定を当てる（決定 27・板 T-D0）
                base_defaults = await apply_base_slab_defaults_before_calculation(db, project_id)
                wall_sync = await sync_walls_before_calculation(db, project_id)
                calculation_started_at = datetime.utcnow()
                await reporter.report("STARTED", 1, "計算を開始しています...")
                noting = asyncio.create_task(keep_noting())
                try:
                    with ProgressService.observe(task_id, report_geometry):
                        return await run_optimized_calculation(db, calculation_started_at, reporter, wall_sync,
                                                               base_defaults)
                finally:
                    noting.cancel()
                    try:
                        await noting
                    except (asyncio.CancelledError, Exception):
                        pass
        except Exception as task_error:
            logger.error(f"Background calculation failed: {task_error}")
            update_celery_state(
                state="FAILURE",
                meta={"status": f"エラー: {task_error}"},
            )
            if task_record_id is not None and async_session is not None:
                try:
                    async with async_session() as failure_db:
                        await fail_active_background_task(
                            failure_db, task_record_id, str(task_error),
                        )
                except Exception:
                    logger.error("Failed to update calculation error status", exc_info=True)
            raise
        finally:
            # createからdisposeまでを同じasyncio.run内に閉じ、loop跨ぎとpool残留を防ぐ。
            try:
                if progress_engine is not None:
                    await progress_engine.dispose()
            except Exception:
                logger.warning("Progress pool cleanup failed; business result preserved", exc_info=True)
            finally:
                await engine.dispose()

    result = asyncio.run(run_task_lifecycle())
    logger.info(f"Background calculation completed for project: {project_id}")
    return result


@celery_app.task(bind=True, name="export_project_excel")
def export_project_excel(self, project_id: str, output_path: str):
    """
    プロジェクトのExcelエクスポートをバックグラウンドで実行
    """
    import asyncio

    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from src.config import settings
    from src.services.export_service import ExportService

    logger.info(f"Starting Excel export for project: {project_id}")

    try:
        self.update_state(state='PROGRESS', meta={'status': 'Excel生成中', 'progress': 50})

        engine = create_async_engine(settings.database_url)
        async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        async def run_export():
            async with async_session() as db:
                result = await ExportService.export_to_excel(db, UUID(project_id))
                return result

        result = asyncio.run(run_export())
        self.update_state(state='PROGRESS', meta={'status': '完了', 'progress': 100})
        logger.info(f"Excel export completed for project: {project_id}")
        return {'status': 'success', 'path': str(result)}

    except Exception as e:
        logger.error(f"Excel export failed: {e}")
        self.update_state(state='FAILURE', meta={'status': f'エラー: {str(e)}'})
        raise


# AI単頁は大判JWWでoverview＋最大12タイルを逐次解析する。通常図面にも同じtaskを使う。
# 上限は単頁・一括・頁の判定とも設定 IMPORT_TASK_TIME_LIMIT_SECONDS（既定 24 時間＝実質なし）。
# 2026-11-11 までは 60 分（頁の判定は 15 分）で、1 頁 8〜10 分の読取が 7 頁目あたりで打ち切られていた。
@celery_app.task(bind=True, name="import_ai_layout", base=RecoverableTask,
                 soft_time_limit=settings.IMPORT_TASK_TIME_LIMIT_SECONDS,
                 time_limit=settings.IMPORT_TASK_TIME_LIMIT_SECONDS + 60)
def import_ai_layout_task(
    self,
    project_id: str,
    floor_id: str,
    file_path: str,
    use_mock: bool = False,
    page: int = 1,
    task_db_id: str | None = None,
    mode: str = "replace",
    preserve_file: bool = False,
    drawing_id: str | None = None,
    jww_selection: dict | None = None,
):
    """
    AI図面解析をバックグラウンドで実行

    ファイルはtempに保存済み。パイプラインを実行してDBに部材を登録する。
    page: PDF・複数ページTIFFで解析するページ番号（JWWは1固定）
    drawing_id: 保管済み図面から取り込んだ場合の図面ID（部材の出所として記録・3-3）
    """
    import asyncio
    import os

    from sqlalchemy import select, update
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from src.config import settings
    from src.db.models import BackgroundTask, Project, TaskStatus
    from src.services.import_pipeline_service import ImportPipelineService

    logger.info(f"Starting AI import for project: {project_id}, floor: {floor_id}")

    engine = None
    progress_engine = None  # finally での dispose 用（作成前の例外でも参照可能に）
    # claimが開いたasyncpg接続を本処理で再利用するため、loopはtask全体で共有する。
    # エラー記録・disposeまで同じloopに閉じ、次の配送へ接続を持ち越さない。
    runner = asyncio.Runner()
    # task_db_id無しの旧形式呼出は自分だけが入力を所有する。task行がある場合は、
    # PENDING→RUNNINGのclaimに成功した配送だけが一時入力を削除できる。
    owns_temporary_input = task_db_id is None
    try:
        self.update_state(state='PROGRESS', meta={'status': 'AI解析中', 'progress': 10})

        # 非同期DB接続
        async_db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
        engine = create_async_engine(async_db_url)
        async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        # publish成功後の応答喪失ではAPI側にも例外が見える。APIの同期fallbackと
        # workerを両方走らせず、PENDING行を原子的に取得できた1実行だけが原本を読む。
        if task_db_id:
            if not _claim_pending_background_task_once(
                async_session, task_db_id, runner=runner,
            ):
                logger.warning(
                    "AI import task was not PENDING; duplicate/cancelled delivery ignored: %s",
                    task_db_id,
                )
                return {"status": "ignored", "project_id": project_id}
            owns_temporary_input = True

        # claim後にだけ原本を読む。APIが先にFAILEDへ終端した配送はここへ来ず、
        # API側が安全に一時ファイルを回収できる。
        with open(file_path, "rb") as f:
            content = f.read()

        # 進捗レポーター（WS-C）: 業務トランザクションと別セッションで
        # background_tasks 行へ即時反映する。UI は同じ行を2秒毎ポーリング済み。
        #
        # ⚠ 専用 engine が必須（同一 engine の共有は不可・2026-07-31 実機スモークで検出）:
        # 空間計算は pg_temp 関数（コネクションローカル）に依存しており、
        # レポーターが同じプールのコネクションを奪うとパイプラインの後続文が
        # 別コネクションに載り替わり「schema "pg_temp" does not exist」で死ぬ
        from src.services.task_progress import TaskProgressReporter
        # 費用の記録（ai_spend）も同じ専用 engine に書く。進捗の行が無い呼出しでも要るので、必ず作る
        progress_engine = create_async_engine(async_db_url)
        spend_sessions = sessionmaker(progress_engine, class_=AsyncSession, expire_on_commit=False)
        reporter = (
            TaskProgressReporter(
                sessionmaker(progress_engine, class_=AsyncSession, expire_on_commit=False),
                UUID(task_db_id),
            ) if task_db_id else None
        )

        async def run_import():
            # 投入後無音の根治: 実行開始を即座に RUNNING で可視化する
            if reporter:
                await reporter.report("START", 3, "解析を開始しました")

            async with async_session() as db:
                self.update_state(
                    state='PROGRESS',
                    meta={'status': 'パイプライン実行中', 'progress': 30},
                )

                from src.services.ai_spend import AISpendGuard
                org_id = None if use_mock else (await db.execute(
                    select(Project.organization_id).where(Project.id == UUID(project_id)))).scalar_one_or_none()
                kwargs = {}
                if jww_selection:
                    from src.services.jww_selection import JwwSelection
                    kwargs["jww_regions"] = JwwSelection.model_validate(jww_selection).checked(content)
                result = await ImportPipelineService.run_import_pipeline(
                    db=db,
                    project_id=UUID(project_id),
                    image_data=content,
                    **kwargs,
                    floor_id=UUID(floor_id),
                    use_mock=use_mock,
                    page=page,
                    mode=mode,
                    drawing_id=UUID(drawing_id) if drawing_id else None,
                    progress=reporter,
                    spend=AISpendGuard(
                        spend_sessions, org_id, project_id=UUID(project_id), run_id=task_db_id,
                    ) if org_id is not None else None,
                )

                # BackgroundTask テーブルを更新
                # 対象は task_db_id で一意特定する（旧実装の name 一致更新は
                # 同名の過去タスク行まで巻き込み、かつパイプラインの実キー
                # extracted_count でなく存在しない members_created を読んで常に0だった）
                #
                # 結果契約（WS-B・2026-07-30。既存キーは全維持＝旧UIポーリング互換）:
                # - REJECTED（受け入れ検証ゲート却下・DB無傷）→ FAILED + result.status="rejected"
                # - 警告あり成功 → COMPLETED + result.status="warning"
                #   （「AI解析完了」と同じ顔をさせない）
                # - クリーン成功 → COMPLETED + result.status="success"
                if task_db_id:
                    await complete_running_ai_import_task(
                        db, task_db_id, result,
                    )
                else:
                    # task_db_id無しの旧形式配送はbackground_tasksを更新しないが、
                    # パイプラインが残した監査ログ等の業務変更はここで確定する。
                    await db.commit()

                # 取込の後の合図: 壁の帯の材料（取込の頁の対応）が変わり得るので、要る時だけ図面の文字の読み直しを
                # 1 回頼む（失敗しても取込の結果は変えない・2026-11-18 残作業 03 §4 の 3 の後半）
                from src.services.watches.drawing_words import request_rereading

                await request_rereading(db, UUID(project_id))
                return result

        result = runner.run(run_import())

        logger.info(f"AI import completed for project: {project_id}")
        return {"status": "success", "project_id": project_id, "result": str(result)}

    except Exception as e:
        logger.error(f"AI import failed: {e}")
        task_error = e
        # BackgroundTask 行を FAILED で終端させる。run_import の外へ抜ける例外
        # （tmp消失の open 失敗・SoftTimeLimitExceeded・DB接続断）では行が PENDING の
        # まま残り、フロントのポーリングが実エラーを表示できず10分タイムアウトしていた
        if task_db_id:
            try:
                async def mark_failed():
                    # 表示は日本語のコード文言・生の例外詳細は error 列へ（P6・WS-A）
                    from src.core.error_codes import classify_exception, user_message
                    code = classify_exception(task_error)
                    url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
                    failure_engine = create_async_engine(url)
                    session_factory = sessionmaker(
                        failure_engine, class_=AsyncSession, expire_on_commit=False,
                    )
                    try:
                        async with session_factory() as db:
                            await db.execute(
                                update(BackgroundTask)
                                .where(BackgroundTask.id == UUID(task_db_id))
                                .where(BackgroundTask.status.in_([
                                    TaskStatus.PENDING, TaskStatus.RUNNING,
                                ]))
                                .values(
                                    status=TaskStatus.FAILED,
                                    error=str(task_error),
                                    result={
                                        "progress": 0,
                                        "message": f"エラー: {user_message(code)}",
                                        "status": "failed",
                                        "error_code": code,
                                    },
                                )
                            )
                            await db.commit()
                    finally:
                        await failure_engine.dispose()

                runner.run(mark_failed())
            except Exception as mark_err:
                logger.error(f"BackgroundTask FAILED 更新に失敗: {mark_err}")
        else:
            logger.warning(
                "task_db_idなしの旧形式AI取込配送のため "
                "background_tasksは更新しません",
            )
        self.update_state(state='FAILURE', meta={'status': f'エラー: {str(e)}'})
        raise
    finally:
        # 進捗レポーター専用 engine の回収（異常経路でも接続を残さない）
        if progress_engine is not None:
            try:
                runner.run(progress_engine.dispose())
            except Exception:
                pass
        if engine is not None:
            try:
                runner.run(engine.dispose())
            except Exception:
                pass
        runner.close()
        # 成否によらず一時ファイルを回収（異常時の残留が同名衝突・容量圧迫の温床）。
        # 保管済み図面（preserve_file=True）は再利用資産のため削除しない
        if owns_temporary_input and not preserve_file:
            try:
                os.remove(file_path)
            except OSError:
                pass


@celery_app.task(bind=True, name="classify_drawing_pages", base=RecoverableTask,
                 soft_time_limit=settings.IMPORT_TASK_TIME_LIMIT_SECONDS,
                 time_limit=settings.IMPORT_TASK_TIME_LIMIT_SECONDS + 60)
def classify_drawing_pages_task(self, project_id: str, drawing_id: str, task_db_id: str):
    """保管済み図面の全頁の役割（伏図/符号表/立面・断面/詳細/表紙/その他）をAI判定する。

    WS-E（2026-07-31）一括取込の第0段。結果は Drawing.page_roles と
    background_tasks.result に保存し、UIが初期値として表示する
    （人間の修正が常に勝つ＝分類は既定値であって固定でない）。
    文字精読が不要なため flash・100dpi で呼びコストを抑える。
    """
    import asyncio

    from sqlalchemy import select, update
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from src.config import settings
    from src.db.models import BackgroundTask, Drawing, TaskStatus
    from src.services.ai_spend import AISpendGuard, bind_spend
    from src.services.ai_vision_service import AIVisionService
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.drawing_service import DrawingService
    from src.services.drawing_text_reading import (
        ROLE_PLAN, classify_title, floor_elevations, page_title, title_floors,
    )
    from src.services.drawing_text_reading import level_notes as read_level_notes
    from src.services.import_pipeline_service import ImportPipelineService
    from src.services.settings_service import SettingsService
    from src.services.task_progress import TaskProgressReporter

    logger.info(f"Classifying drawing pages: project={project_id} drawing={drawing_id}")
    async_db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url)
    session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    progress_engine = create_async_engine(async_db_url)
    progress_sessions = sessionmaker(progress_engine, class_=AsyncSession, expire_on_commit=False)
    reporter = TaskProgressReporter(progress_sessions, UUID(task_db_id))

    async def run() -> dict:
        async with session_factory() as db:
            # Celeryは少なくとも1回配送なので、分類API呼出し1回につきDB行を
            # claimした1配送だけがAI課金とpage_roles更新を実行する。
            if not await claim_pending_background_task(db, task_db_id):
                logger.warning(
                    "Page classification task was not PENDING; "
                    "duplicate/cancelled delivery ignored: %s",
                    task_db_id,
                )
                return {"ignored": True}

            drawing = (await db.execute(
                select(Drawing).where(Drawing.id == UUID(drawing_id),
                                      Drawing.project_id == UUID(project_id))
            )).scalar_one_or_none()
            if drawing is None:
                raise ValueError("指定の図面が見つかりません")
            content, page_count = await DrawingService.validated_content(db, drawing)

            from sqlalchemy import text as sql_text
            org_row = (await db.execute(
                sql_text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": project_id})).first()
            api_key = await SettingsService.get_drawing_ai_api_key(db, org_row[0] if org_row else None)
            model_pro, model_flash = (await SettingsService.get_ai_models(db, org_row[0])
                                      if org_row else (None, None))
            # on_status: 429待機・モデル切替の実況を進捗カードへ（2026-08-06 S5）
            ai = AIVisionService(api_key=api_key, model_pro=model_pro,
                                 model_flash=model_flash, on_status=reporter.note)
            spend = AISpendGuard(progress_sessions, org_row[0], project_id=UUID(project_id),
                                 run_id=task_db_id, purpose="classify") if org_row else None
            bind_spend(ai, spend)

            # TIFF も複数ページを持てるため、MIME ではなく保管時に検証した
            # Drawing.page_count を正典にする。
            pages: list[dict] = []
            level_notes_found: dict = {}
            for p in range(1, page_count + 1):
                await reporter.report(
                    "CLASSIFY", 5 + int(p / page_count * 90),
                    f"{p}/{page_count}頁目の種類を判定しています",
                    extra={"current_page": p, "total_pages": page_count, "pages": pages})
                # 図面に文字が入っていれば、図枠の図名（「2階伏図」「柱リスト」など）で決める。
                # AI へ画像を送らずに済み、すぐ終わる。図名から決まらない頁だけ AI に判定させる
                words = await asyncio.to_thread(
                    ImportPipelineService._extract_pdf_text_evidence, content, p, True)
                title = page_title(words) if words else None
                title_role, title_floor = classify_title(title)
                if title_role is not None:
                    entry = {"page": p, "role": title_role, "title": title, "floor_label": title_floor,
                             "confidence": 0.95, "ok": True, "source": "title_text"}
                    if title_role == ROLE_PLAN:
                        level_notes_found.update(read_level_notes(words))
                        floors_in_title = title_floors(title)
                        if len(floors_in_title) > 1:
                            # 1 枚に 2 つの伏図・複数の階に共通の伏図。最初の階を候補にし、確度を下げて人に確かめてもらう
                            entry["confidence"] = 0.6
                            entry["floor_labels"] = floors_in_title
                    pages.append(entry)
                    continue
                png, mime, _meta = await asyncio.to_thread(
                    DrawingPreprocessService.prepare_image,
                    content,
                    page=p,
                    dpi=100,
                    validated_page_count=page_count,
                )
                if spend is not None:
                    spend.start_page(p)
                res = await ai.classify_page(png, mime_type=mime)
                ok = bool(res.get("success"))
                entry = {
                    "page": p,
                    "role": res.get("page_type") or "OTHER",
                    "title": res.get("title"),
                    "floor_label": res.get("floor_label"),
                    "confidence": res.get("confidence", 0.0),
                    "ok": ok,
                }
                if not ok:
                    # 判定できなかった頁を「その他」と同じ顔で出さない。
                    # レート制限などで落ちた伏図がスキップ既定に紛れると、階まるごと
                    # 数量から消える（実測: 無料枠の 429 で 8頁中3頁が判定不能になった）
                    # gemini_service 側で日本語化済みの文言がそのまま入る
                    entry["error"] = res.get("error") or "AIが頁の種類を判定できませんでした"
                    entry["error_code"] = res.get("error_code")
                    logger.warning(f"頁{p}の種類を判定できませんでした: {res.get('error')}")
                pages.append(entry)

            # 伏図の注記（「2FL=1FL+5,000」など）から、1FL を 0 とした階の高さの候補を添える。
            # たどれない階には入れない（推測しない）。取込の案内画面が、階を作る時の初期値に使う
            elevations = floor_elevations(level_notes_found)
            for entry in pages:
                label = entry.get("floor_label")
                if entry.get("role") == ROLE_PLAN and label in elevations:
                    entry["floor_elevation"] = elevations[label]
                    if label in level_notes_found:
                        entry["floor_elevation_note"] = level_notes_found[label][2]

            drawing.page_roles = pages
            # 判定できなかった頁を「成功」で包まない。伏図が1頁落ちると階まるごと
            # 数量から消えるため、件数を必ず人間に見せる（沈黙ゼロ）
            failed = [p_["page"] for p_ in pages if not p_.get("ok")]
            if failed:
                message = (f"頁の種類を判定しました（全{page_count}頁）。"
                           f"うち{len(failed)}頁は判定できませんでした"
                           f"（頁 {', '.join(str(n) for n in failed)}）。"
                           f"取り込む頁か必ず確認してください")
                result_status = "warning"
            else:
                message = f"頁の種類を判定しました（全{page_count}頁）"
                result_status = "success"
            await db.execute(
                update(BackgroundTask)
                .where(BackgroundTask.id == UUID(task_db_id))
                .where(BackgroundTask.status == TaskStatus.RUNNING)
                .values(status=TaskStatus.COMPLETED,
                        result={"progress": 100, "phase": "DONE", "status": result_status,
                                "message": message, "unclassified_pages": failed,
                                "pages": pages, "total_pages": page_count}))
            await db.commit()
            return {"pages": pages}

    runner = asyncio.Runner()
    try:
        result = runner.run(run())
        if result.get("ignored"):
            return {"status": "ignored", "drawing_id": drawing_id}
        return {"status": "success", "drawing_id": drawing_id,
                "page_count": len(result["pages"])}
    except Exception as e:
        logger.exception(f"Page classification failed: {e}")
        task_error = e
        try:
            async def mark_failed():
                from src.core.error_codes import classify_exception, user_message
                code = classify_exception(task_error)
                async with session_factory() as db:
                    await db.execute(
                        update(BackgroundTask)
                        .where(BackgroundTask.id == UUID(task_db_id))
                        .where(BackgroundTask.status.in_([
                            TaskStatus.PENDING, TaskStatus.RUNNING,
                        ]))
                        .values(status=TaskStatus.FAILED, error=str(task_error),
                                result={"progress": 0, "status": "failed",
                                        "message": f"エラー: {user_message(code)}",
                                        "error_code": code}))
                    await db.commit()
            runner.run(mark_failed())
        except Exception as mark_err:
            logger.error(f"BackgroundTask FAILED 更新に失敗: {mark_err}")
        raise
    finally:
        for pool in (progress_engine, engine):
            try:
                runner.run(pool.dispose())
            except Exception as exc:
                logger.warning("図面読み取りのDB接続を閉じられませんでした: %s", type(exc).__name__)
        runner.close()


@celery_app.task(bind=True, name="import_ai_batch", base=RecoverableTask,
                 soft_time_limit=settings.IMPORT_TASK_TIME_LIMIT_SECONDS,
                 time_limit=settings.IMPORT_TASK_TIME_LIMIT_SECONDS + 60)
def import_ai_batch_task(self, project_id: str, default_floor_id: str, drawing_id: str,
                         mode: str, pages_plan: list, task_db_id: str, resume: dict | None = None):
    """複数ページ一括取込（WS-E・2026-07-31）。

    人間確認済みの実行計画 pages_plan（[{page, role, floor_id?}]）を1タスク直列で処理する:
    1. SCHEDULE 頁を先に読み member_schedules へ保存（符号表ファーストの構造的保証）
    2. FLOOR_PLAN 頁を順に run_import_pipeline（階ごとに初回のみ指定 mode・以降 append・
       立体計算はスキップ）
    3. 最後に1回だけ立体計算＋型枠面積（頁数×数分への悪化を構造的に防ぐ）
    頁単位の失敗・却下は記録して次頁へ継続する（全滅のみ FAILED）。
    """
    import asyncio

    from sqlalchemy import select, update
    from sqlalchemy import text as sql_text
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from src.config import settings
    from contextvars import copy_context

    from src.core.reading_trace import reading_event, reading_trace
    from src.db.models import BackgroundTask, Drawing, TaskStatus
    from src.services.ai_spend import AISpendGuard, bind_spend
    from src.services.ai_vision_service import AIVisionService
    from src.services.batch_import_service import BatchImportService
    from src.services.drawing_service import DrawingService
    from src.services.settings_service import SettingsService
    from src.services.task_progress import TaskProgressReporter

    reading_event("worker_received", task_id=task_db_id, pages=len(pages_plan))
    async_db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url)
    session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    progress_engine = create_async_engine(async_db_url)
    progress_sessions = sessionmaker(progress_engine, class_=AsyncSession, expire_on_commit=False)
    reporter = TaskProgressReporter(progress_sessions, UUID(task_db_id))

    async def run() -> dict:
        async with session_factory() as db:
            # replace/appendを伴う一括取込は重複配送の副作用が大きいため、
            # 業務処理の読み出し前にPENDING行を原子的に1回だけclaimする。
            if not await claim_pending_background_task(db, task_db_id):
                logger.warning(
                    "Batch AI import task was not PENDING; "
                    "duplicate/cancelled delivery ignored: %s",
                    task_db_id,
                )
                reading_event("worker_ignored")
                return {"ignored": True}
            reading_event("worker_started")

            drawing = (await db.execute(
                select(Drawing).where(Drawing.id == UUID(drawing_id),
                                      Drawing.project_id == UUID(project_id))
            )).scalar_one_or_none()
            if drawing is None:
                raise ValueError("指定の図面が見つかりません")
            content, page_count = await DrawingService.validated_content(db, drawing)
            if any(p.get("jww_regions") for p in pages_plan):
                import hashlib
                digest = hashlib.sha256(content).hexdigest()
                if any(p.get("jww_regions") and p.get("jww_sha256") != digest for p in pages_plan):
                    raise ValueError("原図が変更されました。もう一度範囲を確認してください。")
            reading_event("drawing_validated", pages=page_count)

            org_row = (await db.execute(
                sql_text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": project_id})).first()
            api_key = await SettingsService.get_drawing_ai_api_key(db, org_row[0] if org_row else None)
            model_pro, model_flash = (await SettingsService.get_ai_models(db, org_row[0])
                                      if org_row else (None, None))
            # on_status: 429待機・モデル切替の実況を進捗カードへ（2026-08-06 S5）
            ai = AIVisionService(api_key=api_key, model_pro=model_pro,
                                 model_flash=model_flash, on_status=reporter.note)
            resume_from = resume or {}
            spend = AISpendGuard(progress_sessions, org_row[0], project_id=UUID(project_id),
                                 run_id=resume_from.get("run_id") or task_db_id,
                                 multiplier=resume_from.get("multiplier", 1)) if org_row else None
            bind_spend(ai, spend)

            # 中核ループはサービス側（順序・mode決定・失敗継続・計算1回をテスト可能に分離）
            outcome = await BatchImportService.run(
                db=db, ai=ai, content=content,
                project_id=UUID(project_id), default_floor_id=UUID(default_floor_id),
                drawing_id=UUID(drawing_id), mode=mode,
                pages_plan=pages_plan, reporter=reporter,
                validated_page_count=page_count,
                spend=spend,
                already_replaced_floors=set(resume_from.get("replaced_floors") or ()),
            )

            await db.execute(
                update(BackgroundTask)
                .where(BackgroundTask.id == UUID(task_db_id))
                .where(BackgroundTask.status == TaskStatus.RUNNING)
                .values(status=TaskStatus[outcome["task_status"]],
                        result=outcome["result"]))
            await db.commit()
            reading_event("worker_" + outcome["result"]["status"])
            # 一括の全頁の後に 1 回だけの合図（一部の頁の失敗・全頁の失敗でも、先に保存した符号表・頁があり得る。
            # 要る時だけ頼み、失敗しても取込の結果は変えない・2026-11-18 残作業 03 §4 の 3 の後半）
            from src.services.watches.drawing_words import request_rereading

            await request_rereading(db, UUID(project_id), org_row[0] if org_row else None)
            return {"status": outcome["result"]["status"]}

    runner = asyncio.Runner()
    try:
        with reading_trace(task_db_id):
            result = runner.run(run(), context=copy_context())
        if result.get("ignored"):
            return {"status": "ignored", "project_id": project_id}
        return {"status": result["status"], "project_id": project_id}
    except Exception as e:
        from src.core.error_codes import classify_exception

        reading_event("worker_exception", task_id=task_db_id, error_code=classify_exception(e))
        logger.error("Batch AI import failed: task_id=%s error_type=%s", task_db_id, type(e).__name__)
        task_error = e
        try:
            async def mark_failed():
                from src.core.error_codes import classify_exception, user_message
                code = classify_exception(task_error)
                async with session_factory() as db:
                    await db.execute(
                        update(BackgroundTask)
                        .where(BackgroundTask.id == UUID(task_db_id))
                        .where(BackgroundTask.status.in_([
                            TaskStatus.PENDING, TaskStatus.RUNNING,
                        ]))
                        .values(status=TaskStatus.FAILED, error=str(task_error),
                                result={"progress": 0, "status": "failed",
                                        "message": f"エラー: {user_message(code)}",
                                        "error_code": code}))
                    await db.commit()
            runner.run(mark_failed())
        except Exception as mark_err:
            logger.error(f"BackgroundTask FAILED 更新に失敗: {mark_err}")
        raise
    finally:
        for pool in (progress_engine, engine):
            try:
                runner.run(pool.dispose())
            except Exception as exc:
                logger.warning("図面読み取りのDB接続を閉じられませんでした: %s", type(exc).__name__)
        runner.close()
