import os
import uuid
from pathlib import Path
from typing import List

from pdf2image import convert_from_path
from pdf2image.exceptions import (
    PDFInfoNotInstalledError,
    PDFPageCountError,
    PDFSyntaxError
)


import logging

logger = logging.getLogger(__name__)

class ImageService:
    @staticmethod
    def convert_pdf_to_images(pdf_path: str, output_dir: str = "uploads/processed") -> List[str]:
        """
        PDFを画像(JPEG)に変換して保存する
        
        Args:
            pdf_path (str): PDFファイルのパス
            output_dir (str): 出力先ディレクトリ
            
        Returns:
            List[str]: 保存された画像パスのリスト
        """
        if not os.path.exists(output_dir):
            os.makedirs(output_dir, exist_ok=True)

        try:
            # PDFを画像に変換 (DPI 200程度で十分)
            # 翔理論 Phase 8: Robust Error Handling
            images = convert_from_path(pdf_path, dpi=200)

            saved_paths = []
            base_name = Path(pdf_path).stem

            for i, image in enumerate(images):
                # ページのユニークな名前を生成
                page_filename = f"{base_name}_p{i+1}_{uuid.uuid4().hex[:8]}.jpg"
                save_path = os.path.join(output_dir, page_filename)

                # JPEGとして保存
                image.save(save_path, "JPEG")
                saved_paths.append(save_path)

            return saved_paths

        except PDFInfoNotInstalledError:
            msg = "Poppler is not installed or not in PATH. Please install Poppler."
            logger.error(f"ImageService Error: {msg}")
            raise Exception(msg)
        except PDFPageCountError:
            msg = "Unable to get page count. The PDF might be password protected or corrupt."
            logger.error(f"ImageService Error: {msg}")
            raise Exception(msg)
        except PDFSyntaxError:
            msg = "The file is not a valid PDF or is corrupted."
            logger.error(f"ImageService Error: {msg}")
            raise Exception(msg)
        except Exception as e:
            msg = f"Unknown error during PDF conversion: {str(e)}"
            logger.error(msg, exc_info=True)
            raise Exception(msg)

    @staticmethod
    def cleanup_images(image_paths: List[str]):
        """一時画像を削除する"""
        for path in image_paths:
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception as e:
                    logger.warning(f"Failed to delete {path}: {e}")
