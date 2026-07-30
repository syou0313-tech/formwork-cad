# Celery タスク: 計算ジョブ
# 翔理論: バックグラウンドで重い計算を実行しUIフリーズを防止

import logging
from uuid import UUID

from src.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(bind=True, name="calculate_project_geometries")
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

    def _task_where(pid: str, rec_id: str | None):
        """更新対象タスクの特定。task_record_id があれば ID で厳密に特定する。
        旧 name-LIKE は "ai-import-{pid}" 等の別系統タスクまで巻き込み
        ステータスを相互汚染していた（2026-06-11 監査）"""
        if rec_id:
            return BackgroundTask.id == rec_id
        return BackgroundTask.name.like(f"%{pid}%")

    # タスクIDを生成（進捗追跡用）
    task_id = f"celery-{self.request.id}" if self.request.id else f"calc-{project_id}"
    logger.info(f"Starting optimized calculation for project: {project_id} (task_id: {task_id})")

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

                    # background_tasks テーブルを更新
                    await db.execute(
                        update(BackgroundTask)
                        .where(_task_where(project_id, task_record_id))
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
                        try:
                            await EstimationService.calculate_project(db, UUID(project_id))
                        except Exception as est_err:
                            logger.error(f"EstimationService (書込A/fallback) failed: {est_err}")

                        # ハッシュ更新
                        from src.db.queries import spatial_queries as sq
                        await db.execute(
                            sq.UPDATE_GEOMETRY_HASHES,
                            {"project_id": str(project_id)}
                        )
                        await db.commit()

                        await db.execute(
                            update(BackgroundTask)
                            .where(_task_where(project_id, task_record_id))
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
                async with async_session_err() as db:
                    await db.execute(
                        update(BackgroundTask)
                        .where(_task_where(project_id, task_record_id))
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

    try:
        self.update_state(state='PROGRESS', meta={'status': 'AI解析中', 'progress': 10})

        # ファイル読み込み
        with open(file_path, "rb") as f:
            content = f.read()

        # 非同期DB接続
        async_db_url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
        engine = create_async_engine(async_db_url)
        async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        async def run_import():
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
                )

                # BackgroundTask テーブルを更新
                # 対象は task_db_id で一意特定する（旧実装の name 一致更新は
                # 同名の過去タスク行まで巻き込み、かつパイプラインの実キー
                # extracted_count でなく存在しない members_created を読んで常に0だった）
                status = TaskStatus.COMPLETED if result.get("status") != "FAILED" else TaskStatus.FAILED
                validation = result.get("dimension_validation") or {}
                where_clause = (
                    BackgroundTask.id == UUID(task_db_id) if task_db_id
                    else BackgroundTask.name == f"ai-import-{project_id}"
                )
                await db.execute(
                    update(BackgroundTask)
                    .where(where_clause)
                    .values(
                        status=status,
                        result={
                            "progress": 100,
                            "message": "AI解析完了" if status == TaskStatus.COMPLETED else f"エラー: {result.get('error')}",
                            "status": "success" if status == TaskStatus.COMPLETED else "failed",
                            "members_created": result.get("extracted_count", 0),
                            "schedule_matched": result.get("schedule_matched", 0),
                            "resolved_count": result.get("resolved_count", 0),
                            "warning": validation.get("message") if validation.get("status") == "WARNING" else None,
                        },
                    ),
                )
                await db.commit()

                return result

        result = asyncio.run(run_import())

        logger.info(f"AI import completed for project: {project_id}")
        return {"status": "success", "project_id": project_id, "result": str(result)}

    except Exception as e:
        logger.error(f"AI import failed: {e}")
        # BackgroundTask 行を FAILED で終端させる。run_import の外へ抜ける例外
        # （tmp消失の open 失敗・SoftTimeLimitExceeded・DB接続断）では行が PENDING の
        # まま残り、フロントのポーリングが実エラーを表示できず10分タイムアウトしていた
        try:
            async def mark_failed():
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
                            result={"progress": 0, "message": f"エラー: {str(e)}", "status": "failed"},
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
        # 成否によらず一時ファイルを回収（異常時の残留が同名衝突・容量圧迫の温床）。
        # 保管済み図面（preserve_file=True）は再利用資産のため削除しない
        if not preserve_file:
            try:
                os.remove(file_path)
            except OSError:
                pass
