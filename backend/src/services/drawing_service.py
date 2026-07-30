"""図面ファイル保管サービス（2026-07-28 フェーズ1-3）

UACJ 級（129MB・202頁）の図面を毎回アップロードし直さず、一度保管して
取込・寸法表読取・ページプレビューが参照する。実体はディスク・台帳は drawings。
"""
import io
import logging
import os
from uuid import UUID, uuid4

from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Drawing
from src.services.drawing_preprocess_service import DrawingPreprocessService

logger = logging.getLogger(__name__)

# UACJ 実図面 129MB の倍以上の余裕。これを超えるものは分割を案内する
MAX_DRAWING_BYTES = 300 * 1024 * 1024
THUMB_WIDTH = 280   # ページ選択用サムネイルの幅（px）
THUMB_DPI = 40      # サムネイル変換の解像度（軽量・全文判読は目的でない）
# 照合表示用（3-3 視覚トレーサビリティ）: 図面の寸法文字を人間が読める解像度。
# サムネイル(280px)では符号も寸法も読めず「目で検算する」目的を満たさない。
VIEW_WIDTH = 1800
VIEW_DPI = 150

_EXT_BY_MIME = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg"}


def _upload_root() -> str:
    return "/app/uploads" if os.path.exists("/app/uploads") else "./uploads"


class DrawingService:

    @staticmethod
    async def save_upload(
        db: AsyncSession, project_id: UUID, filename: str, content: bytes,
    ) -> Drawing:
        """アップロードされた図面を検証して保管する。

        Raises:
            ValueError: 未対応形式・サイズ超過・破損PDF
        """
        if len(content) > MAX_DRAWING_BYTES:
            raise ValueError(
                f"ファイルが大きすぎます（{len(content) // (1024*1024)}MB・"
                f"上限 {MAX_DRAWING_BYTES // (1024*1024)}MB）。PDF の分割をご検討ください")
        mime = DrawingPreprocessService.detect_mime(content)
        if mime is None:
            raise ValueError("対応していないファイル形式です（PDF/PNG/JPEG の実体のみ）")

        page_count = 1
        if mime == "application/pdf":
            try:
                page_count = DrawingPreprocessService.pdf_page_count(content)
            except Exception:
                raise ValueError("PDF を読み取れませんでした（破損の可能性）")

        drawing_id = uuid4()
        dir_path = os.path.join(_upload_root(), "drawings", str(project_id))
        os.makedirs(dir_path, exist_ok=True)
        path = os.path.join(dir_path, f"{drawing_id}{_EXT_BY_MIME[mime]}")
        with open(path, "wb") as f:
            f.write(content)

        row = Drawing(
            id=drawing_id, project_id=project_id,
            filename=filename or f"drawing{_EXT_BY_MIME[mime]}",
            mime=mime, size_bytes=len(content),
            page_count=page_count, path=path,
        )
        db.add(row)
        await db.commit()
        logger.info(f"図面保管: {filename} {len(content)//1024}KB {page_count}頁 → {path}")
        return row

    @staticmethod
    async def get_for_project(
        db: AsyncSession, drawing_id: UUID, project_id: UUID,
    ) -> Drawing | None:
        return (await db.execute(
            select(Drawing).where(Drawing.id == drawing_id,
                                  Drawing.project_id == project_id)
        )).scalar_one_or_none()

    @staticmethod
    def read_bytes(drawing: Drawing) -> bytes:
        """保管済み実体の読み出し。台帳とディスクの不整合は明示エラーにする"""
        if not os.path.exists(drawing.path):
            raise FileNotFoundError(
                f"図面の実体ファイルが見つかりません（{drawing.filename}）。再アップロードしてください")
        with open(drawing.path, "rb") as f:
            return f.read()

    @staticmethod
    def thumbnail_png(drawing: Drawing, page: int) -> bytes:
        """ページ選択用サムネイル（ディスクキャッシュ付き・低解像度）"""
        if page < 1 or page > drawing.page_count:
            raise ValueError(f"ページ番号が範囲外です: {page}（全{drawing.page_count}頁）")

        cache_path = f"{drawing.path}.p{page}.thumb.png"
        if os.path.exists(cache_path):
            with open(cache_path, "rb") as f:
                return f.read()

        content = DrawingService.read_bytes(drawing)
        if drawing.mime == "application/pdf":
            png = DrawingPreprocessService.pdf_page_to_png_bytes(content, page, dpi=THUMB_DPI)
            img = Image.open(io.BytesIO(png))
        else:
            img = Image.open(io.BytesIO(content))

        ratio = THUMB_WIDTH / img.width
        img = img.convert("RGB").resize((THUMB_WIDTH, max(1, int(img.height * ratio))))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data = buf.getvalue()
        with open(cache_path, "wb") as f:
            f.write(data)
        return data

    @staticmethod
    def page_png(drawing: Drawing, page: int) -> bytes:
        """照合表示用のページ画像（3-3 視覚トレーサビリティ・ディスクキャッシュ付き）

        サムネイルと違い「図面の寸法・符号を人間が読める」ことが目的なので
        解像度を上げる。202頁級でも指定1頁だけを変換するため全体コストは増えない。
        """
        if page < 1 or page > drawing.page_count:
            raise ValueError(f"ページ番号が範囲外です: {page}（全{drawing.page_count}頁）")

        cache_path = f"{drawing.path}.p{page}.view.png"
        if os.path.exists(cache_path):
            with open(cache_path, "rb") as f:
                return f.read()

        content = DrawingService.read_bytes(drawing)
        if drawing.mime == "application/pdf":
            png = DrawingPreprocessService.pdf_page_to_png_bytes(content, page, dpi=VIEW_DPI)
            img = Image.open(io.BytesIO(png))
        else:
            img = Image.open(io.BytesIO(content))

        # 元が小さい図面を引き伸ばしても情報は増えないため縮小方向のみ適用する
        if img.width > VIEW_WIDTH:
            ratio = VIEW_WIDTH / img.width
            img = img.resize((VIEW_WIDTH, max(1, int(img.height * ratio))))
        img = img.convert("RGB")

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data = buf.getvalue()
        with open(cache_path, "wb") as f:
            f.write(data)
        return data

    @staticmethod
    def delete_files(drawing: Drawing) -> None:
        """実体とサムネイルキャッシュを削除（台帳削除とセットで呼ぶ）"""
        dir_path = os.path.dirname(drawing.path)
        base = os.path.basename(drawing.path)
        try:
            for name in os.listdir(dir_path):
                if name == base or name.startswith(base + ".p"):
                    os.remove(os.path.join(dir_path, name))
        except OSError as e:
            logger.warning(f"図面ファイル削除に失敗: {e}")
