"""図面入力前処理（PDF分割・MIME実体判定）の回帰テスト（2026-06-11 パイプライン整理）

固定する仕様:
- 正典 AI 取込経路は PDF を必ずページ画像化してから Vision へ渡す
  （旧実装は PDF 生バイトを mime_type="image/png" で送り構造的に壊れていた）
- 多ページ PDF は指定1ページだけを変換する（202頁級の全頁展開をしない）
- MIME は実体（マジックバイト）で判定し、拡張子・Content-Type を信用しない
"""
import io
import os
import sys
import tempfile
from unittest.mock import AsyncMock, patch

import pytest
from PIL import Image

from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.jww_preprocess_service import JWW_MAGIC, JWW_MIME, JwwPreprocessService

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def make_image(image_format: str, color: str = "white") -> bytes:
    """Pillow が再度デコードできる実画像を生成する。"""
    out = io.BytesIO()
    Image.new("RGB", (12, 8), color).save(out, format=image_format)
    return out.getvalue()


def make_multipage_tiff() -> bytes:
    out = io.BytesIO()
    first = Image.new("RGB", (12, 8), "red")
    second = Image.new("RGB", (12, 8), "blue")
    first.save(out, format="TIFF", save_all=True, append_images=[second])
    return out.getvalue()


def make_pdf(num_pages: int) -> bytes:
    """正しい xref を持つ最小 PDF を生成する（poppler が解釈できる素朴な空ページ群）"""
    objects = []
    kids = " ".join(f"{3 + i} 0 R" for i in range(num_pages))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {num_pages} >>".encode())
    for _ in range(num_pages):
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"

    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    ).encode()
    return bytes(out)


class TestDetectMime:

    def test_pdf_magic(self):
        assert DrawingPreprocessService.detect_mime(make_pdf(1)) == "application/pdf"

    def test_png_magic(self):
        assert DrawingPreprocessService.detect_mime(_PNG_MAGIC + b"fakebody") == "image/png"

    def test_jpeg_magic(self):
        assert DrawingPreprocessService.detect_mime(b"\xff\xd8\xff\xe0fakebody") == "image/jpeg"

    @pytest.mark.parametrize(
        ("image_format", "expected_mime"),
        [("WEBP", "image/webp"), ("BMP", "image/bmp"), ("TIFF", "image/tiff")],
    )
    def test_additional_image_magic(self, image_format, expected_mime):
        assert DrawingPreprocessService.detect_mime(
            make_image(image_format)
        ) == expected_mime

    def test_jww_magic(self):
        assert DrawingPreprocessService.detect_mime(JWW_MAGIC + b"fixture") == JWW_MIME

    def test_unknown_is_none(self):
        """拡張子偽装（実体が図面でないもの）は None ＝ 入口で遮断"""
        assert DrawingPreprocessService.detect_mime(b"MZ\x90\x00exe-body") is None
        assert DrawingPreprocessService.detect_mime(b"plain text") is None


class TestPdfPaging:

    def test_page_count(self):
        assert DrawingPreprocessService.pdf_page_count(make_pdf(3)) == 3
        assert DrawingPreprocessService.pdf_page_count(make_pdf(1)) == 1

    def test_single_page_converted_to_png(self):
        png = DrawingPreprocessService.pdf_page_to_png_bytes(make_pdf(3), page=2)
        assert png[:8] == _PNG_MAGIC, "指定ページが PNG 化される"

    def test_page_out_of_range_raises(self):
        with pytest.raises(ValueError, match="範囲外"):
            DrawingPreprocessService.pdf_page_to_png_bytes(make_pdf(3), page=4)
        with pytest.raises(ValueError, match="範囲外"):
            DrawingPreprocessService.pdf_page_to_png_bytes(make_pdf(3), page=0)


class TestPrepareImage:

    @staticmethod
    def _fake_jww_drawing():
        class FakeDrawing:
            jww_document = {
                "entities": [
                    {"type": "LINE"},
                    {"type": "CIRCLE", "flatness": 1.0},
                    {"type": "POINT"},
                    {"type": "TEXT"},
                ],
                "block_defs": [],
            }

            def to_dxf(self, **_kwargs):
                return {
                    "entities": [
                        {"type": "LINE", "x1": 0, "y1": 0, "x2": 100, "y2": 50},
                        {"type": "CIRCLE", "center_x": 50, "center_y": 25, "radius": 5},
                        {"type": "POINT", "x": 10, "y": 10},
                        {"type": "TEXT", "x": 20, "y": 20, "height": 3,
                         "rotation": 0, "content": "X1"},
                    ],
                }

            def audit(self, **_kwargs):
                return {"has_issues": False, "issue_codes": []}

            def bbox(self, **_kwargs):
                return {
                    "min_x": 0, "min_y": 0, "max_x": 100, "max_y": 50,
                    "width": 100, "height": 50,
                }

        return FakeDrawing()

    def test_pdf_prepared_as_png_with_meta(self):
        data, mime, meta = DrawingPreprocessService.prepare_image(make_pdf(3), page=2)
        assert mime == "image/png"
        assert data[:8] == _PNG_MAGIC
        assert meta == {"source": "pdf", "page": 2, "page_count": 3}

    def test_png_passthrough_with_true_mime(self):
        raw = make_image("PNG")
        data, mime, meta = DrawingPreprocessService.prepare_image(raw)
        assert data == raw and mime == "image/png"
        assert meta["source"] == "image"

    def test_jpeg_passthrough_with_true_mime(self):
        """旧実装の「JPEG も image/png として送信」を是正＝実体 MIME を返す"""
        raw = make_image("JPEG")
        data, mime, _ = DrawingPreprocessService.prepare_image(raw)
        assert data == raw and mime == "image/jpeg"

    @pytest.mark.parametrize(
        ("image_format", "truncated_bytes"),
        [("PNG", 1), ("PNG", 40), ("JPEG", 1), ("JPEG", 40)],
    )
    def test_truncated_passthrough_image_is_fully_decoded_and_rejected(
        self, image_format, truncated_bytes,
    ):
        out = io.BytesIO()
        Image.new("RGB", (100, 100), "white").save(out, format=image_format)
        truncated = out.getvalue()[:-truncated_bytes]

        # ヘッダーは正しく、Image.openだけなら通る途中切断を固定する。
        with Image.open(io.BytesIO(truncated)) as opened:
            assert opened.format == image_format
        with pytest.raises(ValueError, match="画像を読み取れません"):
            DrawingPreprocessService.prepare_image(truncated)

    @pytest.mark.parametrize("image_format", ["WEBP", "BMP", "TIFF"])
    def test_additional_images_are_normalized_to_png(self, image_format):
        data, mime, meta = DrawingPreprocessService.prepare_image(
            make_image(image_format)
        )
        assert data[:8] == _PNG_MAGIC
        assert mime == "image/png"
        assert meta["source_mime"] == f"image/{image_format.lower()}"

    def test_multipage_tiff_selects_requested_page(self):
        raw = make_multipage_tiff()
        assert DrawingPreprocessService.page_count(raw) == 2

        data, mime, meta = DrawingPreprocessService.prepare_image(raw, page=2)
        image = Image.open(io.BytesIO(data))
        assert mime == "image/png"
        assert meta["page"] == 2 and meta["page_count"] == 2
        assert image.getpixel((0, 0))[2] > image.getpixel((0, 0))[0]

    def test_validated_multipage_image_decodes_only_selected_page(self):
        raw = make_multipage_tiff()
        with patch.object(
            DrawingPreprocessService,
            "image_page_count",
            side_effect=AssertionError("全フレーム再検証を呼んではいけない"),
        ):
            data, mime, meta = DrawingPreprocessService.prepare_image(
                raw, page=2, validated_page_count=2,
            )

        image = Image.open(io.BytesIO(data))
        assert mime == "image/png"
        assert meta["page_count"] == 2
        assert image.getpixel((0, 0))[2] > image.getpixel((0, 0))[0]

    def test_multipage_tiff_rejects_truncated_later_frame(self):
        truncated = make_multipage_tiff()[:-40]
        with Image.open(io.BytesIO(truncated)) as opened:
            assert opened.n_frames == 2
            opened.seek(0)
            opened.load()

        with pytest.raises(ValueError, match="画像を読み取れません"):
            DrawingPreprocessService.page_count(truncated)

    def test_multipage_image_page_limit_is_enforced(self, monkeypatch):
        monkeypatch.setattr(
            "src.services.drawing_preprocess_service.MAX_IMAGE_PAGES", 1,
        )
        with pytest.raises(ValueError, match="ページ数が多すぎます"):
            DrawingPreprocessService.page_count(make_multipage_tiff())

    def test_multipage_image_total_pixel_limit_is_enforced(self, monkeypatch):
        monkeypatch.setattr(
            "src.services.drawing_preprocess_service.MAX_IMAGE_TOTAL_PIXELS", 100,
        )
        with pytest.raises(ValueError, match="画像全体の画素数が多すぎます"):
            DrawingPreprocessService.page_count(make_multipage_tiff())

    def test_pillow_decompression_bomb_warning_is_rejected(self, monkeypatch):
        # 12×8=96px。Warning閾値50、Error閾値100の間に置いて、警告を
        # 通常画像として許容しないことを固定する。
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 50)
        with pytest.raises(ValueError, match="画素数が大きすぎる"):
            DrawingPreprocessService.page_count(make_image("PNG"))

    def test_jww_is_validated_and_rendered_to_png(self, monkeypatch):
        # 単体テストは小さく描画する。実運用の既定は4096px。
        monkeypatch.setattr(
            "src.services.drawing_preprocess_service.DEFAULT_JWW_LONG_SIDE", 512,
        )
        with patch(
            "src.services.jww_preprocess_service._read_jww",
            return_value=self._fake_jww_drawing(),
        ):
            raw = JWW_MAGIC + b"valid-fixture"
            assert DrawingPreprocessService.page_count(raw) == 1
            data, mime, meta = DrawingPreprocessService.prepare_image(raw)

        assert data[:8] == _PNG_MAGIC
        assert mime == "image/png"
        assert meta["source"] == "jww"
        assert meta["source_mime"] == JWW_MIME
        assert meta["entity_count"] == 4

    def test_large_jww_tiling_is_opt_in_and_propagates_render_metadata(self):
        rendered_meta = {
            "entity_count": 200_000,
            "image_width": 8192,
            "image_height": 4096,
            "render_long_side": 8192,
            "use_tiled_extraction": True,
        }
        raw = JWW_MAGIC + b"large-fixture"

        with patch.object(
            JwwPreprocessService, "render_png",
            return_value=(make_image("PNG"), rendered_meta),
        ) as render:
            _data, mime, meta = DrawingPreprocessService.prepare_image(
                raw, enable_large_jww_tiling=True,
            )

        assert mime == "image/png"
        assert meta["use_tiled_extraction"] is True
        assert meta["render_long_side"] == 8192
        assert render.call_args.kwargs["enable_large_jww_tiling"] is True

    def test_default_jww_prepare_does_not_enable_large_tiling(self):
        rendered_meta = {
            "entity_count": 200_000,
            "image_width": 4096,
            "image_height": 2048,
            "render_long_side": 4096,
            "use_tiled_extraction": False,
        }
        raw = JWW_MAGIC + b"large-fixture"

        with patch(
            "src.services.drawing_preprocess_service.JwwPreprocessService.render_png",
            return_value=(make_image("PNG"), rendered_meta),
        ) as render:
            _data, _mime, meta = DrawingPreprocessService.prepare_image(raw)

        assert meta["use_tiled_extraction"] is False
        assert render.call_args.kwargs["enable_large_jww_tiling"] is False

    def test_corrupt_jww_raises_clear_error(self):
        with patch(
            "src.services.jww_preprocess_service._read_jww",
            side_effect=RuntimeError("parser failed"),
        ):
            with pytest.raises(ValueError, match="JWWを読み取れません"):
                DrawingPreprocessService.page_count(JWW_MAGIC + b"broken")

    def test_jww_rejects_page_two(self):
        with pytest.raises(ValueError, match="範囲外"):
            DrawingPreprocessService.prepare_image(JWW_MAGIC + b"fixture", page=2)

    @pytest.mark.parametrize(
        "raw",
        [_PNG_MAGIC + b"fakebody", b"\xff\xd8\xff\xe0fakebody", b"BMfakebody"],
    )
    def test_magic_only_corrupt_image_raises(self, raw):
        with pytest.raises(ValueError, match="画像を読み取れません"):
            DrawingPreprocessService.prepare_image(raw)

    def test_unsupported_raises(self):
        with pytest.raises(ValueError, match="対応していない"):
            DrawingPreprocessService.prepare_image(b"not a drawing")


# ============================================================
# API 入口の検証（inspect とページ範囲チェック）
# ============================================================

from uuid import uuid4  # noqa: E402

from sqlalchemy import select  # noqa: E402

from src.db.models import (  # noqa: E402
    BackgroundTask,
    Drawing,
    Floor,
    Organization,
    Project,
    TaskStatus,
    User,
)
from src.tasks.calculation_tasks import claim_pending_background_task  # noqa: E402


async def _make_project_floor(db, org_id, user_id):
    project = Project(id=uuid4(), name="WS1-PJ", description="",
                      organization_id=org_id, created_by=user_id)
    db.add(project)
    await db.commit()
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    await db.commit()
    return project, floor


class TestImportApiEntrance:

    async def test_background_task_can_be_claimed_only_once(
        self, async_db_session, test_organization: Organization,
    ):
        row = BackgroundTask(
            organization_id=test_organization.id,
            name="single-claim-test",
            status=TaskStatus.PENDING,
            result={"progress": 0},
        )
        async_db_session.add(row)
        await async_db_session.commit()

        assert await claim_pending_background_task(async_db_session, row.id) is True
        assert await claim_pending_background_task(async_db_session, row.id) is False
        await async_db_session.refresh(row)
        assert row.status == TaskStatus.RUNNING

    async def test_inspect_returns_page_count(
        self, client, async_db_session, test_user: User, test_organization: Organization, auth_cookies,
    ):
        project, floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        client.cookies.update(auth_cookies)
        resp = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/inspect",
            files={"file": ("drawing.pdf", make_pdf(5), "application/pdf")},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json() == {"mime": "application/pdf", "is_pdf": True, "page_count": 5}

    async def test_inspect_returns_multipage_tiff_count(
        self, client, async_db_session, test_user: User,
        test_organization: Organization, auth_cookies,
    ):
        project, floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        client.cookies.update(auth_cookies)
        resp = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/inspect",
            files={"file": ("drawing.tif", make_multipage_tiff(), "image/tiff")},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json() == {"mime": "image/tiff", "is_pdf": False, "page_count": 2}

    async def test_inspect_jww_dependency_failure_is_server_error(
        self, client, async_db_session, test_user: User,
        test_organization: Organization, auth_cookies,
    ):
        project, floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        client.cookies.update(auth_cookies)

        with patch.dict(sys.modules, {"ezjww": None}):
            resp = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai/inspect",
                files={"file": ("drawing.jww", JWW_MAGIC + b"fixture", "application/octet-stream")},
            )

        assert resp.status_code == 503, resp.text
        body = resp.json()["error"]
        assert body["code"] == "SERVICE_UNAVAILABLE"
        assert "入力ファイルの問題ではない" in body["message"]

    async def test_import_ai_page_out_of_range_400(
        self, client, async_db_session, test_user: User, test_organization: Organization, auth_cookies,
    ):
        project, floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        client.cookies.update(auth_cookies)
        resp = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai?page=99",
            files={"file": ("drawing.pdf", make_pdf(3), "application/pdf")},
        )
        assert resp.status_code == 400
        body = resp.json()
        message = body.get("detail") or body.get("error", {}).get("message", "")
        assert "範囲外" in message

    async def test_import_ai_tiff_page_out_of_range_400(
        self, client, async_db_session, test_user: User,
        test_organization: Organization, auth_cookies,
    ):
        project, floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        client.cookies.update(auth_cookies)
        resp = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai?page=3",
            files={"file": ("drawing.tif", make_multipage_tiff(), "image/tiff")},
        )
        assert resp.status_code == 400
        body = resp.json()
        message = body.get("detail") or body.get("error", {}).get("message", "")
        assert "範囲外" in message

    async def test_import_ai_fake_extension_400(
        self, client, async_db_session, test_user: User, test_organization: Organization, auth_cookies,
    ):
        """拡張子 .pdf でも実体が PDF でなければ入口で遮断"""
        project, floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        client.cookies.update(auth_cookies)
        resp = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai",
            files={"file": ("fake.pdf", b"MZ\x90\x00 not a pdf", "application/pdf")},
        )
        assert resp.status_code == 400

    @pytest.mark.usefixtures("allow_mock_ai_import")
    async def test_dispatch_failure_ends_task_and_removes_temporary_input(
        self, client, async_db_session, test_user: User, test_organization: Organization, auth_cookies,
    ):
        """broker publish失敗で同期二重実行せず、PENDING/tmpを残さない。"""
        from unittest.mock import patch

        project, floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        client.cookies.update(auth_cookies)
        # モックは画像検証を使わないが、実行自体は本番同様に非同期キューへ送る。
        with patch("src.tasks.calculation_tasks.import_ai_layout_task") as task:
            task.apply_async.side_effect = RuntimeError("celery unavailable (test)")
            resp = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai?use_mock=true",
                files={"file": ("mock_drawing.pdf", b"dummy", "application/pdf")},
            )
        assert resp.status_code == 503, resp.text

        row = (await async_db_session.execute(
            select(BackgroundTask).where(
                BackgroundTask.name == f"ai-import-{project.id}",
            )
        )).scalar_one()
        assert row.status == TaskStatus.FAILED
        assert row.result["error_code"] == "E_TASK_DISPATCH"
        upload_dir = "/app/uploads" if os.path.exists("/app/uploads") else tempfile.gettempdir()
        assert not os.path.exists(os.path.join(upload_dir, f"import_{row.id}.tmp"))

    @pytest.mark.usefixtures("allow_mock_ai_import")
    async def test_dispatch_cleanup_error_does_not_replace_503(
        self, client, async_db_session, test_user: User,
        test_organization: Organization, auth_cookies,
    ):
        project, floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        client.cookies.update(auth_cookies)

        with (
            patch("src.tasks.calculation_tasks.import_ai_layout_task") as task,
            patch("src.api.import_routes.os.unlink", side_effect=PermissionError("denied")),
        ):
            task.apply_async.side_effect = RuntimeError("celery unavailable (test)")
            resp = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai?use_mock=true",
                files={"file": ("mock_drawing.pdf", b"dummy", "application/pdf")},
            )

        assert resp.status_code == 503, resp.text
        row = (await async_db_session.execute(
            select(BackgroundTask).where(
                BackgroundTask.name == f"ai-import-{project.id}",
            )
        )).scalar_one()
        task_path = os.path.join(
            "/app/uploads" if os.path.exists("/app/uploads") else tempfile.gettempdir(),
            f"import_{row.id}.tmp",
        )
        assert os.path.exists(task_path)
        os.unlink(task_path)

    async def test_classify_dispatch_failure_ends_pending_task(
        self, client, async_db_session, test_user: User,
        test_organization: Organization, auth_cookies,
    ):
        project, _floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        drawing = Drawing(
            id=uuid4(), project_id=project.id, filename="classify.pdf",
            mime="application/pdf", size_bytes=1, page_count=1,
            path="/tmp/classify-dispatch-test.pdf",
        )
        async_db_session.add(drawing)
        await async_db_session.commit()
        client.cookies.update(auth_cookies)

        with patch("src.tasks.calculation_tasks.classify_drawing_pages_task") as task:
            task.apply_async.side_effect = RuntimeError("celery unavailable (test)")
            resp = await client.post(
                f"/api/projects/{project.id}/drawings/{drawing.id}/classify-pages",
            )

        assert resp.status_code == 503, resp.text
        row = (await async_db_session.execute(
            select(BackgroundTask).where(
                BackgroundTask.name == f"ai-classify-{project.id}",
            )
        )).scalar_one()
        assert row.status == TaskStatus.FAILED
        assert row.result["error_code"] == "E_TASK_DISPATCH"

    async def test_inspect_cross_org_404(
        self, client, async_db_session, other_user: User, other_organization: Organization, auth_cookies,
    ):
        project, floor = await _make_project_floor(
            async_db_session, other_organization.id, other_user.id)
        client.cookies.update(auth_cookies)  # org A のユーザー
        resp = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/inspect",
            files={"file": ("drawing.pdf", make_pdf(1), "application/pdf")},
        )
        assert resp.status_code == 404


class TestCeleryImportClaims:
    def test_duplicate_single_import_cannot_delete_claimants_temporary_input(self, tmp_path):
        from src.tasks.calculation_tasks import import_ai_layout_task

        task_input = tmp_path / "duplicate-delivery.tmp"
        task_input.write_bytes(b"claimed-by-first-worker")
        with (
            patch(
                "src.tasks.calculation_tasks._claim_pending_background_task_once",
                return_value=False,
            ),
            patch.object(import_ai_layout_task, "update_state"),
        ):
            result = import_ai_layout_task.run(
                str(uuid4()), str(uuid4()), str(task_input), False, 1,
                str(uuid4()), "replace", False, None,
            )

        assert result["status"] == "ignored"
        assert task_input.read_bytes() == b"claimed-by-first-worker"

    def test_duplicate_classify_and_batch_deliveries_stop_before_business_work(self):
        from src.tasks.calculation_tasks import (
            classify_drawing_pages_task,
            import_ai_batch_task,
        )

        with (
            patch(
                "src.tasks.calculation_tasks.claim_pending_background_task",
                new=AsyncMock(return_value=False),
            ),
            patch(
                "src.services.drawing_service.DrawingService.validated_content",
                new=AsyncMock(),
            ) as validated,
        ):
            classify_result = classify_drawing_pages_task.run(
                str(uuid4()), str(uuid4()), str(uuid4()),
            )
            batch_result = import_ai_batch_task.run(
                str(uuid4()), str(uuid4()), str(uuid4()), "replace", [], str(uuid4()),
            )

        assert classify_result["status"] == "ignored"
        assert batch_result["status"] == "ignored"
        validated.assert_not_awaited()
