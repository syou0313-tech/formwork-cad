"""図面入力の前処理（PDF分割・ページ画像化・MIME判定）

2026-06-11 解析パイプライン整理で新設。
正典の AI 取込経路（/import/ai → ImportPipelineService → AIVisionService）は
旧実装で PDF の生バイトを mime_type="image/png" として Gemini に送っており、
PDF 取込は構造的に壊れていた。本サービスが入口で必ず画像化する。

設計方針:
- 202頁級の大型 PDF を想定し、要求された1ページだけを変換する
  （pdf2image の first_page/last_page 指定。全頁メモリ展開をしない）
- 変換はメモリ内で完結（一時ファイルへの書き散らしをしない）
- GEMINI_API_KEY 不要（前処理のみ。Vision 呼び出しは AIVisionService の責務）
"""
import io
import logging

from pdf2image import convert_from_bytes, pdfinfo_from_bytes

logger = logging.getLogger(__name__)

# Gemini Vision へ渡す際の解像度。図面の寸法文字が読める実用下限と
# ペイロードサイズのバランス（A1 図面で概ね 3000px 級）
DEFAULT_DPI = 200

_PDF_MAGIC = b"%PDF-"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


class DrawingPreprocessService:
    """PDF/画像の入口前処理（実体検証ベース・拡張子や Content-Type を信用しない）"""

    @staticmethod
    def is_pdf(data: bytes) -> bool:
        return data[:5] == _PDF_MAGIC

    @staticmethod
    def detect_mime(data: bytes) -> str | None:
        """先頭バイトの実体で MIME を判定する（偽装対策・判定不能は None）"""
        if data[:5] == _PDF_MAGIC:
            return "application/pdf"
        if data[:8] == _PNG_MAGIC:
            return "image/png"
        if data[:3] == _JPEG_MAGIC:
            return "image/jpeg"
        return None

    @staticmethod
    def pdf_page_count(data: bytes) -> int:
        """PDF の総ページ数を返す（poppler pdfinfo・全頁変換せず軽量）"""
        info = pdfinfo_from_bytes(data)
        return int(info["Pages"])

    @staticmethod
    def pdf_page_to_png_bytes(data: bytes, page: int, dpi: int = DEFAULT_DPI) -> bytes:
        """指定した1ページだけを PNG バイト列へ変換する

        Raises:
            ValueError: ページ番号が範囲外（1始まり）
        """
        page_count = DrawingPreprocessService.pdf_page_count(data)
        if page < 1 or page > page_count:
            raise ValueError(f"ページ番号が範囲外です: {page}（全{page_count}ページ・1始まり）")

        images = convert_from_bytes(data, dpi=dpi, first_page=page, last_page=page)
        if not images:
            raise ValueError(f"PDF のページ {page} を画像化できませんでした")

        buf = io.BytesIO()
        images[0].save(buf, format="PNG")
        return buf.getvalue()

    @staticmethod
    def prepare_image(data: bytes, page: int = 1) -> tuple[bytes, str, dict]:
        """AI Vision へ渡す画像データを準備する

        - PDF → 指定ページを PNG 化
        - PNG/JPEG → そのまま（実体 MIME を正しく返す）
        - 実体不明 → ValueError（拡張子偽装・破損ファイルの入口遮断）

        Returns:
            (image_bytes, mime_type, meta)
            meta: {"source": "pdf"|"image", "page": int, "page_count": int}
        """
        mime = DrawingPreprocessService.detect_mime(data)
        if mime == "application/pdf":
            page_count = DrawingPreprocessService.pdf_page_count(data)
            png = DrawingPreprocessService.pdf_page_to_png_bytes(data, page)
            logger.info(f"PDF preprocess: page {page}/{page_count} → PNG {len(png)} bytes")
            return png, "image/png", {"source": "pdf", "page": page, "page_count": page_count}
        if mime in ("image/png", "image/jpeg"):
            return data, mime, {"source": "image", "page": 1, "page_count": 1}
        raise ValueError("対応していないファイル形式です（PDF/PNG/JPEG の実体のみ受け付けます）")
