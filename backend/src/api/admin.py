"""
管理者ダッシュボード API
ユーザー管理・統計・システム設定
"""
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select, func, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_db
from src.db.models import User, Project, Organization, Member, CalculationHistory, Floor
from src.config import settings
from src.services import ai_spend
from src.services.ai_status import evaluate_ai_status
from src.services.settings_service import (
    SettingsService, GEMINI_API_KEY, GEMINI_MODEL_FLASH, GEMINI_MODEL_PRO,
)

import json
import logging
import re

logger = logging.getLogger(__name__)

router = APIRouter()


# ============================================================
# Pydantic Schemas
# ============================================================

class SystemSettings(BaseModel):
    """システム設定"""
    access_token_expire_minutes: int
    refresh_token_expire_days: int
    ai_prompt_template: str = ""
    calculation_formula_notes: str = ""


class UserListItem(BaseModel):
    """ユーザー一覧アイテム"""
    id: str
    email: str
    full_name: str | None
    role: str
    is_active: bool
    last_login_at: datetime | None
    organization_name: str


class UsageStats(BaseModel):
    """利用統計"""
    total_users: int
    active_users_30d: int
    total_projects: int
    total_members: int
    total_calculations: int
    calculations_today: int


class AiCostLimitsUpdate(BaseModel):
    """AI の費用の上限（米ドル）。空・None は会社の値を外して既定へ戻す"""
    request: Any = None
    page: Any = None
    import_: Any = Field(default=None, alias="import")
    org_day: Any = None


class MasterDataItem(BaseModel):
    """マスターデータアイテム"""
    key: str
    value: str
    category: str


# ============================================================
# Admin Check Dependency
# ============================================================

async def require_admin(current_user: User = Depends(get_current_user)):
    """管理者権限チェック（admin 以上＝owner も含む・2026-06-12 階層判定へ是正）

    旧実装は role == "admin" の厳密一致で、組織の最上位ロールである owner を
    管理画面から締め出していた（owner ≥ admin の階層と矛盾）。
    檀社長のような owner アカウントが AI設定（APIキー登録）に到達できるよう、
    ロール階層で admin 以上を許可する。
    """
    from src.core.permissions import Role, has_permission
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(status_code=403, detail="管理者権限が必要です")
    return current_user


# ============================================================
# Endpoints
# ============================================================

@router.get("/users", response_model=list[UserListItem])
async def list_users(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """ユーザー一覧を取得（自組織のみ）

    旧実装は全組織のユーザーを返しており、任意組織の admin が
    他社のメールアドレス・氏名を閲覧できた（2026-06-11 セキュリティ第2弾で是正）
    """
    result = await db.execute(
        select(User, Organization.name.label("org_name"))
        .join(Organization, User.organization_id == Organization.id)
        .where(User.organization_id == admin.organization_id)
        .order_by(User.email)
    )
    rows = result.all()
    
    return [
        UserListItem(
            id=str(user.id),
            email=user.email,
            full_name=user.full_name,
            role=user.role,
            is_active=bool(user.is_active),  # NULL は無効扱い（DB 側 server_default と二重防御）
            last_login_at=user.last_login_at,
            organization_name=org_name,
        )
        for user, org_name in rows
    ]


@router.get("/stats", response_model=UsageStats)
async def get_usage_stats(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """利用統計を取得（自組織のみ・2026-06-11 セキュリティ第2弾で組織スコープ化）"""
    org_id = admin.organization_id

    # 組織内ユーザー数
    total_users = await db.scalar(
        select(func.count()).select_from(User)
        .where(User.organization_id == org_id)
    )

    # 30日以内にログインした組織内アクティブユーザー
    thirty_days_ago = datetime.utcnow() - timedelta(days=30)
    active_users = await db.scalar(
        select(func.count()).select_from(User)
        .where(User.organization_id == org_id)
        .where(User.last_login_at >= thirty_days_ago)
    )

    # 組織内プロジェクト数
    total_projects = await db.scalar(
        select(func.count()).select_from(Project)
        .where(Project.organization_id == org_id)
    )

    # 組織内部材数（members → floors → projects 経由で組織に帰属）
    total_members = await db.scalar(
        select(func.count()).select_from(Member)
        .join(Floor, Member.floor_id == Floor.id)
        .join(Project, Floor.project_id == Project.id)
        .where(Project.organization_id == org_id)
    )

    # 組織内積算回数
    total_calculations = await db.scalar(
        select(func.count()).select_from(CalculationHistory)
        .join(Project, CalculationHistory.project_id == Project.id)
        .where(Project.organization_id == org_id)
    )

    # 今日の積算回数（組織内）
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    calculations_today = await db.scalar(
        select(func.count()).select_from(CalculationHistory)
        .join(Project, CalculationHistory.project_id == Project.id)
        .where(Project.organization_id == org_id)
        .where(CalculationHistory.created_at >= today_start)
    )
    
    return UsageStats(
        total_users=total_users or 0,
        active_users_30d=active_users or 0,
        total_projects=total_projects or 0,
        total_members=total_members or 0,
        total_calculations=total_calculations or 0,
        calculations_today=calculations_today or 0,
    )


@router.get("/settings", response_model=SystemSettings)
async def get_system_settings(
    admin: User = Depends(require_admin),
):
    """システム設定を取得"""
    return SystemSettings(
        access_token_expire_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        refresh_token_expire_days=settings.REFRESH_TOKEN_EXPIRE_DAYS,
        # この2つは保存先も参照元も無い（2026-08-11 調査）。空で返し、更新は 501 で断る
        ai_prompt_template="",
        calculation_formula_notes="",
    )


@router.put("/settings")
async def update_system_settings(
    new_settings: SystemSettings,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """システム設定を更新 — **現在は保存先が無い**（2026-08-11 是正）

    旧実装は何も保存せずに 200 と「設定を更新しました」を返していた。
    利用者は保存できたと信じ、再読込で元に戻って初めて気づく（＝黙って嘘をつく口）。
    この画面の項目の実体:
      access_token_expire_minutes / refresh_token_expire_days … .env（src/config.py）が正典。
        DB に二重化すると「どちらが効くのか」が分からなくなるため保存先を作らない
      ai_prompt_template … 取込の実プロンプトは ai_vision_service が持っており、
        この値を読む箇所は存在しない（grep 0件）
      calculation_formula_notes … 参照箇所なし
    保存を実装するのは「その値が実際に効く経路」を作る時。それまでは 501 で正直に断る。
    """
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="この画面ではシステム設定を保存できません（トークン有効期限はサーバ設定 .env が正典です）",
    )


@router.get("/master-data")
async def get_master_data(
    category: str = "all",
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """マスターデータを取得
    
    Categories: member_types, calculation_formulas, priority_map
    """
    # 組み込みのマスターデータを返す
    master_data = {
        "member_types": [
            {"key": "COL", "value": "柱", "priority": 1},
            {"key": "GIR", "value": "大梁", "priority": 2},
            {"key": "BEM", "value": "小梁", "priority": 3},
            {"key": "WAL", "value": "壁", "priority": 4},
            {"key": "SLB", "value": "スラブ", "priority": 7},
            {"key": "STR", "value": "階段", "priority": 5},
            {"key": "PIT", "value": "ピット", "priority": 6},
        ],
        "calculation_formulas": [
            {"key": "formwork_area", "value": "周長 × 高さ", "note": "型枠面積"},
            {"key": "concrete_volume", "value": "幅 × 奥行 × 高さ", "note": "コンクリート体積"},
            {"key": "opening_deduction", "value": "0.5㎡超のみ控除", "note": "公共建築基準"},
        ],
        "priority_map": [
            {"key": "説明", "value": "優先度が高い部材（柱）は低い部材（壁）から型枠面積を削除する"},
        ],
    }
    
    if category == "all":
        return master_data
    elif category in master_data:
        return {category: master_data[category]}
    else:
        raise HTTPException(status_code=400, detail=f"不明なカテゴリ: {category}")


@router.post("/master-data")
async def add_master_data(
    item: MasterDataItem,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """マスターデータを追加 — **現在は保存先が無い**（2026-08-11 是正）

    get_master_data が返すのはこのモジュール内のハードコード辞書で、追加を受ける器が無い。
    旧実装は保存せずに「マスターデータを追加しました」と返していた。
    """
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="マスターデータの追加は未対応です（現在の一覧は固定値です）",
    )


@router.get("/ai-prompt")
async def get_ai_prompt(
    admin: User = Depends(require_admin),
):
    """AIプロンプトテンプレートを取得"""
    # TODO: DBから取得
    default_prompt = """あなたは建築積算の専門家AIです。
以下のルールに従って回答してください：
1. 公共建築数量積算基準に準拠すること
2. 開口は0.5㎡超のもののみ控除すること
3. JIS Z 8401の丸め処理を適用すること
"""
    return {"prompt": default_prompt}


@router.put("/ai-prompt")
async def update_ai_prompt(
    prompt: str,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """AIプロンプトテンプレートを更新 — **保存先も参照元も無い**（2026-08-11 是正）

    取込で実際に使われるプロンプトは ai_vision_service が持っており、
    ここで受け取った文字列を読む箇所は存在しない（grep 0件）。
    保存しないまま「更新しました」と返すと、利用者は AI の挙動を変えられたと誤認する。
    """
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="AIプロンプトはこの画面から変更できません（取込時のプロンプトはシステム側で固定です）",
    )


# ============================================================
# AI設定（Gemini APIキー）— 組織別・DB暗号化保存
# 2026-06-12: 図面AI読み取り機能の鍵を管理画面から登録できるようにする。
# 平文は保存せず、取得時はマスク表示のみ（鍵そのものはAPIで返さない）。
# ============================================================

class GeminiKeyUpdate(BaseModel):
    """Gemini APIキー登録リクエスト"""
    api_key: str


class GeminiKeyStatus(BaseModel):
    """Gemini APIキーの設定状態（鍵そのものは含めない）"""
    configured: bool
    provider: str = "gemini"
    expires_at: str | None = None
    source: str            # "organization" | "environment" | "none"
    masked: str | None     # 例: "AIza••••••••1a2b"（末尾のみ）
    # 画面が「設定済み」と出してよいかの判定。valid | not_configured | expired | invalid_expiry
    status: str = "not_configured"
    expires_soon: bool = False
    # S11（2026-08-07）: 組織別モデル名上書き。None=未設定＝既定へフォールバック。
    # 読み経路（取込・頁分類）は実装済みで、書込API/UIが無く死んでいたキーの蘇生
    model_pro: str | None = None
    model_flash: str | None = None
    default_model_pro: str = ""
    default_model_flash: str = ""


class GeminiModelsUpdate(BaseModel):
    """モデル名上書きの更新（S11）。空文字/None は「上書きを解除して既定へ戻す」"""
    model_pro: str | None = None
    model_flash: str | None = None


def _mask_key(key: str) -> str:
    """鍵を末尾4文字だけ残してマスクする（漏洩面を最小化）"""
    if len(key) <= 8:
        return "••••"
    return f"{key[:4]}••••••••{key[-4:]}"


def _ai_environment() -> tuple[str, str, str]:
    if settings.AI_PROVIDER == "anthropic":
        return settings.ANTHROPIC_API_KEY, settings.ANTHROPIC_MODEL_PRO, settings.ANTHROPIC_MODEL_FLASH
    return settings.GEMINI_API_KEY, settings.GEMINI_MODEL_PRO, settings.GEMINI_MODEL_FLASH


@router.get("/ai-config", response_model=GeminiKeyStatus)
async def get_ai_config(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """自組織の Gemini APIキー設定状態を取得（鍵本体は返さない）"""
    org_key = await SettingsService.get_ai_api_key(db, admin.organization_id)
    env_key, default_pro, default_flash = _ai_environment()
    if settings.AI_PROVIDER == "anthropic":
        env_key = ""  # Drawing operations do not use the shared key.
    org_key = (org_key or "").strip()
    state = evaluate_ai_status(
        provider=settings.AI_PROVIDER, org_key_set=bool(org_key), env_key_set=bool(env_key),
        expires_at_raw=settings.ANTHROPIC_API_KEY_EXPIRES_AT,
    )
    # S11: モデル名上書きの現在値（未設定は None＝既定へフォールバック）
    model_pro, model_flash = await SettingsService.get_ai_models(
        db, admin.organization_id)
    model_fields = dict(
        model_pro=model_pro, model_flash=model_flash,
        default_model_pro=default_pro,
        default_model_flash=default_flash,
        provider=settings.AI_PROVIDER,
        expires_at=None,
        status=state["reason"],
        expires_soon=state["expires_soon"],
    )
    if org_key:
        return GeminiKeyStatus(configured=True, source="organization",
                               masked=_mask_key(org_key), **model_fields)
    if env_key:
        return GeminiKeyStatus(
            configured=True, source="environment",
            masked=_mask_key(env_key), **model_fields
        )
    return GeminiKeyStatus(configured=False, source="none", masked=None,
                           **model_fields)


@router.put("/ai-config")
async def update_ai_config(
    body: GeminiKeyUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """自組織の Gemini APIキーを登録/更新（Fernet 暗号化して保存）"""
    key = body.api_key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="APIキーを入力してください")
    # 形式の軽い検証（Google のキーは旧形式 "AIza"（39文字程度）と新形式 "AQ."（可変長）の2系統）
    valid_prefix = key.startswith("sk-ant-") if settings.AI_PROVIDER == "anthropic" else (key.startswith("AIza") or key.startswith("AQ."))
    if not valid_prefix or len(key) < 30:
        raise HTTPException(
            status_code=400,
            detail="選択中のAI提供元のAPIキー形式をご確認ください",
        )
    await SettingsService.set_secret(db, admin.organization_id, SettingsService.ai_setting_keys()[0], key, admin.id)
    await db.commit()
    return {"message": "APIキーを保存しました", "masked": _mask_key(key)}


@router.delete("/ai-config")
async def delete_ai_config(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """自組織の Gemini APIキーを削除（環境変数フォールバックへ戻る）"""
    await SettingsService.delete_secret(db, admin.organization_id, SettingsService.ai_setting_keys()[0])
    await db.commit()
    return {"message": "APIキーを削除しました"}


_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,64}$")


@router.get("/ai-cost")
async def get_ai_cost(db: AsyncSession = Depends(get_db), admin: User = Depends(require_admin)):
    """自組織の AI の費用（今日・今月）と上限"""
    return await ai_spend.summary(db, admin.organization_id)


@router.put("/ai-cost/limits")
async def update_ai_cost_limits(
    body: AiCostLimitsUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """自組織の AI の費用の上限を保存する（空は既定へ戻す）"""
    raw = {"request": body.request, "page": body.page, "import": body.import_, "org_day": body.org_day}
    try:
        values = {key: ai_spend.parse_limit(value) for key, value in raw.items() if value not in (None, "")}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    limits = {**ai_spend.default_limits(), **values}
    ordered = [limits[key] for key in ai_spend.LIMIT_NAMES]
    if ordered != sorted(ordered):
        raise HTTPException(status_code=400, detail="上限は、1 回の要求 ≦ 1 頁 ≦ 1 回の取込 ≦ 1 日 の順になるように入力してください")
    if values:
        await SettingsService.set_secret(db, admin.organization_id, ai_spend.SETTING_KEY,
                                         json.dumps({key: str(value) for key, value in values.items()}), admin.id)
    else:
        await SettingsService.delete_secret(db, admin.organization_id, ai_spend.SETTING_KEY)
    await db.commit()
    return await ai_spend.summary(db, admin.organization_id)


@router.post("/ai-cost/extend-today")
async def extend_ai_cost_today(db: AsyncSession = Depends(get_db), admin: User = Depends(require_admin)):
    """今日の上限を、1 日の上限 1 回分増やす（誰が増やしたかを残す。明日は元に戻る）"""
    await ai_spend.extend_day(db, admin.organization_id, user_id=admin.id)
    await db.commit()
    return await ai_spend.summary(db, admin.organization_id)


@router.put("/ai-config/models")
async def update_ai_models(
    body: GeminiModelsUpdate,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """組織別のGeminiモデル名上書きを保存する（S11・2026-08-07）

    「無料枠の上限日は pro を外して flash 固定にする」等の、デプロイ無しの
    運用レバー。読み経路（取込・頁分類の GeminiService 解決）は実装済みで、
    このキーには書込API/UIが無く死んでいた（settings_service.py の定義だけ存在）。
    空文字/None は上書きを解除して既定（env/config）へ戻す。
    """
    async def _apply(key: str, raw: str | None) -> str | None:
        value = (raw or "").strip()
        if not value:
            await SettingsService.delete_secret(db, admin.organization_id, key)
            return None
        if not _MODEL_NAME_RE.match(value):
            raise HTTPException(
                status_code=400,
                detail=f"モデル名の形式が正しくありません（{value}）。"
                       f"例: gemini-flash-latest")
        await SettingsService.set_secret(
            db, admin.organization_id, key, value, admin.id)
        return value

    _, pro_key, flash_key = SettingsService.ai_setting_keys()
    pro = await _apply(pro_key, body.model_pro)
    flash = await _apply(flash_key, body.model_flash)
    await db.commit()
    return {
        "message": "モデル設定を保存しました",
        "model_pro": pro, "model_flash": flash,
        "default_model_pro": _ai_environment()[1],
        "default_model_flash": _ai_environment()[2],
    }


@router.post("/ai-config/test")
async def test_ai_config(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """登録済みキーで Gemini への接続を実テストする（疎通確認）

    管理者本人が自組織のキーで実行する想定。鍵が無効なら success=False を返す。
    """
    org_key = await SettingsService.get_ai_api_key(db, admin.organization_id)
    resolved = (org_key or "").strip()
    if settings.AI_PROVIDER != "anthropic":
        resolved = resolved or _ai_environment()[0]
    if not resolved:
        from src.core.error_codes import user_message
        return {"success": False, "message": (user_message("E_AI_ORG_KEY_MISSING")
                if settings.AI_PROVIDER == "anthropic" else "APIキーが設定されていません。先に保存してください。")}

    if settings.AI_PROVIDER == "anthropic":
        import httpx
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.get("https://api.anthropic.com/v1/models",
                    headers={"x-api-key": resolved, "anthropic-version": "2023-06-01"})
                response.raise_for_status()
            return {"success": True, "message": "保存した組織キーでAnthropicのモデル一覧を取得できました。残高・図面の読み取りは未確認です。"}
        except httpx.HTTPError:
            return {"success": False, "message": "Anthropic に接続できませんでした。キーの有効期限と利用権限をご確認ください。"}

    # 最小コストの疎通確認（モデル一覧の取得。無効キーは認証エラーで即失敗）
    import google.generativeai as genai
    try:
        genai.configure(api_key=resolved)
        # list_models は同期・軽量。1件取得できれば疎通OK
        next(iter(genai.list_models()), None)
        return {"success": True, "message": "Gemini に接続できました。図面のAI読み取りが利用可能です。"}
    except Exception as e:
        logger.warning(f"Gemini 接続テスト失敗: {e}")
        return {
            "success": False,
            "message": "接続できませんでした。APIキーが正しいか、Google AI Studio で有効かをご確認ください。",
        }


# ============================================================
# 単価マスタ（2026-07-28 フェーズ1-5）
# 内訳書の単価列を自動で埋める組織別マスタ。owner/admin が管理画面から編集する。
# ============================================================

class UnitPriceItem(BaseModel):
    item_key: str
    label: str | None = None
    unit: str | None = None
    price: float | None = None
    # 労務比率（2026-08-03 段階3-5）: 材工共単価のうち労務費が占める割合 0〜1。
    # **送られてこなかった場合は既存値を触らない**（model_dump(exclude_unset=True) で
    # キーごと落とし、upsert_bulk 側が「キーが無い＝触らない」と解釈する）。
    # None を明示的に送ると未設定へ戻る
    labor_ratio: float | None = None
    # 歩掛（2026-08-12 G-3）: この行の単位 1 あたりの人工（人日/単位）。
    # labor_ratio と同じく「送られてこなければ触らない / None なら未設定へ戻す」
    productivity: float | None = None


class UnitPriceBulk(BaseModel):
    items: list[UnitPriceItem]


@router.get("/unit-prices")
async def list_unit_prices(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """既定カタログ＋登録済み単価のマージ一覧"""
    from src.services.unit_price_service import UnitPriceService
    items = await UnitPriceService.list_with_catalog(db, admin.organization_id)
    return {"items": items}


@router.put("/unit-prices")
async def update_unit_prices(
    body: UnitPriceBulk,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """単価の一括保存（price=null は未設定へ戻す）

    労務比率（段階3-5）は 0〜1 の範囲外を **黙って丸めずに 400 で弾く**。
    「90%」のつもりで 90 と打った値を 1.0 に丸めると、入力ミスが
    「労務比率100%」という確定値になって法定福利費の金額に効いてしまう。

    歩掛（2026-08-12 G-3）も同じ理由で丸めずに 400 で弾く。上限 10 人日/単位は
    実務値ではなく「桁を1つ打ち間違えた」を止めるための打ち止め。
    """
    from src.services.unit_price_service import (
        LABOR_RATIO_MAX,
        LABOR_RATIO_MIN,
        PRODUCTIVITY_MAX,
        PRODUCTIVITY_MIN,
        UnitPriceService,
    )
    for item in body.items:
        if item.price is not None and not (0 <= item.price <= 10_000_000):
            raise HTTPException(status_code=400,
                                detail=f"単価が範囲外です: {item.item_key}")
        if item.labor_ratio is not None and not (
                LABOR_RATIO_MIN <= item.labor_ratio <= LABOR_RATIO_MAX):
            raise HTTPException(
                status_code=400,
                detail=(f"労務比率は {LABOR_RATIO_MIN}〜{LABOR_RATIO_MAX} で入力してください"
                        f"（材工共単価に占める労務費の割合）: {item.item_key}"))
        if item.productivity is not None and not (
                PRODUCTIVITY_MIN <= item.productivity <= PRODUCTIVITY_MAX):
            raise HTTPException(
                status_code=400,
                detail=(f"歩掛は {PRODUCTIVITY_MIN}〜{PRODUCTIVITY_MAX} で入力してください"
                        f"（その単位 1 あたりに要る人工・人日）: {item.item_key}"))
    # exclude_unset: 送られてこなかった labor_ratio / productivity を「触らない」として
    # 通す（キーごと落とす）。落とさないと、それらを知らない呼び出しが
    # 単価を保存するたび入力済みの比率・歩掛を全部消す
    saved = await UnitPriceService.upsert_bulk(
        db, admin.organization_id,
        [i.model_dump(exclude_unset=True) for i in body.items])
    return {"message": f"単価を保存しました（{saved} 件）", "saved": saved}
