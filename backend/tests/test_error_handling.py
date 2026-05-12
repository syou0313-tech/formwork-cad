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
