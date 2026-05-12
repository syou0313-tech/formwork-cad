"""
テナント別クォータ管理サービス

プランごとの制限値チェックと月次利用量記録を担う。
QuotaExceededError (429) を raise することで、呼び出し元 API が
自動的に適切なエラーレスポンスを返す。

デフォルト制限値 (プラン別):
  free       : プロジェクト 3、月次API呼び出し 100、ストレージ 500MB
  starter    : プロジェクト 20、月次API呼び出し 1000、ストレージ 5000MB
  standard   : プロジェクト 100、月次API呼び出し 10000、ストレージ 50000MB
  enterprise : 無制限 (-1 で表現)
"""
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.exceptions import QuotaExceededError
from src.core.logger import get_logger

logger = get_logger(__name__)

# プラン別デフォルト制限値
PLAN_DEFAULTS: dict[str, dict] = {
    "free": {
        "projects": 3,
        "api_calls_per_month": 100,
        "storage_mb": 500,
        "calculation_runs_per_month": 20,
    },
    "starter": {
        "projects": 20,
        "api_calls_per_month": 1_000,
        "storage_mb": 5_000,
        "calculation_runs_per_month": 200,
    },
    "standard": {
        "projects": 100,
        "api_calls_per_month": 10_000,
        "storage_mb": 50_000,
        "calculation_runs_per_month": 2_000,
    },
    "enterprise": {
        "projects": -1,
        "api_calls_per_month": -1,
        "storage_mb": -1,
        "calculation_runs_per_month": -1,
    },
}


class QuotaService:
    """テナント別クォータチェック・利用量記録"""

    @staticmethod
    async def get_plan(db: AsyncSession, org_id: UUID) -> dict:
        """組織のプラン情報を取得。subscriptions レコードがなければ free プランとして扱う"""
        result = await db.execute(
            text("SELECT plan_type, limits_json FROM subscriptions WHERE organization_id = :org_id"),
            {"org_id": org_id},
        )
        row = result.fetchone()
        if not row:
            return {"plan_type": "free", "limits": PLAN_DEFAULTS["free"]}

        base = PLAN_DEFAULTS.get(row.plan_type, PLAN_DEFAULTS["free"]).copy()
        if row.limits_json:
            base.update(row.limits_json)
        return {"plan_type": row.plan_type, "limits": base}

    @staticmethod
    async def check_quota(
        db: AsyncSession,
        org_id: UUID,
        resource: str,
    ) -> None:
        """クォータを超過していれば QuotaExceededError を raise する。

        Args:
            resource: チェック対象リソース名
                      "api_calls_per_month" | "calculation_runs_per_month" | "projects"
        """
        plan = await QuotaService.get_plan(db, org_id)
        limit = plan["limits"].get(resource, -1)
        if limit == -1:
            return  # 無制限

        year_month = datetime.now(timezone.utc).strftime("%Y-%m")

        if resource == "projects":
            result = await db.execute(
                text("SELECT COUNT(*) FROM projects WHERE organization_id = :org_id"),
                {"org_id": org_id},
            )
            used = result.scalar() or 0
        else:
            result = await db.execute(
                text("""
                    SELECT COALESCE(api_calls, 0), COALESCE(calculation_runs, 0)
                    FROM usage_logs
                    WHERE organization_id = :org_id AND year_month = :ym
                """),
                {"org_id": org_id, "ym": year_month},
            )
            row = result.fetchone()
            if resource == "api_calls_per_month":
                used = row[0] if row else 0
            else:
                used = row[1] if row else 0

        if used >= limit:
            logger.warning(
                "quota exceeded",
                extra={
                    "org_id": str(org_id),
                    "resource": resource,
                    "used": used,
                    "limit": limit,
                    "plan": plan["plan_type"],
                },
            )
            raise QuotaExceededError(
                message=f"利用上限に達しました（{resource}: {used}/{limit}）。プランのアップグレードをご検討ください。",
                details={"resource": resource, "used": used, "limit": limit, "plan": plan["plan_type"]},
            )

    @staticmethod
    async def log_usage(
        db: AsyncSession,
        org_id: UUID,
        resource: str,
        amount: int = 1,
    ) -> None:
        """月次利用量を記録（UPSERT）。

        Args:
            resource: "api_calls" | "calculation_runs" | "storage_mb"
            amount:   加算量（デフォルト 1）
        """
        year_month = datetime.now(timezone.utc).strftime("%Y-%m")
        allowed = {"api_calls", "calculation_runs", "storage_mb"}
        if resource not in allowed:
            logger.warning("unknown quota resource: %s", resource)
            return

        await db.execute(
            text(f"""
                INSERT INTO usage_logs (organization_id, year_month, {resource}, updated_at)
                VALUES (:org_id, :ym, :amount, NOW())
                ON CONFLICT (organization_id, year_month)
                DO UPDATE SET
                    {resource} = usage_logs.{resource} + :amount,
                    updated_at = NOW()
            """),
            {"org_id": org_id, "ym": year_month, "amount": amount},
        )
        await db.commit()

    @staticmethod
    async def get_usage(db: AsyncSession, org_id: UUID, year_month: str | None = None) -> dict:
        """月次利用量を取得。year_month 省略時は当月"""
        ym = year_month or datetime.now(timezone.utc).strftime("%Y-%m")
        result = await db.execute(
            text("""
                SELECT api_calls, calculation_runs, storage_mb
                FROM usage_logs
                WHERE organization_id = :org_id AND year_month = :ym
            """),
            {"org_id": org_id, "ym": ym},
        )
        row = result.fetchone()
        plan = await QuotaService.get_plan(db, org_id)
        return {
            "year_month": ym,
            "plan": plan["plan_type"],
            "limits": plan["limits"],
            "usage": {
                "api_calls": row[0] if row else 0,
                "calculation_runs": row[1] if row else 0,
                "storage_mb": float(row[2]) if row else 0.0,
            },
        }
