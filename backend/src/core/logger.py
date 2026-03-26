import logging
import sys
import datetime
# from typing import Optional # unused

from pythonjsonlogger import jsonlogger
from src.config import settings

class CustomJsonFormatter(jsonlogger.JsonFormatter):
    def add_fields(self, log_record, record, message_dict):
        super(CustomJsonFormatter, self).add_fields(log_record, record, message_dict)
        if not log_record.get('timestamp'):
            # this doesn't use record.created, so it is slightly off
            now = datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S.%fZ')
            log_record['timestamp'] = now
        if log_record.get('level'):
            log_record['level'] = log_record['level'].upper()
        else:
            log_record['level'] = record.levelname

def setup_logging(
    log_level: str = settings.LOG_LEVEL,
    log_format: str = settings.LOG_FORMAT
) -> None:
    """
    アプリケーション全体のロギング設定を行う
    
    Args:
        log_level: ログレベル (DEBUG, INFO, etc.)
        log_format: "json" または "text"
    """
    logger = logging.getLogger()
    
    # 既存のハンドラをクリア
    for handler in logger.handlers:
        logger.removeHandler(handler)
        
    logger.setLevel(log_level)
    
    handler = logging.StreamHandler(sys.stdout)
    
    if log_format.lower() == "json":
        formatter = CustomJsonFormatter(
            '%(timestamp)s %(level)s %(name)s %(message)s'
        )
    else:
        formatter = logging.Formatter(
            '[%(asctime)s] %(levelname)s in %(name)s: %(message)s'
        )
        
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    
    # 外部ライブラリのログ制御
    # uvicornのアクセスログは重複するので抑制するか、JSON化する
    logging.getLogger("uvicorn.access").handlers = [] 
    logging.getLogger("uvicorn.access").propagate = True # 親ロガー(JSON)に委譲
    
    # SQLAlchemyのログは量が多いのでWarning以上にする（デバッグ時以外）
    if log_level != "DEBUG":
        logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
