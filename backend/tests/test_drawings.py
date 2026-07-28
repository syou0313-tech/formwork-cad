"""図面保管（2026-07-28 フェーズ1-3）の回帰テスト

固定する仕様:
- 実体バイトで MIME 判定・サイズ上限 300MB・PDF はページ数を台帳に記録
- サムネイルは低解像度 PNG（幅280px）・ディスクキャッシュ
- 実体消失は FileNotFoundError（再アップロード案内につながる明示エラー）
"""
import io
from uuid import uuid4

import pytest
from PIL import Image

from src.db.models import Project
from src.services.drawing_service import DrawingService, MAX_DRAWING_BYTES


def _png_bytes(w=600, h=400) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, format="PNG")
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

    async def test_size_limit(self, async_db_session, test_organization, test_user):
        project = await _make_project(async_db_session, test_organization, test_user)
        oversized = b"%PDF-" + b"0" * (MAX_DRAWING_BYTES + 1)
        with pytest.raises(ValueError):
            await DrawingService.save_upload(
                async_db_session, project.id, "big.pdf", oversized)

    async def test_thumbnail_page_out_of_range(
        self, async_db_session, test_organization, test_user,
    ):
        project = await _make_project(async_db_session, test_organization, test_user)
        row = await DrawingService.save_upload(
            async_db_session, project.id, "plan.png", _png_bytes())
        with pytest.raises(ValueError):
            DrawingService.thumbnail_png(row, 2)
        DrawingService.delete_files(row)
