"""図面保管（2026-07-28 フェーズ1-3）の回帰テスト

固定する仕様:
- 実体バイトで MIME 判定・サイズ上限 300MB・PDF はページ数を台帳に記録
- サムネイルは低解像度 PNG（幅280px）・ディスクキャッシュ
- 実体消失は FileNotFoundError（再アップロード案内につながる明示エラー）
"""
import io
import os
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select

from src.db.models import Drawing, Project
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.drawing_service import (
    CONTENT_VALIDATION_VERSION,
    MAX_DRAWING_BYTES,
    DrawingService,
)
from src.services.jww_preprocess_service import JWW_MAGIC, JWW_MIME


def _png_bytes(w=600, h=400) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, format="PNG")
    return buf.getvalue()


def _image_bytes(image_format: str, w=600, h=400) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, format=image_format)
    return buf.getvalue()


def _multipage_tiff_bytes() -> bytes:
    buf = io.BytesIO()
    first = Image.new("RGB", (600, 400), "white")
    second = Image.new("RGB", (600, 400), "black")
    first.save(buf, format="TIFF", save_all=True, append_images=[second])
    return buf.getvalue()


async def _make_project(db, org, user):
    project = Project(id=uuid4(), organization_id=org.id,
                      name="図面保管テスト", created_by=user.id)
    db.add(project)
    await db.commit()
    return project


class TestDrawingService:
    async def test_save_and_thumbnail_roundtrip(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        row = await DrawingService.save_upload(
            async_db_session, project.id, "plan.png", _png_bytes())
        assert row.mime == "image/png"
        assert row.page_count == 1
        assert row.content_validation_version == CONTENT_VALIDATION_VERSION
        assert len(row.content_sha256) == 64

        data = DrawingService.thumbnail_png(row, 1)
        img = Image.open(io.BytesIO(data))
        assert img.width == 280

        # 2回目はディスクキャッシュから（内容一致）
        assert DrawingService.thumbnail_png(row, 1) == data

        assert DrawingService.read_bytes(row) == _png_bytes()
        DrawingService.delete_files(row)
        with pytest.raises(FileNotFoundError):
            DrawingService.read_bytes(row)

    async def test_unknown_format_rejected(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        with pytest.raises(ValueError):
            await DrawingService.save_upload(
                async_db_session, project.id, "bad.bin", b"not-an-image")

    @pytest.mark.parametrize(
        ("filename", "image_format", "expected_mime"),
        [
            ("plan.webp", "WEBP", "image/webp"),
            ("plan.bmp", "BMP", "image/bmp"),
        ],
    )
    async def test_additional_image_save_and_thumbnail(
        self, async_db_session, test_organization, test_user,
        filename, image_format, expected_mime,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        row = await DrawingService.save_upload(
            async_db_session, project.id, filename, _image_bytes(image_format),
        )
        assert row.mime == expected_mime
        assert row.page_count == 1
        assert Image.open(io.BytesIO(DrawingService.thumbnail_png(row, 1))).width == 280
        DrawingService.delete_files(row)

    async def test_multipage_tiff_save_and_page_preview(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        row = await DrawingService.save_upload(
            async_db_session, project.id, "plan.tif", _multipage_tiff_bytes(),
        )
        assert row.mime == "image/tiff"
        assert row.page_count == 2

        second_page = Image.open(io.BytesIO(DrawingService.page_png(row, 2)))
        assert second_page.getpixel((0, 0)) == (0, 0, 0)
        DrawingService.delete_files(row)

    async def test_corrupt_image_rejected_before_storage(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        with pytest.raises(ValueError, match="画像を読み取れません"):
            await DrawingService.save_upload(
                async_db_session, project.id, "broken.png", b"\x89PNG\r\n\x1a\nfake",
            )

    @pytest.mark.parametrize(
        ("filename", "image_format", "truncated_bytes"),
        [
            ("truncated-tail.png", "PNG", 1),
            ("truncated-pixels.png", "PNG", 40),
            ("truncated-tail.jpg", "JPEG", 1),
            ("truncated-pixels.jpg", "JPEG", 40),
        ],
    )
    async def test_truncated_image_rejected_before_storage(
        self, async_db_session, test_organization, test_user,
        filename, image_format, truncated_bytes,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        truncated = _image_bytes(image_format)[:-truncated_bytes]
        with Image.open(io.BytesIO(truncated)) as opened:
            assert opened.format == image_format

        with pytest.raises(ValueError, match="画像を読み取れません"):
            await DrawingService.save_upload(
                async_db_session, project.id, filename, truncated,
            )

        stored = (await async_db_session.execute(
            select(Drawing).where(Drawing.project_id == project.id)
        )).scalar_one_or_none()
        assert stored is None

    async def test_jww_original_is_stored_without_manual_conversion(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        raw = JWW_MAGIC + b"valid-fixture"
        with patch.object(DrawingPreprocessService, "page_count", return_value=1):
            row = await DrawingService.save_upload(
                async_db_session, project.id, "foundation-plan.jww", raw,
            )
        assert row.mime == JWW_MIME
        assert row.path.endswith(".jww")
        assert DrawingService.read_bytes(row) == raw
        DrawingService.delete_files(row)

    async def test_size_limit(self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        oversized = b"%PDF-" + b"0" * (MAX_DRAWING_BYTES + 1)
        with pytest.raises(ValueError):
            await DrawingService.save_upload(
                async_db_session, project.id, "big.pdf", oversized)

    async def test_commit_failure_rolls_back_and_removes_original(
        self, async_db_session, test_organization, test_user, monkeypatch, tmp_path,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        rollback = AsyncMock(wraps=async_db_session.rollback)
        monkeypatch.setattr(async_db_session, "rollback", rollback)
        monkeypatch.setattr(
            async_db_session,
            "commit",
            AsyncMock(side_effect=RuntimeError("simulated commit failure")),
        )
        monkeypatch.setattr(
            "src.services.drawing_service._upload_root", lambda: str(tmp_path),
        )

        with pytest.raises(RuntimeError, match="simulated commit failure"):
            await DrawingService.save_upload(
                async_db_session, project.id, "plan.png", _png_bytes(),
            )

        rollback.assert_awaited_once()
        assert not [path for path in tmp_path.rglob("*") if path.is_file()]

    async def test_legacy_drawing_is_fully_revalidated_once(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        row = await DrawingService.save_upload(
            async_db_session, project.id, "legacy.png", _png_bytes(),
        )
        row.content_sha256 = None
        row.content_validation_version = None
        await async_db_session.commit()

        original = DrawingPreprocessService.page_count
        with patch.object(
            DrawingPreprocessService, "page_count", wraps=original,
        ) as validator:
            content, page_count = await DrawingService.validated_content(
                async_db_session, row,
            )

        assert page_count == 1
        assert content == _png_bytes()
        validator.assert_called_once()
        assert row.content_validation_version == CONTENT_VALIDATION_VERSION
        assert len(row.content_sha256) == 64
        DrawingService.delete_files(row)

    async def test_legacy_corrupt_image_is_not_trusted_by_stored_page_count(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        row = await DrawingService.save_upload(
            async_db_session, project.id, "legacy.png", _png_bytes(),
        )
        row.content_sha256 = None
        row.content_validation_version = None
        await async_db_session.commit()
        with open(row.path, "wb") as stream:
            stream.write(_png_bytes()[:-1])

        with pytest.raises(ValueError, match="画像を読み取れません"):
            await DrawingService.validated_content(async_db_session, row)

        assert row.content_validation_version is None
        assert row.content_sha256 is None
        DrawingService.delete_files(row)

    async def test_delete_commit_failure_restores_original_and_cache(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        row = await DrawingService.save_upload(
            async_db_session, project.id, "plan.png", _png_bytes(),
        )
        DrawingService.thumbnail_png(row, 1)
        original_path = row.path
        original = Path(original_path)
        related_before = sorted(
            path for path in [original_path, *map(str, original.parent.glob(original.name + ".p*"))]
            if os.path.exists(path)
        )

        with patch.object(
            async_db_session, "commit",
            AsyncMock(side_effect=RuntimeError("simulated delete commit failure")),
        ):
            with pytest.raises(RuntimeError, match="simulated delete commit failure"):
                await DrawingService.delete_record_and_files(async_db_session, row)

        assert related_before
        assert all(os.path.exists(path) for path in related_before)
        assert not list(original.parent.glob("*.deleting.*"))
        # rollback後のORM属性はexpireされるため、同期cleanupでrow.pathを再読込しない。
        # 退避前に捕捉した実パスを使い、復元できたファイルだけを片付ける。
        for path in related_before:
            Path(path).unlink(missing_ok=True)

    async def test_thumbnail_page_out_of_range(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        row = await DrawingService.save_upload(
            async_db_session, project.id, "plan.png", _png_bytes())
        with pytest.raises(ValueError):
            DrawingService.thumbnail_png(row, 2)
        DrawingService.delete_files(row)
