"""
ログ出力標準化
"""
import logging
import sys
from pathlib import Path

# ログディレクトリ作成
log_dir = Path("logs")
log_dir.mkdir(exist_ok=True)

# ログフォーマット
LOG_FORMAT = '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
DATE_FORMAT = '%Y-%m-%d %H:%M:%S'

# ルートロガー設定
logging.basicConfig(
    level=logging.INFO,
    format=LOG_FORMAT,
    datefmt=DATE_FORMAT,
    handlers=[
        # コンソール出力
        logging.StreamHandler(sys.stdout),
        # ファイル出力
        logging.FileHandler(log_dir / 'app.log', encoding='utf-8')
    ]
)

# 各モジュール用ロガー
def get_logger(name: str) -> logging.Logger:
    """モジュール用ロガーを取得"""
    return logging.getLogger(name)
