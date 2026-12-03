# Celery 設定ファイル
# 翔理論: 非同期ジョブ処理でUIフリーズを防止

from celery import Celery, signals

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
    include=["src.tasks.calculation_tasks", "src.tasks.local_trial_tasks", "src.tasks.watch_tasks", "src.tasks.reading_v2_pilot_tasks"]
)

# 処理の受領の確認（ack）を待つ時間（秒）。Redis では、この時間内に ack が無い処理は別の枠へ配り直される
# （Celery の既定は 1 時間）。この製品は処理の完了後に ack する（task_acks_late）ので、1 時間を超える処理は
# 走っている最中に配り直される。2026-11-11 に取込と積算の時間の上限を実質なし（24 時間）にしたので、
# 上限より長くしておく。配り直された処理は、先頭の「受付中の行だけを実行中にする」守りで無視されるが、
# 配り直しのたびに処理担当の枠を使い、処理の状態の記録（結果の置き場）も上書きする。
# 強制終了後の行はtask_recoveryが中断にする。遅い再配送は終端行を再実行しない。
# Celery の文書どおり、3 つの設定を同じ値にそろえる。
TASK_VISIBILITY_TIMEOUT_SECONDS = max(
    int(settings.IMPORT_TASK_TIME_LIMIT_SECONDS), int(settings.CALCULATION_TASK_TIME_LIMIT_SECONDS),
) + 3600

# 設定
celery_app.conf.update(
    broker_transport_options={"visibility_timeout": TASK_VISIBILITY_TIMEOUT_SECONDS},
    result_backend_transport_options={"visibility_timeout": TASK_VISIBILITY_TIMEOUT_SECONDS},
    visibility_timeout=TASK_VISIBILITY_TIMEOUT_SECONDS,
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

# 親プロセスの専用スレッドで回収する。全実行枠が長い仕事で埋まっていても動く。
from src.tasks.task_recovery import start_task_recovery, stop_task_recovery

signals.worker_ready.connect(start_task_recovery, weak=False)
signals.worker_shutdown.connect(stop_task_recovery, weak=False)
