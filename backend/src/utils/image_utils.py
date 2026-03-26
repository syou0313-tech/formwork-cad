# 画像読み込みユーティリティ
# Windows環境での日本語パス対応

import cv2
import numpy as np
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

def safe_imread(path: str, flags: int = cv2.IMREAD_GRAYSCALE) -> np.ndarray:
    """
    日本語パスに対応した画像読み込み関数
    Windowsのcv2.imreadは非ASCIIパスで失敗するため、
    np.fromfile + cv2.imdecode を使用する。
    """
    try:
        # Pathオブジェクトに統一
        p = Path(path)
        if not p.exists():
            logger.error(f"Image file not found: {path}")
            return None
            
        # バイナリとして読み込み
        n = np.fromfile(str(p), np.uint8)
        
        # デコード
        img = cv2.imdecode(n, flags)
        
        if img is None:
            logger.error(f"Failed to decode image: {path}")
            
        return img
        
    except Exception as e:
        logger.error(f"safe_imread error: {e}")
        return None
