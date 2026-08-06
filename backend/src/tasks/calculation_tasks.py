# Celery タスク: 計算ジョブ
# 翔理論: バックグラウンドで重い計算を実行しUIフリーズを防止

import logging
from uuid import UUID

from src.celery_app import celery_app

logger = logging.getLogger(__name__)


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
#    0.55 秒/部材 が成立するのは、段階2で接触・減算の相手探索を同一階に閉じたため
#    候補ペア数が階数に比例するからで、部材数そのものに比例するからではない。
#    同一階に部材が集まると候補は階内部材数の二乗で増える（段階2以前の再現:
#    1階2,460 → 3階22,140(9.00x) → 5階61,500(25.00x)）。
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
@celery_app.task(bind=True, name="calculate_project_geometries",
                 soft_time_limit=1800, time_limit=2100)
def calculate_project_geometries(self, project_id: str, force_recalc: bool = False, task_record_id: str | None = None):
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
    import asyncio

    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from src.config import settings
    from src.db.models import BackgroundTask, TaskStatus
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    _task_where = background_task_update_target

    from datetime import datetime

    from src.services.calculation_staleness import clear_stale, is_stale

    # タスクIDを生成（進捗追跡用）
    task_id = f"celery-{self.request.id}" if self.request.id else f"calc-{project_id}"
    logger.info(f"Starting optimized calculation for project: {project_id} (task_id: {task_id})")

    # この計算が入力を読み始めた時刻（2026-08-03 段階4-6）。
    # 「要再計算」の印を下ろすとき、**この時刻より古い印だけ**を消すのに使う。
    # 計算中に人が部材を1本消したら、その印は残さないといけない
    # （消すと、古い数量が「計算済み」の顔をして提出される）。
    calculation_started_at = datetime.utcnow()

    try:
        # 進捗更新（Celery内部）
        self.update_state(state='PROGRESS', meta={'status': '計算開始', 'progress': 0})

        # 非同期DB接続
        async_db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
        engine = create_async_engine(async_db_url)
        async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        async def run_optimized_calculation():
            async with async_session() as db:
                try:
                    # 最適化版パイプラインを使用
                    result = await SpatialCalculationServiceV2.run_optimized_pipeline(
                        db=db,
                        project_id=UUID(project_id),
                        task_id=task_id,
                        force_recalc=force_recalc
                    )

                    logger.info(f"Optimized pipeline completed: {result}")

                    # 統合パイプライン第2フェーズ: 積算式エンジン(書込A)も同一トリガーで更新。
                    # 特殊型枠7種・形状特異型(STR/PIT/RWL/EVE等)・社内Excel内訳書は書込Aが
                    # 唯一のソースのため、ここで併走させないと「修正→再計算」後も古い値が残る。
                    # （ロック部材は EstimationService 側の is_locked ガードで保護される）
                    from src.services.estimation_service import EstimationService
                    try:
                        est = await EstimationService.calculate_project(db, UUID(project_id))
                        result["estimation_a"] = {
                            "total_formwork": est["summary"]["total_formwork"],
                            "calculated": len(est.get("results", [])),
                        }
                        logger.info(f"EstimationService (書込A) completed: {result['estimation_a']}")
                    except Exception as est_err:
                        # A失敗でもB結果は有効なので失敗扱いにはしない（結果に明記して人間に伝える）
                        logger.error(f"EstimationService (書込A) failed: {est_err}")
                        result["estimation_a"] = {"error": str(est_err)}

                    # 「要再計算」の印を下ろす（2026-08-03 段階4-6）。
                    # 下ろす条件を3つとも満たしたときだけにしている:
                    #   1. B（幾何）が実際に走った ＝ キャッシュヒットで素通りしていない
                    #   2. A（積算式）が成功した ＝ 採用値の片系統が古いまま残っていない
                    #   3. その印が計算開始より前に立ったもの ＝ 計算中の変更を消していない
                    # 1つでも欠けたら印は残す。「計算した」と言えない状態で
                    # バッジだけ消すのは、この製品が最も避けたい沈黙にあたる。
                    if result.get("skipped"):
                        result["stale_cleared"] = False
                        logger.info("キャッシュヒットのため要再計算の印は下ろさない")
                    elif "error" in (result.get("estimation_a") or {}):
                        result["stale_cleared"] = False
                        logger.warning("積算式(書込A)が失敗したため要再計算の印は下ろさない")
                    else:
                        cleared = await clear_stale(
                            db, project_id, calculation_started_at)
                        await db.commit()
                        result["stale_cleared"] = cleared
                        # cleared=False は「元々印が無かった」と「計算中に入力が変わった」の
                        # どちらでも起きる。後者だけを記録する（前者は正常）
                        if not cleared and await is_stale(db, project_id):
                            logger.info(
                                "計算中に入力が変わったため要再計算の印を残した "
                                f"(project={project_id})")

                    # キャッシュヒットの場合
                    if result.get("skipped"):
                        self.update_state(
                            state='SUCCESS',
                            meta={
                                'status': 'キャッシュヒット - 計算スキップ',
                                'progress': 100,
                                'cache_hit': True
                            }
                        )
                    else:
                        self.update_state(
                            state='SUCCESS',
                            meta={
                                'status': '計算完了',
                                'progress': 100,
                                'execution_time_ms': result.get('execution_time_ms')
                            }
                        )

                    # background_tasks テーブルを更新（record 無しの起動は更新しない）
                    _bt_where = _task_where(project_id, task_record_id)
                    if _bt_where is not None:
                        await db.execute(
                            update(BackgroundTask)
                            .where(_bt_where)
                            .values(
                                status=TaskStatus.COMPLETED,
                                result={
                                    "progress": 100,
                                    "message": "計算完了",
                                    "status": "success",
                                    "execution_time_ms": result.get('execution_time_ms'),
                                    "mode": result.get('mode', 'optimized')
                                }
                            )
                        )
                    await db.commit()

                    return {
                        'status': 'success',
                        'project_id': project_id,
                        'result': result
                    }

                except Exception as calc_error:
                    logger.error(f"Optimized calculation failed: {calc_error}")

                    # フォールバック: 従来のパイプラインを試行
                    logger.info("Falling back to legacy pipeline...")
                    try:
                        await db.rollback()

                        # レガシーパイプライン
                        n_upd = await SpatialCalculationServiceV2.calculate_net_geometries_optimized(
                            db, UUID(project_id)
                        )

                        await db.rollback()
                        await db.begin()

                        f_count = await SpatialCalculationServiceV2.calculate_formwork_areas(
                            db, UUID(project_id)
                        )

                        # フォールバック経路でも書込A(積算式)を併走（統合パイプライン）
                        from src.services.estimation_service import EstimationService
                        estimation_ok = True
                        try:
                            await EstimationService.calculate_project(db, UUID(project_id))
                        except Exception as est_err:
                            estimation_ok = False
                            logger.error(f"EstimationService (書込A/fallback) failed: {est_err}")

                        # フォールバックでも A・B の両方が走ったときだけ印を下ろす
                        # （本線と同じ規則。ここを忘れると「フォールバックで計算したのに
                        #   ずっと要再計算のまま」になり、バッジが信用されなくなる）
                        if estimation_ok:
                            await clear_stale(db, project_id, calculation_started_at)

                        # ハッシュ更新
                        from src.db.queries import spatial_queries as sq
                        await db.execute(
                            sq.UPDATE_GEOMETRY_HASHES,
                            {"project_id": str(project_id)}
                        )
                        await db.commit()

                        _bt_where_fb = _task_where(project_id, task_record_id)
                        if _bt_where_fb is not None:
                            await db.execute(
                                update(BackgroundTask)
                                .where(_bt_where_fb)
                                .values(
                                    status=TaskStatus.COMPLETED,
                                    result={
                                        "progress": 100,
                                        "message": "計算完了（フォールバック）",
                                        "status": "success",
                                        "mode": "legacy_fallback"
                                    }
                                )
                            )
                        await db.commit()

                        return {
                            'status': 'success',
                            'project_id': project_id,
                            'mode': 'legacy_fallback',
                            'net_updated': n_upd,
                            'formwork_updated': f_count
                        }

                    except Exception as fallback_error:
                        logger.error(f"Fallback also failed: {fallback_error}")
                        raise calc_error  # 元のエラーを再送出

        # イベントループ実行
        result = asyncio.run(run_optimized_calculation())
        logger.info(f"Background calculation completed for project: {project_id}")
        return result

    except Exception as e:
        logger.error(f"Background calculation failed: {e}")
        self.update_state(state='FAILURE', meta={'status': f'エラー: {str(e)}'})
        
        # エラー時も background_tasks テーブルを更新
        error_msg = str(e)  # クロージャ用にキャプチャ
        try:
            async_db_url_err = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
            engine = create_async_engine(async_db_url_err)
            async_session_err = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            
            async def update_error_status():
                _bt_where_err = _task_where(project_id, task_record_id)
                if _bt_where_err is None:
                    return
                async with async_session_err() as db:
                    await db.execute(
                        update(BackgroundTask)
                        .where(_bt_where_err)
                        .values(
                            status=TaskStatus.FAILED,
                            error=error_msg,
                            result={"progress": 0, "message": f"エラー: {error_msg}"}
                        )
                    )
                    await db.commit()
            
            asyncio.run(update_error_status())
        except Exception as e2:
            logger.error(f"Failed to update error status: {e2}")
        
        raise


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


@celery_app.task(bind=True, name="import_ai_layout", soft_time_limit=600)
def import_ai_layout_task(self, project_id: str, floor_id: str, file_path: str, use_mock: bool = False, page: int = 1, task_db_id: str | None = None, mode: str = "replace", preserve_file: bool = False, drawing_id: str | None = None):
    """
    AI図面解析をバックグラウンドで実行

    ファイルはtempに保存済み。パイプラインを実行してDBに部材を登録する。
    page: PDF の場合に解析するページ番号（1始まり）
    drawing_id: 保管済み図面から取り込んだ場合の図面ID（部材の出所として記録・3-3）
    """
    import asyncio
    import os

    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from src.config import settings
    from src.db.models import BackgroundTask, TaskStatus
    from src.services.import_pipeline_service import ImportPipelineService

    logger.info(f"Starting AI import for project: {project_id}, floor: {floor_id}")

    progress_engine = None  # finally での dispose 用（作成前の例外でも参照可能に）
    try:
        self.update_state(state='PROGRESS', meta={'status': 'AI解析中', 'progress': 10})

        # ファイル読み込み
        with open(file_path, "rb") as f:
            content = f.read()

        # 非同期DB接続
        async_db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
        engine = create_async_engine(async_db_url)
        async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        # 進捗レポーター（WS-C）: 業務トランザクションと別セッションで
        # background_tasks 行へ即時反映する。UI は同じ行を2秒毎ポーリング済み。
        #
        # ⚠ 専用 engine が必須（同一 engine の共有は不可・2026-07-31 実機スモークで検出）:
        # 空間計算は pg_temp 関数（コネクションローカル）に依存しており、
        # レポーターが同じプールのコネクションを奪うとパイプラインの後続文が
        # 別コネクションに載り替わり「schema "pg_temp" does not exist」で死ぬ
        from src.services.task_progress import TaskProgressReporter
        progress_engine = create_async_engine(async_db_url) if task_db_id else None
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
                self.update_state(state='PROGRESS', meta={'status': 'パイプライン実行中', 'progress': 30})

                result = await ImportPipelineService.run_import_pipeline(
                    db=db,
                    project_id=UUID(project_id),
                    image_data=content,
                    floor_id=UUID(floor_id),
                    use_mock=use_mock,
                    page=page,
                    mode=mode,
                    drawing_id=UUID(drawing_id) if drawing_id else None,
                    progress=reporter,
                )

                # BackgroundTask テーブルを更新
                # 対象は task_db_id で一意特定する（旧実装の name 一致更新は
                # 同名の過去タスク行まで巻き込み、かつパイプラインの実キー
                # extracted_count でなく存在しない members_created を読んで常に0だった）
                #
                # 結果契約（WS-B・2026-07-30。既存キーは全維持＝旧UIポーリング互換）:
                # - REJECTED（受け入れ検証ゲート却下・DB無傷）→ FAILED + result.status="rejected"
                # - 警告あり成功 → COMPLETED + result.status="warning"（「AI解析完了」と同じ顔をさせない）
                # - クリーン成功 → COMPLETED + result.status="success"
                raw_status = result.get("status")
                is_failed = raw_status in ("FAILED", "REJECTED")
                status = TaskStatus.FAILED if is_failed else TaskStatus.COMPLETED
                validation = result.get("dimension_validation") or {}
                warnings_list = result.get("warnings") or []
                where_clause = (
                    BackgroundTask.id == UUID(task_db_id) if task_db_id
                    else BackgroundTask.name == f"ai-import-{project_id}"
                )
                # 表示文言: パイプラインが構造化エラー（日本語・error_code付き）を
                # 返した場合はそれを使い、生の英語詳細は error 列に残す（調査用）
                fail_message = result.get("error") or "AI解析に失敗しました"
                if raw_status == "REJECTED":
                    message = f"取り込みを中止しました: {fail_message}"
                    result_status = "rejected"
                elif is_failed:
                    message = f"エラー: {fail_message}"
                    result_status = "failed"
                elif warnings_list:
                    message = f"AI解析完了（警告{len(warnings_list)}件）"
                    result_status = "warning"
                else:
                    message = "AI解析完了"
                    result_status = "success"
                await db.execute(
                    update(BackgroundTask)
                    .where(where_clause)
                    .values(
                        status=status,
                        error=(result.get("error_detail") or result.get("error")) if is_failed else None,
                        result={
                            "progress": 100,
                            "message": message,
                            "status": result_status,
                            "error_code": result.get("error_code"),
                            "errors": result.get("errors"),
                            "warnings": warnings_list,
                            "members_created": result.get("extracted_count", 0),
                            "schedule_matched": result.get("schedule_matched", 0),
                            "resolved_count": result.get("resolved_count", 0),
                            # 旧キー互換（既存UIは result.warning を単文表示する）
                            "warning": (
                                validation.get("message") if validation.get("status") == "WARNING"
                                else (warnings_list[0]["message"] if warnings_list else None)
                            ),
                        },
                    ),
                )
                await db.commit()

                return result

        result = asyncio.run(run_import())

        if progress_engine is not None:
            asyncio.run(progress_engine.dispose())
            progress_engine = None

        logger.info(f"AI import completed for project: {project_id}")
        return {"status": "success", "project_id": project_id, "result": str(result)}

    except Exception as e:
        logger.error(f"AI import failed: {e}")
        # BackgroundTask 行を FAILED で終端させる。run_import の外へ抜ける例外
        # （tmp消失の open 失敗・SoftTimeLimitExceeded・DB接続断）では行が PENDING の
        # まま残り、フロントのポーリングが実エラーを表示できず10分タイムアウトしていた
        try:
            async def mark_failed():
                # 表示は日本語のコード文言・生の例外詳細は error 列へ（P6・WS-A）
                from src.core.error_codes import classify_exception, user_message
                code = classify_exception(e)
                url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
                engine = create_async_engine(url)
                session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
                async with session_factory() as db:
                    where_clause = (
                        BackgroundTask.id == UUID(task_db_id) if task_db_id
                        else BackgroundTask.name == f"ai-import-{project_id}"
                    )
                    await db.execute(
                        update(BackgroundTask)
                        .where(where_clause)
                        .values(
                            status=TaskStatus.FAILED,
                            error=str(e),
                            result={"progress": 0, "message": f"エラー: {user_message(code)}",
                                    "status": "failed", "error_code": code},
                        )
                    )
                    await db.commit()
                await engine.dispose()

            asyncio.run(mark_failed())
        except Exception as mark_err:
            logger.error(f"BackgroundTask FAILED 更新に失敗: {mark_err}")
        self.update_state(state='FAILURE', meta={'status': f'エラー: {str(e)}'})
        raise
    finally:
        # 進捗レポーター専用 engine の回収（異常経路でも接続を残さない）
        if progress_engine is not None:
            try:
                asyncio.run(progress_engine.dispose())
            except Exception:
                pass
        # 成否によらず一時ファイルを回収（異常時の残留が同名衝突・容量圧迫の温床）。
        # 保管済み図面（preserve_file=True）は再利用資産のため削除しない
        if not preserve_file:
            try:
                os.remove(file_path)
            except OSError:
                pass


@celery_app.task(bind=True, name="classify_drawing_pages", soft_time_limit=900)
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
    from src.services.ai_vision_service import AIVisionService
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.drawing_service import DrawingService
    from src.services.settings_service import SettingsService
    from src.services.task_progress import TaskProgressReporter

    logger.info(f"Classifying drawing pages: project={project_id} drawing={drawing_id}")
    async_db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url)
    session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    progress_engine = create_async_engine(async_db_url)
    reporter = TaskProgressReporter(
        sessionmaker(progress_engine, class_=AsyncSession, expire_on_commit=False),
        UUID(task_db_id))

    async def run() -> dict:
        async with session_factory() as db:
            drawing = (await db.execute(
                select(Drawing).where(Drawing.id == UUID(drawing_id),
                                      Drawing.project_id == UUID(project_id))
            )).scalar_one_or_none()
            if drawing is None:
                raise ValueError("指定の図面が見つかりません")
            content = DrawingService.read_bytes(drawing)

            from sqlalchemy import text as sql_text
            org_row = (await db.execute(
                sql_text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": project_id})).first()
            api_key = await SettingsService.get_gemini_api_key(db, org_row[0]) if org_row else None
            model_pro, model_flash = (await SettingsService.get_gemini_models(db, org_row[0])
                                      if org_row else (None, None))
            # on_status: 429待機・モデル切替の実況を進捗カードへ（2026-08-06 S5）
            ai = AIVisionService(api_key=api_key, model_pro=model_pro,
                                 model_flash=model_flash, on_status=reporter.note)

            is_pdf = drawing.mime == "application/pdf"
            page_count = drawing.page_count if is_pdf else 1
            pages: list[dict] = []
            for p in range(1, page_count + 1):
                await reporter.report(
                    "CLASSIFY", 5 + int(p / page_count * 90),
                    f"{p}/{page_count}頁目の種類を判定しています",
                    extra={"current_page": p, "total_pages": page_count, "pages": pages})
                if is_pdf:
                    png = DrawingPreprocessService.pdf_page_to_png_bytes(content, p, dpi=100)
                    mime = "image/png"
                else:
                    png, mime = content, drawing.mime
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
                    logger.warning(f"頁{p}の種類を判定できませんでした: {res.get('error')}")
                pages.append(entry)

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
                .values(status=TaskStatus.COMPLETED,
                        result={"progress": 100, "phase": "DONE", "status": result_status,
                                "message": message, "unclassified_pages": failed,
                                "pages": pages, "total_pages": page_count}))
            await db.commit()
            return {"pages": pages}

    try:
        result = asyncio.run(run())
        return {"status": "success", "drawing_id": drawing_id,
                "page_count": len(result["pages"])}
    except Exception as e:
        logger.exception(f"Page classification failed: {e}")
        try:
            async def mark_failed():
                from src.core.error_codes import classify_exception, user_message
                code = classify_exception(e)
                async with session_factory() as db:
                    await db.execute(
                        update(BackgroundTask)
                        .where(BackgroundTask.id == UUID(task_db_id))
                        .values(status=TaskStatus.FAILED, error=str(e),
                                result={"progress": 0, "status": "failed",
                                        "message": f"エラー: {user_message(code)}",
                                        "error_code": code}))
                    await db.commit()
            asyncio.run(mark_failed())
        except Exception as mark_err:
            logger.error(f"BackgroundTask FAILED 更新に失敗: {mark_err}")
        raise
    finally:
        try:
            asyncio.run(progress_engine.dispose())
            asyncio.run(engine.dispose())
        except Exception:
            pass


@celery_app.task(bind=True, name="import_ai_batch", soft_time_limit=3600)
def import_ai_batch_task(self, project_id: str, default_floor_id: str, drawing_id: str,
                         mode: str, pages_plan: list, task_db_id: str):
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
    from src.db.models import BackgroundTask, Drawing, TaskStatus
    from src.services.ai_vision_service import AIVisionService
    from src.services.batch_import_service import BatchImportService
    from src.services.drawing_service import DrawingService
    from src.services.settings_service import SettingsService
    from src.services.task_progress import TaskProgressReporter

    logger.info(f"Batch AI import: project={project_id} drawing={drawing_id} "
                f"pages={[p.get('page') for p in pages_plan]}")
    async_db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url)
    session_factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    progress_engine = create_async_engine(async_db_url)
    reporter = TaskProgressReporter(
        sessionmaker(progress_engine, class_=AsyncSession, expire_on_commit=False),
        UUID(task_db_id))

    async def run() -> dict:
        async with session_factory() as db:
            drawing = (await db.execute(
                select(Drawing).where(Drawing.id == UUID(drawing_id),
                                      Drawing.project_id == UUID(project_id))
            )).scalar_one_or_none()
            if drawing is None:
                raise ValueError("指定の図面が見つかりません")
            content = DrawingService.read_bytes(drawing)

            org_row = (await db.execute(
                sql_text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": project_id})).first()
            api_key = await SettingsService.get_gemini_api_key(db, org_row[0]) if org_row else None
            model_pro, model_flash = (await SettingsService.get_gemini_models(db, org_row[0])
                                      if org_row else (None, None))
            # on_status: 429待機・モデル切替の実況を進捗カードへ（2026-08-06 S5）
            ai = AIVisionService(api_key=api_key, model_pro=model_pro,
                                 model_flash=model_flash, on_status=reporter.note)

            # 中核ループはサービス側（順序・mode決定・失敗継続・計算1回をテスト可能に分離）
            outcome = await BatchImportService.run(
                db=db, ai=ai, content=content,
                project_id=UUID(project_id), default_floor_id=UUID(default_floor_id),
                drawing_id=UUID(drawing_id), mode=mode,
                pages_plan=pages_plan, reporter=reporter,
            )

            await db.execute(
                update(BackgroundTask)
                .where(BackgroundTask.id == UUID(task_db_id))
                .values(status=TaskStatus[outcome["task_status"]],
                        result=outcome["result"]))
            await db.commit()
            return {"status": outcome["result"]["status"]}

    try:
        result = asyncio.run(run())
        return {"status": result["status"], "project_id": project_id}
    except Exception as e:
        logger.exception(f"Batch AI import failed: {e}")
        try:
            async def mark_failed():
                from src.core.error_codes import classify_exception, user_message
                code = classify_exception(e)
                async with session_factory() as db:
                    await db.execute(
                        update(BackgroundTask)
                        .where(BackgroundTask.id == UUID(task_db_id))
                        .values(status=TaskStatus.FAILED, error=str(e),
                                result={"progress": 0, "status": "failed",
                                        "message": f"エラー: {user_message(code)}",
                                        "error_code": code}))
                    await db.commit()
            asyncio.run(mark_failed())
        except Exception as mark_err:
            logger.error(f"BackgroundTask FAILED 更新に失敗: {mark_err}")
        raise
    finally:
        try:
            asyncio.run(progress_engine.dispose())
            asyncio.run(engine.dispose())
        except Exception:
            pass
