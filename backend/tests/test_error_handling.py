"""
エラーハンドリング テスト

AppError 階層の動作、CalculationError の HTTP 変換、
Exception 細分化が正しく機能することを検証する。
DB 不要テスト（AppError 基底）+ DB 必要テスト（APIレベル）を含む。
"""
import pytest
from src.core.exceptions import (
    AppError,
    CalculationError,
    ConflictError,
    ForbiddenError,
    InternalError,
    NotFoundError,
    QuotaExceededError,
    ValidationError,
)


# ============================================================
# AppError 階層の単体テスト（DB 不要）
# ============================================================

class TestAppErrorHierarchy:
    """AppError 基底クラスおよびサブクラスの構造検証"""

    def test_app_error_defaults(self):
        err = AppError("テストエラー")
        assert err.message == "テストエラー"
        assert err.code == "INTERNAL_ERROR"
        assert err.status_code == 500
        assert err.details == {}

    def test_app_error_is_exception(self):
        err = AppError("テスト")
        assert isinstance(err, Exception)
        assert str(err) == "テスト"

    def test_app_error_custom_fields(self):
        err = AppError("msg", code="MY_CODE", status_code=418, details={"key": "val"})
        assert err.code == "MY_CODE"
        assert err.status_code == 418
        assert err.details == {"key": "val"}

    def test_not_found_error(self):
        err = NotFoundError()
        assert err.status_code == 404
        assert err.code == "NOT_FOUND"
        assert isinstance(err, AppError)

    def test_not_found_error_custom_message(self):
        err = NotFoundError(message="プロジェクトが見つかりません", details={"id": "abc"})
        assert err.message == "プロジェクトが見つかりません"
        assert err.details == {"id": "abc"}

    def test_forbidden_error(self):
        err = ForbiddenError()
        assert err.status_code == 403
        assert err.code == "FORBIDDEN"
        assert isinstance(err, AppError)

    def test_validation_error(self):
        err = ValidationError()
        assert err.status_code == 422
        assert err.code == "VALIDATION_ERROR"

    def test_validation_error_with_details(self):
        err = ValidationError(message="幅が不正です", details={"field": "width", "value": -1})
        assert err.message == "幅が不正です"
        assert err.details["field"] == "width"

    def test_conflict_error(self):
        err = ConflictError()
        assert err.status_code == 409
        assert err.code == "CONFLICT"

    def test_internal_error(self):
        err = InternalError()
        assert err.status_code == 500
        assert err.code == "INTERNAL_ERROR"

    def test_calculation_error_defaults(self):
        err = CalculationError()
        assert err.status_code == 500
        assert err.code == "CALCULATION_ERROR"
        assert "積算計算" in err.message

    def test_calculation_error_custom_message(self):
        err = CalculationError(message="柱C1の計算に失敗しました", details={"member_id": "c1"})
        assert err.message == "柱C1の計算に失敗しました"
        assert err.details["member_id"] == "c1"

    def test_quota_exceeded_error(self):
        err = QuotaExceededError()
        assert err.status_code == 429
        assert err.code == "QUOTA_EXCEEDED"
        assert "プラン" in err.message

    def test_quota_exceeded_error_custom(self):
        err = QuotaExceededError(message="月次API上限に達しました", details={"limit": 1000, "used": 1000})
        assert err.message == "月次API上限に達しました"
        assert err.details["limit"] == 1000

    def test_all_errors_inherit_app_error(self):
        errors = [
            NotFoundError(),
            ForbiddenError(),
            ValidationError(),
            ConflictError(),
            InternalError(),
            CalculationError(),
            QuotaExceededError(),
        ]
        for err in errors:
            assert isinstance(err, AppError)
            assert isinstance(err, Exception)

    def test_calculation_error_catchable_as_app_error(self):
        """CalculationError を AppError としてキャッチできること"""
        raised = CalculationError("テスト計算エラー")
        caught = None
        try:
            raise raised
        except AppError as e:
            caught = e
        assert caught is raised
        assert caught.code == "CALCULATION_ERROR"

    def test_quota_exceeded_not_calculation_error(self):
        """QuotaExceededError は CalculationError ではない（独立した系統）"""
        err = QuotaExceededError()
        assert not isinstance(err, CalculationError)
        assert not isinstance(err, ValidationError)


# ============================================================
# API レベルのエラー変換テスト（DB 必要）
# ============================================================

class TestCalculationErrorAPIResponse:
    """CalculationError が 500 JSON レスポンスに変換されることを検証"""

    @pytest.mark.asyncio
    async def test_estimation_calculate_404_on_no_project(self, client, auth_cookies):
        """存在しないプロジェクトへの積算計算リクエストは 404"""
        import uuid
        fake_id = str(uuid.uuid4())
        res = await client.post(
            f"/api/projects/{fake_id}/estimation/calculate",
            cookies=auth_cookies,
        )
        assert res.status_code == 404

    @pytest.mark.asyncio
    async def test_estimation_calculate_requires_auth(self, client):
        """未認証リクエストは 401/403"""
        import uuid
        fake_id = str(uuid.uuid4())
        res = await client.post(f"/api/projects/{fake_id}/estimation/calculate")
        assert res.status_code in (401, 403)

    @pytest.mark.asyncio
    async def test_idor_blocked_on_estimation(self, client, other_auth_cookies, test_organization, async_db_session):
        """他組織のプロジェクトへのアクセスは 404（IDOR 防止）"""
        import uuid
        from src.core.security import create_access_token
        from src.db.models import Project, Floor
        # 自組織のプロジェクトを作成
        proj = Project(
            id=uuid.uuid4(),
            organization_id=test_organization.id,
            name="IDORテスト用",
        )
        async_db_session.add(proj)
        await async_db_session.commit()

        # 他組織のトークンでアクセス
        res = await client.post(
            f"/api/projects/{proj.id}/estimation/calculate",
            cookies=other_auth_cookies,
        )
        assert res.status_code == 404


class TestErrorModalIntegration:
    """エラーコードが正しい形式で返ることを確認（フロントの ErrorModal 用）"""

    def test_calculation_error_has_code_field(self):
        """CalculationError の code フィールドがフロントエンドの判定に使えること"""
        err = CalculationError("計算失敗", details={"project_id": "p1"})
        assert hasattr(err, "code")
        assert err.code == "CALCULATION_ERROR"
        assert hasattr(err, "status_code")
        assert err.status_code == 500

    def test_not_found_error_has_code_field(self):
        err = NotFoundError("プロジェクト未存在")
        assert err.code == "NOT_FOUND"
        assert err.status_code == 404


class TestUnifiedErrorResponses:
    """画面が読む {error: {code, message, details}} の形を、実 API で確かめる"""

    @staticmethod
    def _assert_no_pydantic_english(message: str):
        for english in ("Field required", "Input should", "value is not", "String should", "body"):
            assert english not in message

    async def test_validation_error_is_japanese_and_has_no_input(self, client):
        secret = "my-secret-password-do-not-echo"
        res = await client.post("/api/auth/login", json={"email": 123, "password": secret, "extra": secret})
        assert res.status_code == 422
        assert secret not in res.text
        body = res.json()
        assert "detail" not in body
        assert body["error"]["code"] == "VALIDATION_ERROR"
        assert body["error"]["message"].startswith("入力内容を確認してください: メールアドレス: ")
        self._assert_no_pydantic_english(body["error"]["message"])

    async def test_validation_error_lists_labels_and_count(self, client):
        res = await client.post("/api/auth/login", json={})
        assert res.status_code == 422
        body = res.json()
        assert body["error"]["message"] == "入力内容を確認してください: メールアドレス: 入力してください（ほか 1 件）"
        assert body["error"]["details"]["errors"] == [
            {"field": "email", "label": "メールアドレス", "reason": "入力してください"},
            {"field": "password", "label": "パスワード", "reason": "入力してください"},
        ]

    async def test_broken_json_is_validation_error(self, client):
        res = await client.post(
            "/api/auth/login", content=b"{not json", headers={"Content-Type": "application/json"},
        )
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "VALIDATION_ERROR"
        assert res.json()["error"]["details"]["errors"][0]["label"] == "入力項目"

    async def test_validation_reason_table(self):
        from src.core.error_handlers import _validation_reason as reason
        assert reason({"type": "missing"}) == "入力してください"
        assert reason({"type": "int_parsing"}) == "形式が正しくありません"
        assert reason({"type": "float_type"}) == "形式が正しくありません"
        assert reason({"type": "greater_than_equal"}) == "範囲外です"
        assert reason({"type": "string_too_short"}) == "文字数を確認してください"
        assert reason({"type": "literal_error"}) == "選択肢または形式を確認してください"
        assert reason({"type": "value_error", "msg": "Value error, 幅は正の数です"}) == "幅は正の数です"
        assert reason({"type": "value_error", "msg": "Value error, bad width"}) == "形式が正しくありません"
        assert reason({"type": "unknown_type", "msg": "english"}) == "形式が正しくありません"

    async def test_routing_404_and_405_use_error_format(self, client):
        missing = await client.get("/api/no-such-route")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "NOT_FOUND"
        wrong_method = await client.delete("/api/health")
        assert wrong_method.status_code == 405
        assert wrong_method.json()["error"]["code"] == "METHOD_NOT_ALLOWED"
        # Starlette 既定の処理が付ける Allow を落とさない
        assert "allow" in {key.lower() for key in wrong_method.headers}

    async def test_http_exception_headers_are_kept(self):
        import json
        from starlette.exceptions import HTTPException
        from src.core.error_handlers import http_exception_handler

        res = await http_exception_handler(
            None, HTTPException(status_code=403, detail="拒否", headers={"X-Probe": "1"}),
        )
        assert res.headers["x-probe"] == "1"
        assert json.loads(res.body)["error"]["message"] == "拒否"

    async def test_db_conflict_and_pool_timeout_handlers_still_apply(self):
        """B-1 の 409・503 の登録を、ここでの追加が上書きしていない"""
        from sqlalchemy.exc import DBAPIError
        from sqlalchemy.exc import TimeoutError as PoolTimeoutError
        from src.core.error_handlers import db_api_error_handler, pool_timeout_handler
        from src.main import app

        assert app.exception_handlers[DBAPIError] is db_api_error_handler
        assert app.exception_handlers[PoolTimeoutError] is pool_timeout_handler

    async def test_restore_failure_does_not_leak_exception_text(
        self, client, auth_cookies, async_db_session, test_organization, test_user,
    ):
        from unittest.mock import AsyncMock, patch
        import uuid
        from src.db.models import Project, Snapshot

        project = Project(id=uuid.uuid4(), organization_id=test_organization.id, name="復元試験",
                          created_by=test_user.id)
        async_db_session.add(project)
        await async_db_session.commit()
        snapshot = Snapshot(id=uuid.uuid4(), project_id=project.id, name="世代1", data={})
        async_db_session.add(snapshot)
        await async_db_session.commit()

        secret = "psycopg secret host=10.0.0.1"
        with patch(
            "src.services.snapshot_service.SnapshotService.restore_project_data",
            new=AsyncMock(side_effect=RuntimeError(secret)),
        ):
            res = await client.post(f"/api/snapshots/{snapshot.id}/restore", cookies=auth_cookies)
        assert res.status_code == 500
        assert secret not in res.text
        assert res.json()["error"]["message"] == "復元できませんでした。データは変更していません。"

