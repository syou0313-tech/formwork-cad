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
import re
import subprocess
import warnings

from pdf2image import convert_from_bytes, pdfinfo_from_bytes
from pdf2image.exceptions import PDFPageCountError, PDFPopplerTimeoutError
from PIL import Image, ImageOps

from src.services.jww_preprocess_service import (
    DEFAULT_JWW_LONG_SIDE,
    JWW_MIME,
    JwwPreprocessService,
)

from src.services.image_tiling_service import (
    DEFAULT_MAX_TILES, DEFAULT_TILE_OVERLAP, DEFAULT_TILE_SIZE,
)

logger = logging.getLogger(__name__)

# Gemini Vision へ渡す際の解像度。図面の寸法文字が読める実用下限と
# ペイロードサイズのバランス（A1 図面で概ね 3000px 級）
DEFAULT_DPI = 200
# 1 頁を画像にする時間の上限（秒）。実図面の 33 メガ画素で 1 秒以内
RENDER_TIMEOUT_SECONDS = 60
# At most 12 full-resolution tiles; this bounds summary metadata, not a resize.
# The tiler rejects a larger plan rather than silently shrinking the page.
MAX_PDF_TILED_LONG_SIDE = DEFAULT_TILE_SIZE + (DEFAULT_MAX_TILES - 1) * (DEFAULT_TILE_SIZE - DEFAULT_TILE_OVERLAP)

_PDF_MAGIC = b"%PDF-"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_PNG_IEND = b"\x00\x00\x00\x00IEND\xae\x42\x60\x82"
_JPEG_MAGIC = b"\xff\xd8\xff"
_JPEG_EOI = b"\xff\xd9"
_BMP_MAGIC = b"BM"
_TIFF_LITTLE_ENDIAN_MAGIC = b"II*\x00"
_TIFF_BIG_ENDIAN_MAGIC = b"MM\x00*"

SUPPORTED_IMAGE_MIMES = frozenset({
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/bmp",
    "image/tiff",
})
SUPPORTED_DRAWING_FORMATS_JA = "JWW / PDF / PNG / JPEG（JPG/JFIF） / WebP / BMP / TIFF"

# Pillow の1枚あたり上限に加え、多頁画像全体にも有限の予算を持たせる。
# n_frames を信用して無制限にseek/loadすると、小さな圧縮TIFF 1個でAPIワーカーを
# 長時間占有できる。PDFはpdfinfoで頁数だけ読む別経路なので、この制限の対象外。
MAX_IMAGE_PAGES = 256
MAX_IMAGE_TOTAL_PIXELS = 500_000_000


class _ImageResourceLimitError(ValueError):
    """破損ではなく、サーバー資源上限を超えた画像。"""


class DrawingPreprocessService:
    """JWW/PDF/画像の入口前処理（実体検証ベース・拡張子を信用しない）"""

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
        if data[:2] == _BMP_MAGIC:
            return "image/bmp"
        if data[:4] in (_TIFF_LITTLE_ENDIAN_MAGIC, _TIFF_BIG_ENDIAN_MAGIC):
            return "image/tiff"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        if JwwPreprocessService.is_jww(data):
            return JWW_MIME
        return None

    @staticmethod
    def unsupported_format_message() -> str:
        return (
            "対応していないファイル形式です"
            f"（{SUPPORTED_DRAWING_FORMATS_JA} の実体のみ受け付けます）"
        )

    @staticmethod
    def pdf_page_count(data: bytes) -> int:
        """PDF の総ページ数を返す（poppler pdfinfo・全頁変換せず軽量）"""
        info = pdfinfo_from_bytes(data)
        count = int(info["Pages"])
        if count < 1:
            raise ValueError("PDF に読み取れるページがありません")
        return count

    @staticmethod
    def image_page_count(data: bytes) -> int:
        """全フレームを完全デコードしてからページ数を返す。

        ``Image.open`` はヘッダーしか読まないため、途中で切れたPNG/JPEGや
        2頁目以降が壊れたTIFFでも成功する。verify用とデコード用に開き直し、
        コンテナ構造と全フレームの画素データを両方検証する。
        """
        try:
            # Pillow 10.2 は、画素を完全デコードしても IEND の CRC が数バイト
            # 欠けた PNG を受理する。AIへ原本をそのまま渡す形式は、規格上の
            # 終端まで存在することも先に固定し、末尾だけの切断を見逃さない。
            if data[:8] == _PNG_MAGIC and not data.endswith(_PNG_IEND):
                raise ValueError("PNG終端を確認できません")
            if data[:3] == _JPEG_MAGIC and not data.endswith(_JPEG_EOI):
                raise ValueError("JPEG終端を確認できません")

            # Pillow は既定で巨大画像を Warning に留める範囲がある。サーバー入力では
            # 警告を許容せずエラーへ昇格し、圧縮爆弾を通常画像として全decodeしない。
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as verifier:
                    verifier.verify()

                with Image.open(io.BytesIO(data)) as image:
                    count = int(getattr(image, "n_frames", 1))
                    if count < 1:
                        raise ValueError("画像に読み取れるページがありません")
                    if count > MAX_IMAGE_PAGES:
                        raise _ImageResourceLimitError(
                            f"画像のページ数が多すぎます（{count}頁・上限{MAX_IMAGE_PAGES}頁）"
                        )
                    total_pixels = 0
                    for frame_index in range(count):
                        image.seek(frame_index)
                        total_pixels += int(image.width) * int(image.height)
                        if total_pixels > MAX_IMAGE_TOTAL_PIXELS:
                            raise _ImageResourceLimitError(
                                "画像全体の画素数が多すぎます"
                                f"（上限{MAX_IMAGE_TOTAL_PIXELS:,}画素）"
                            )
                        image.load()
                    return count
        except _ImageResourceLimitError as exc:
            raise ValueError(str(exc)) from exc
        except (Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
            raise ValueError("画像の画素数が大きすぎるため読み取れません") from exc
        except (
            OSError,
            ValueError,
            EOFError,
            SyntaxError,
        ) as exc:
            raise ValueError("画像を読み取れませんでした（破損の可能性）") from exc

    @staticmethod
    def page_count(data: bytes) -> int:
        """対応図面のページ数を、実体形式に基づいて返す。"""
        mime = DrawingPreprocessService.detect_mime(data)
        if mime == "application/pdf":
            try:
                return DrawingPreprocessService.pdf_page_count(data)
            except Exception as exc:
                raise ValueError("PDF を読み取れませんでした（破損の可能性）") from exc
        if mime in SUPPORTED_IMAGE_MIMES:
            return DrawingPreprocessService.image_page_count(data)
        if mime == JWW_MIME:
            JwwPreprocessService.validate(data)
            return 1
        raise ValueError(DrawingPreprocessService.unsupported_format_message())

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
    def pdf_page_box(data: bytes, page: int) -> tuple[float, float] | None:
        """描画に使う範囲（MediaBox）の幅と高さ（ポイント）。読めなければ None。"""
        try:
            result = subprocess.run(
                ["pdfinfo", "-f", str(page), "-l", str(page), "-box", "-"],
                input=data, capture_output=True, timeout=RENDER_TIMEOUT_SECONDS, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        found = re.search(
            rb"MediaBox:\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", result.stdout)
        if found is None:
            return None
        try:
            x0, y0, x1, y1 = (float(value) for value in found.groups())
        except ValueError:
            return None
        width, height = abs(x1 - x0), abs(y1 - y0)
        return (width, height) if width > 0 and height > 0 else None

    @staticmethod
    def pdf_page_to_image(data: bytes, page: int, long_side: int) -> Image.Image:
        """指定した1ページを、長い辺が long_side 画素の画像にする（頁番号は呼ぶ側で確かめる）。"""
        try:
            images = convert_from_bytes(
                data, size=long_side, first_page=page, last_page=page,
                timeout=RENDER_TIMEOUT_SECONDS,
            )
        except (PDFPopplerTimeoutError, PDFPageCountError) as exc:
            raise ValueError(f"PDF のページ {page} を画像化できませんでした") from exc
        if not images:
            raise ValueError(f"PDF のページ {page} を画像化できませんでした")
        return images[0]

    @staticmethod
    def image_page_to_png_bytes(data: bytes, page: int = 1) -> bytes:
        """画像の指定ページを、向きを補正した RGB PNG に正規化する。"""
        try:
            with Image.open(io.BytesIO(data)) as source:
                page_count = int(getattr(source, "n_frames", 1))
                if page < 1 or page > page_count:
                    raise ValueError(
                        f"ページ番号が範囲外です: {page}（全{page_count}ページ・1始まり）"
                    )
                source.seek(page - 1)
                image = ImageOps.exif_transpose(source.copy())
                # 透過図面を単純に RGB 化すると透明部分が黒くなり、黒線を読めなくする。
                # 白い用紙へ合成してから正規化する。
                if "A" in image.getbands() or "transparency" in image.info:
                    rgba = image.convert("RGBA")
                    background = Image.new("RGBA", rgba.size, "white")
                    image = Image.alpha_composite(background, rgba).convert("RGB")
                else:
                    image = image.convert("RGB")
        except ValueError:
            raise
        except (OSError, EOFError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError("画像を読み取れませんでした（破損の可能性）") from exc

        buf = io.BytesIO()
        image.save(buf, format="PNG")
        return buf.getvalue()

    @staticmethod
    def prepare_image(
        data: bytes,
        page: int = 1,
        dpi: int = DEFAULT_DPI,
        validated_page_count: int | None = None,
        enable_large_jww_tiling: bool = False,
        enable_pdf_tiling: bool = False,
        jww_regions: list[dict] | None = None,
    ) -> tuple[bytes, str, dict]:
        """AI Vision へ渡す画像データを準備する

        - PDF → 指定ページを PNG 化（enable_pdf_tiling=True時だけ分割読取を明示指定）
        - PNG/JPEG → 検証後そのまま（実体 MIME を正しく返す）
        - WebP/BMP/TIFF → 指定ページを RGB PNG に正規化
        - JWW → ベクトル・文字要素を直接解析して PNG に内部描画
        - 実体不明 → ValueError（拡張子偽装・破損ファイルの入口遮断）

        Returns:
            (image_bytes, mime_type, meta)
            meta: {"source": "pdf"|"image", "page": int, "page_count": int}
        """
        mime = DrawingPreprocessService.detect_mime(data)
        if jww_regions and mime != JWW_MIME:
            raise ValueError("範囲指定はJWWだけに使用できます。")
        if mime == "application/pdf":
            if validated_page_count is None:
                try:
                    page_count = DrawingPreprocessService.pdf_page_count(data)
                except Exception as exc:
                    raise ValueError("PDF を読み取れませんでした（破損の可能性）") from exc
            else:
                page_count = int(validated_page_count)
            if page < 1 or page > page_count:
                raise ValueError(
                    f"ページ番号が範囲外です: {page}（全{page_count}ページ・1始まり）"
                )
            png = DrawingPreprocessService.pdf_page_to_png_bytes(data, page, dpi=dpi)
            logger.info(f"PDF preprocess: page {page}/{page_count} → PNG {len(png)} bytes")
            meta = {"source": "pdf", "page": page, "page_count": page_count}
            if enable_pdf_tiling is True:
                # Keep the original page raster byte-for-byte. Only the context
                # overview may be resized by the tiler; member crops are not.
                with Image.open(io.BytesIO(png)) as rendered:
                    meta.update(
                        use_tiled_extraction=True, render_dpi=dpi,
                        image_width=rendered.width, image_height=rendered.height,
                        render_long_side=max(rendered.size),
                    )
            return png, "image/png", meta
        if mime in SUPPORTED_IMAGE_MIMES:
            # 保管時に全フレームを検証済みなら、頁ループごとに再び全フレームを
            # decodeしない。未検証の都度アップロードだけは従来どおり全頁検査する。
            page_count = (
                int(validated_page_count)
                if validated_page_count is not None
                else DrawingPreprocessService.image_page_count(data)
            )
            if page_count < 1 or page_count > MAX_IMAGE_PAGES:
                raise ValueError(
                    f"画像のページ数が不正です: {page_count}（上限{MAX_IMAGE_PAGES}頁）"
                )
            if page < 1 or page > page_count:
                raise ValueError(
                    f"ページ番号が範囲外です: {page}（全{page_count}ページ・1始まり）"
                )
            if mime in ("image/png", "image/jpeg") and page == 1:
                # image_page_count() が実体を開いているため、マジックだけの偽装はここへ来ない。
                return data, mime, {"source": "image", "page": 1, "page_count": page_count}
            png = DrawingPreprocessService.image_page_to_png_bytes(data, page)
            logger.info(
                f"Image preprocess: {mime} page {page}/{page_count} → PNG {len(png)} bytes"
            )
            return png, "image/png", {
                "source": "image", "page": page, "page_count": page_count,
                "source_mime": mime,
            }
        if mime == JWW_MIME:
            if validated_page_count not in (None, 1):
                raise ValueError("JWWの検証済みページ数が1ではありません")
            if page != 1:
                raise ValueError(
                    f"ページ番号が範囲外です: {page}（JWWは全1ページ・1始まり）"
                )
            # PDFのdpi引数と同じ呼び出し契約を保ち、用途別に描画量を調整する。
            # AI既定200dpi相当=4096px、分類100=2048px、サムネイル40=1024px。
            long_side = max(1024, min(8192, round(DEFAULT_JWW_LONG_SIDE * dpi / DEFAULT_DPI)))
            png, jww_meta = JwwPreprocessService.render_png(
                data,
                long_side=long_side,
                enable_large_jww_tiling=enable_large_jww_tiling,
                **({"jww_regions": jww_regions} if jww_regions else {}),
            )
            logger.info(
                "JWW preprocess: %s entities → PNG %sx%s %s bytes",
                jww_meta["entity_count"], jww_meta["image_width"],
                jww_meta["image_height"], len(png),
            )
            return png, "image/png", {
                "source": "jww", "page": 1, "page_count": 1,
                "source_mime": JWW_MIME, **jww_meta,
            }
        raise ValueError(DrawingPreprocessService.unsupported_format_message())
