"""図面入力前処理（PDF分割・MIME実体判定）の回帰テスト（2026-06-11 パイプライン整理）

固定する仕様:
- 正典 AI 取込経路は PDF を必ずページ画像化してから Vision へ渡す
  （旧実装は PDF 生バイトを mime_type="image/png" で送り構造的に壊れていた）
- 多ページ PDF は指定1ページだけを変換する（202頁級の全頁展開をしない）
- MIME は実体（マジックバイト）で判定し、拡張子・Content-Type を信用しない
"""
import pytest

from src.services.drawing_preprocess_service import DrawingPreprocessService

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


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

    def test_pdf_prepared_as_png_with_meta(self):
        data, mime, meta = DrawingPreprocessService.prepare_image(make_pdf(3), page=2)
        assert mime == "image/png"
        assert data[:8] == _PNG_MAGIC
        assert meta == {"source": "pdf", "page": 2, "page_count": 3}

    def test_png_passthrough_with_true_mime(self):
        raw = _PNG_MAGIC + b"fakebody"
        data, mime, meta = DrawingPreprocessService.prepare_image(raw)
        assert data == raw and mime == "image/png"
        assert meta["source"] == "image"

    def test_jpeg_passthrough_with_true_mime(self):
        """旧実装の「JPEG も image/png として送信」を是正＝実体 MIME を返す"""
        raw = b"\xff\xd8\xff\xe0fakebody"
        data, mime, _ = DrawingPreprocessService.prepare_image(raw)
        assert data == raw and mime == "image/jpeg"

    def test_unsupported_raises(self):
        with pytest.raises(ValueError, match="対応していない"):
            DrawingPreprocessService.prepare_image(b"not a drawing")


# ============================================================
# API 入口の検証（inspect とページ範囲チェック）
# ============================================================

from uuid import uuid4  # noqa: E402

from src.db.models import Floor, Organization, Project, User  # noqa: E402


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

    async def test_mock_mode_skips_content_validation(
        self, client, async_db_session, test_user: User, test_organization: Organization, auth_cookies,
    ):
        """敵対レビュー指摘の固定: モックモード（UIはファイル未選択時に "dummy" を送る）が
        実体MIME検証で 400 にならない。mock は画像データを使わないため検証をスキップする"""
        from unittest.mock import patch

        project, floor = await _make_project_floor(
            async_db_session, test_organization.id, test_user.id)
        client.cookies.update(auth_cookies)
        # Celery 経路を遮断して同期フォールバック（モックパイプライン）を通す
        with patch("src.tasks.calculation_tasks.import_ai_layout_task") as task:
            # WS-C（2026-07-31）で発行が delay → apply_async に変わった（celery task_id を
            # 事前採番してキャンセルAPIが revoke に使うため）。遮断対象も追従する
            task.apply_async.side_effect = RuntimeError("celery unavailable (test)")
            resp = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai?use_mock=true",
                files={"file": ("mock_drawing.pdf", b"dummy", "application/pdf")},
            )
        assert resp.status_code == 200, f"モック取込が 400 にならない: {resp.text[:300]}"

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
