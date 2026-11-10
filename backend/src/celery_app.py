# Celery 設定ファイル
# 翔理論: 非同期ジョブ処理でUIフリーズを防止

from celery import Celery

from src.config import settings

# Redis URL は **settings 経由でしか読まない**（2026-08-04 段階5-確定）。
#
# 旧実装は os.getenv("REDIS_URL", "redis://localhost:6379/0") を直接読んでいた。
# config.py の REQUIRED_PRODUCTION_SETTINGS は REDIS_URL を必須として
# 「開発既定値(localhost)のままなら積算が永久に完了しない」と名指しで弾くが、
# その検証は settings.REDIS_URL にしか効かない。
# そのため .env から REDIS_URL を与える構成では
#   settings.REDIS_URL（検証を通った値）= redis://redis:6379/3
#   celery broker（実際に使う値）        = redis://localhost:6379/0
# という乖離が実測で再現した（＝「検証済み」という担保がブローカーに及んでいなかった）。
# settings を通せば、値の出どころが1本になり本番検証がそのまま効く。
REDIS_URL = settings.REDIS_URL

# Celery アプリケーション作成
celery_app = Celery(
    "formwork_cad",
    broker=REDIS_URL,
    backend=REDIS_URL,
    include=["src.tasks.calculation_tasks", "src.tasks.local_trial_tasks"]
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
