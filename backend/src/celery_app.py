# Celery 設定ファイル
# 翔理論: 非同期ジョブ処理でUIフリーズを防止

import os
from celery import Celery

# Redis URL (環境変数またはデフォルト)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Celery アプリケーション作成
celery_app = Celery(
    "formwork_cad",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["src.tasks.calculation_tasks"]
)

# 設定
celery_app.conf.update(
    # タスク設定
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Tokyo",
    enable_utc=True,
    
    # パフォーマンス設定
    worker_prefetch_multiplier=1,  # 1タスクずつ処理
    task_acks_late=True,  # タスク完了後にACK
    
    # 結果の有効期限
    result_expires=3600,  # 1時間
    
    # タスクのタイムアウト
    task_soft_time_limit=300,  # 5分（ソフトリミット）
    task_time_limit=600,  # 10分（ハードリミット）
)
