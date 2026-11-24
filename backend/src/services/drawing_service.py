"""図面ファイル保管サービス（2026-07-28 フェーズ1-3）

UACJ 級（129MB・202頁）の図面を毎回アップロードし直さず、一度保管して
取込・寸法表読取・ページプレビューが参照する。実体はディスク・台帳は drawings。
"""
import asyncio
import hashlib
import io
import logging
import math
import os
import threading
from uuid import UUID, uuid4

from PIL import Image
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Drawing
from src.services.drawing_preprocess_service import DrawingPreprocessService, SUPPORTED_IMAGE_MIMES
from src.services.jww_preprocess_service import JWW_MIME, JwwPreprocessService

logger = logging.getLogger(__name__)

# UACJ 実図面 129MB の倍以上の余裕。これを超えるものは分割を案内する
MAX_DRAWING_BYTES = 300 * 1024 * 1024
THUMB_WIDTH = 280   # ページ選択用サムネイルの幅（px）
THUMB_DPI = 40      # サムネイル変換の解像度（軽量・全文判読は目的でない）
# 照合表示用（3-3 視覚トレーサビリティ）: 図面の寸法文字を人間が読める解像度。
# サムネイル(280px)では符号も寸法も読めず「目で検算する」目的を満たさない。
# 一番細かい段は 450dpi を目標に、1 枚の画素数の上限に収まる解像度を頁の大きさから選ぶ
# （A4=450・A3=約 413。画素数の上限は pdf.js の既定と同じ考え方）。
# 細い線は 1 画素で描かれるので、細かい 1 枚を縮めて見せると線が薄くなる。段ごとに描き直し、
# 画面が表示の大きさに合う段を選ぶ（frontend/src/utils/drawingImageLevel.ts と対）
VIEW_DPI = 450
VIEW_MAX_PIXELS = 33_000_000
VIEW_LEVELS = (1, 2, 3)
VIEW_BASE_LONG_SIDE = 1800       # 全体の表示用（前の版の幅）
VIEW_MAX_LONG_SIDE = 10_000      # 極端に細長い頁
VIEW_FALLBACK_LONG_SIDE = 4000   # 頁の大きさを読めない PDF
VIEW_JWW_LONG_SIDE = 5700        # 正方形でも画素数の上限に収まる
# 写真のような頁（色の付いたスキャンなど）は PNG が大きくなるので、この大きさまで縮める。
# 前の版（幅 1800）より粗くはしない
VIEW_MAX_BYTES = 12 * 1024 * 1024
VIEW_MIN_LONG_SIDE = 2600
# 表示用の画像の作り方を変えたら上げる（置き場の名前と ETag に入る。前の版の作り置きを返さない）
VIEW_VERSION = "v3"
# 1 枚が約 100MB の画素になる。同時に何枚も作って API を落とさない
_view_render_lock = threading.Lock()

# この値を変えた版は、保存済み行を初回利用時にもう一度完全検証する。
# page_count だけでは旧validatorを通ったか判定できないため、必ず実体SHAと対にする。
CONTENT_VALIDATION_VERSION = "full-decode-v1"

_EXT_BY_MIME = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/tiff": ".tif",
    "application/x-jww": ".jww",
}


def _upload_root() -> str:
    return "/app/uploads" if os.path.exists("/app/uploads") else "./uploads"


def _write_atomic(path: str, content: bytes) -> None:
    """部分書込みを完成ファイルとして露出させず保存する。"""
    temporary_path = f"{path}.uploading"
    try:
        with open(temporary_path, "xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    finally:
        # write/fsync/replace のどこで失敗しても原本断片を残さない。
        try:
            os.unlink(temporary_path)
        except FileNotFoundError:
            pass


def _write_cache(path: str, content: bytes) -> None:
    """作りかけの画像を、ほかの要求に読ませない（名前の先頭が原本と同じなので、残っても原本と一緒に消える）。"""
    temporary_path = f"{path}.{uuid4().hex}.tmp"
    try:
        with open(temporary_path, "xb") as stream:
            stream.write(content)
        os.replace(temporary_path, path)
    finally:
        try:
            os.unlink(temporary_path)
        except FileNotFoundError:
            pass


def _read_cache(path: str) -> bytes | None:
    try:
        with open(path, "rb") as stream:
            return stream.read()
    except FileNotFoundError:
        return None


def _shrink(image: Image.Image, ratio: float) -> Image.Image:
    return image.resize(
        (max(1, int(image.width * ratio)), max(1, int(image.height * ratio))),
        Image.Resampling.LANCZOS,
    )


def _png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def pdf_view_long_side(width: float, height: float) -> int:
    """頁の大きさ（ポイント）から、表示用の画像の長い辺（画素）を決める。"""
    dpi = min(VIEW_DPI, math.sqrt(VIEW_MAX_PIXELS / (width * height)) * 72)
    return max(1, min(VIEW_MAX_LONG_SIDE, int(max(width, height) * dpi / 72)))


def _level_long_side(full: int, level: int) -> int:
    """段の長い辺（画素）。粗い段は全体の表示用、細かい段は full、間の段はその相乗平均。"""
    base = min(full, VIEW_BASE_LONG_SIDE)
    return {1: base, 2: round(math.sqrt(base * full)), 3: full}[level]


def _sha256_hex(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _related_files(path: str) -> list[str]:
    """原本と、この原本から生成したページキャッシュだけを列挙する。"""
    dir_path = os.path.dirname(path)
    base = os.path.basename(path)
    try:
        return [
            os.path.join(dir_path, name)
            for name in os.listdir(dir_path)
            if name == base or name.startswith(base + ".p")
        ]
    except FileNotFoundError:
        return []


def _stage_delete_files(path: str, token: str) -> list[tuple[str, str]]:
    """同一FS内のrenameで原本群を一時退避する。途中失敗なら全て復元する。"""
    staged: list[tuple[str, str]] = []
    try:
        for source in _related_files(path):
            tombstone = f"{source}.deleting.{token}"
            os.replace(source, tombstone)
            staged.append((source, tombstone))
        return staged
    except Exception:
        for source, tombstone in reversed(staged):
            try:
                os.replace(tombstone, source)
            except OSError:
                logger.exception("図面削除の一時退避を復元できませんでした: %s", source)
        raise


def _restore_staged_files(staged: list[tuple[str, str]]) -> None:
    for source, tombstone in reversed(staged):
        try:
            os.replace(tombstone, source)
        except FileNotFoundError:
            pass
        except OSError:
            logger.exception("図面削除失敗後に原本を復元できませんでした: %s", source)


def _purge_staged_files(staged: list[tuple[str, str]]) -> None:
    for _source, tombstone in staged:
        try:
            os.unlink(tombstone)
        except FileNotFoundError:
            pass


class DrawingService:

    @staticmethod
    async def save_upload(
        db: AsyncSession, project_id: UUID, filename: str, content: bytes,
    ) -> Drawing:
        """アップロードされた図面を検証して保管する。

        Raises:
            ValueError: 未対応形式・サイズ超過・破損ファイル
        """
        if len(content) > MAX_DRAWING_BYTES:
            raise ValueError(
                f"ファイルが大きすぎます（{len(content) // (1024*1024)}MB・"
                f"上限 {MAX_DRAWING_BYTES // (1024*1024)}MB）。"
                "複数ページのファイルは分割をご検討ください")
        mime = DrawingPreprocessService.detect_mime(content)
        if mime is None:
            raise ValueError(DrawingPreprocessService.unsupported_format_message())

        # マジックだけでなく、JWW解析器/PDF・画像デコーダーで実体を開けることまで確認する。
        # これにより拡張子偽装や途中で切れた画像を保管後まで持ち越さない。
        # JWW展開・全画像フレームdecode・pdfinfoはCPU/プロセスI/Oを伴うため、
        # FastAPIのevent loopを占有しないスレッドで実行する。
        page_count = await asyncio.to_thread(DrawingPreprocessService.page_count, content)
        content_sha256 = await asyncio.to_thread(_sha256_hex, content)

        drawing_id = uuid4()
        dir_path = os.path.join(_upload_root(), "drawings", str(project_id))
        await asyncio.to_thread(os.makedirs, dir_path, exist_ok=True)
        path = os.path.join(dir_path, f"{drawing_id}{_EXT_BY_MIME[mime]}")
        await asyncio.to_thread(_write_atomic, path, content)

        try:
            row = Drawing(
                id=drawing_id, project_id=project_id,
                filename=filename or f"drawing{_EXT_BY_MIME[mime]}",
                mime=mime, size_bytes=len(content),
                page_count=page_count, path=path,
                content_sha256=content_sha256,
                content_validation_version=CONTENT_VALIDATION_VERSION,
            )
            db.add(row)
            await db.commit()
        except Exception:
            # 台帳commitが失敗した原本をディスクだけへ孤児化させない。
            # rollback/削除の失敗で元の例外を隠さず、双方をログへ残す。
            try:
                await db.rollback()
            except Exception:
                logger.exception("図面台帳commit失敗後のrollbackにも失敗しました")
            try:
                await asyncio.to_thread(os.unlink, path)
            except FileNotFoundError:
                pass
            except OSError:
                logger.exception("図面台帳commit失敗後に原本を削除できませんでした: %s", path)
            raise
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
    async def validated_content(
        db: AsyncSession, drawing: Drawing,
    ) -> tuple[bytes, int]:
        """保管済み実体を読み、現行validatorの通過を保証する。

        旧行（version/hash が NULL）や、実体が保存後に変化した行は全頁を再検証し、
        成功した場合だけ現行version/hashを永続化する。これにより多頁TIFFを頁ごとに
        O(n)回decodeせずに済みつつ、旧データを検証済みと誤認しない。
        """
        content = await asyncio.to_thread(DrawingService.read_bytes, drawing)
        digest = await asyncio.to_thread(_sha256_hex, content)
        is_current = (
            drawing.content_validation_version == CONTENT_VALIDATION_VERSION
            and drawing.content_sha256 == digest
        )
        if is_current:
            return content, int(drawing.page_count)

        page_count = await asyncio.to_thread(DrawingPreprocessService.page_count, content)
        detected_mime = DrawingPreprocessService.detect_mime(content)
        if detected_mime is None:
            raise ValueError(DrawingPreprocessService.unsupported_format_message())

        # 実体差し替わり時に以前のサムネイルを返さない。原本そのものは残す。
        if drawing.content_sha256 not in (None, digest):
            await asyncio.to_thread(DrawingService.delete_cache_files, drawing)

        drawing.mime = detected_mime
        drawing.size_bytes = len(content)
        drawing.page_count = page_count
        drawing.content_sha256 = digest
        drawing.content_validation_version = CONTENT_VALIDATION_VERSION
        try:
            await db.commit()
        except Exception:
            await db.rollback()
            raise
        return content, page_count

    @staticmethod
    def _validated_page_count_for_content(drawing: Drawing, content: bytes) -> int:
        """同期利用でも旧行を素通りさせない（永続化は validated_content が担当）。"""
        digest = _sha256_hex(content)
        if (
            drawing.content_validation_version == CONTENT_VALIDATION_VERSION
            and drawing.content_sha256 == digest
        ):
            return int(drawing.page_count)
        return DrawingPreprocessService.page_count(content)

    @staticmethod
    def thumbnail_png(
        drawing: Drawing,
        page: int,
        content: bytes | None = None,
        validated_page_count: int | None = None,
    ) -> bytes:
        """ページ選択用サムネイル（ディスクキャッシュ付き・低解像度）"""
        content = content if content is not None else DrawingService.read_bytes(drawing)
        page_count = (
            int(validated_page_count)
            if validated_page_count is not None
            else DrawingService._validated_page_count_for_content(drawing, content)
        )
        if page < 1 or page > page_count:
            raise ValueError(f"ページ番号が範囲外です: {page}（全{page_count}頁）")

        cache_path = f"{drawing.path}.p{page}.{_sha256_hex(content)[:12]}.thumb.png"
        if os.path.exists(cache_path):
            with open(cache_path, "rb") as f:
                return f.read()

        png, _mime, _meta = DrawingPreprocessService.prepare_image(
            content, page=page, dpi=THUMB_DPI,
            validated_page_count=page_count,
        )
        img = Image.open(io.BytesIO(png))

        ratio = THUMB_WIDTH / img.width
        img = img.convert("RGB").resize((THUMB_WIDTH, max(1, int(img.height * ratio))))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data = buf.getvalue()
        with open(cache_path, "wb") as f:
            f.write(data)
        return data

    @staticmethod
    def page_png(
        drawing: Drawing,
        page: int,
        content: bytes | None = None,
        validated_page_count: int | None = None,
        level: int = 1,
    ) -> bytes:
        """照合表示用のページ画像（3-3 視覚トレーサビリティ・ディスクキャッシュ付き）

        サムネイルと違い「図面の寸法・符号を人間が読める」ことが目的なので
        解像度を上げる（level 1 が全体の表示用・3 が一番細かい）。202頁級でも指定1頁だけを変換するため全体コストは増えない。
        """
        content = content if content is not None else DrawingService.read_bytes(drawing)
        page_count = (
            int(validated_page_count)
            if validated_page_count is not None
            else DrawingService._validated_page_count_for_content(drawing, content)
        )
        if page < 1 or page > page_count:
            raise ValueError(f"ページ番号が範囲外です: {page}（全{page_count}頁）")

        if level not in VIEW_LEVELS:
            raise ValueError(f"図面の画像の段が範囲外です: {level}")
        # 作り方（向き・透過の扱い・解像度）の版を名前に入れる。前の版の作り置きは
        # 別の表示座標・別の解像度なので使わない
        cache_path = f"{drawing.path}.p{page}.{_sha256_hex(content)[:12]}.view-{VIEW_VERSION}-l{level}.png"
        data = _read_cache(cache_path)
        if data is not None:
            return data
        with _view_render_lock:
            data = _read_cache(cache_path)   # 待っている間に、同じ頁ができていることがある
            if data is None:
                data = DrawingService._render_view(content, page, level)
                _write_cache(cache_path, data)
        return data

    @staticmethod
    def _render_view(content: bytes, page: int, level: int) -> bytes:
        mime = DrawingPreprocessService.detect_mime(content)
        if mime == "application/pdf":
            box = DrawingPreprocessService.pdf_page_box(content, page)
            full = pdf_view_long_side(*box) if box else VIEW_FALLBACK_LONG_SIDE
            img = DrawingPreprocessService.pdf_page_to_image(
                content, page, _level_long_side(full, level)).convert("RGB")
        elif mime == JWW_MIME:
            png, _meta = JwwPreprocessService.render_png(
                content, long_side=_level_long_side(VIEW_JWW_LONG_SIDE, level))
            img = Image.open(io.BytesIO(png)).convert("RGB")
        elif mime in SUPPORTED_IMAGE_MIMES:
            img = Image.open(io.BytesIO(
                DrawingPreprocessService.image_page_to_png_bytes(content, page))).convert("RGB")
            # 元が小さい図面を引き伸ばしても情報は増えないため縮小方向のみ適用する
            longest = max(img.size)
            full = int(longest * min(1.0, math.sqrt(VIEW_MAX_PIXELS / (img.width * img.height))))
            target = _level_long_side(full, level)
            if target < longest:
                img = _shrink(img, target / longest)
        else:
            raise ValueError(DrawingPreprocessService.unsupported_format_message())

        data = _png(img)
        while len(data) > VIEW_MAX_BYTES and max(img.size) > VIEW_MIN_LONG_SIDE:
            ratio = min(0.9, math.sqrt(VIEW_MAX_BYTES / len(data)))
            img = _shrink(img, max(ratio, VIEW_MIN_LONG_SIDE / max(img.size)))
            data = _png(img)
        return data

    @staticmethod
    def view_etag(content_sha256: str, page: int, level: int = 1) -> str:
        """表示用の画像の版（原図の中身・頁・作り方・段）。"""
        return f'"{content_sha256}-p{page}-{VIEW_VERSION}-l{level}"'

    @staticmethod
    def delete_files(drawing: Drawing) -> None:
        """実体とサムネイルキャッシュを削除（台帳削除とセットで呼ぶ）"""
        for path in _related_files(drawing.path):
            try:
                os.remove(path)
            except OSError as e:
                logger.warning(f"図面ファイル削除に失敗: {e}")

    @staticmethod
    def delete_cache_files(drawing: Drawing) -> None:
        """原本を残して、派生ページキャッシュだけを消す。"""
        for path in _related_files(drawing.path):
            if path == drawing.path:
                continue
            try:
                os.remove(path)
            except OSError as e:
                logger.warning(f"図面キャッシュ削除に失敗: {e}")

    @staticmethod
    async def delete_record_and_files(db: AsyncSession, drawing: Drawing) -> None:
        """原本を退避してDB削除をcommitし、失敗時は原本を復元する。"""
        staged = await asyncio.to_thread(
            _stage_delete_files, drawing.path, str(uuid4()),
        )
        try:
            await db.execute(delete(Drawing).where(Drawing.id == drawing.id))
            await db.commit()
        except Exception:
            try:
                await db.rollback()
            except Exception:
                logger.exception("図面削除commit失敗後のrollbackにも失敗しました")
            await asyncio.to_thread(_restore_staged_files, staged)
            raise

        try:
            await asyncio.to_thread(_purge_staged_files, staged)
        except OSError:
            # DB削除は確定済み。不可逆な原本消失ではなく隠し退避ファイルの残留なので、
            # API成功を覆さず運用ログへ残す。
            logger.exception("図面削除後の退避ファイル回収に失敗しました")
