"""
招待API
ユーザー招待の作成・検証・受諾

## メールアドレスは全体で一意（2026-08-03 段階5-1）
`users.email` は組織をまたいで一意（`uq_users_email`）。理由はモデル側の
`User` docstring に書いたとおりで、ログインが組織を指定せずメールだけで
1行に決め打ちしているため、重複した瞬間に **双方が 500 でログイン不能**になる。

そのためこのファイルの重複チェックは **自組織内ではなく全体**を見る。
旧実装は `User.organization_id == org_id` で絞っており、他社に同じメールが
居ても素通りして招待を作れてしまっていた（受諾時に壊れる）。

## 「拒否するだけ」にしない
既に別の組織に居る人を弾くだけだと、転職・異動という正当な運用が詰む。
招待元の管理者が `allow_transfer=true` を明示した招待に限り、
本人が `POST /api/invitations/accept-transfer` で
**現在のパスワードを入力して同意を示した場合だけ**所属を移せる。
管理者が一方的に他社のユーザーを引き抜く経路は作らない。

## 分かっている副作用（隠さない）
全体スコープで「既に登録されています」と返す以上、任意の組織の管理者は
「そのメールアドレスがこのシステムに存在するか」を知り得る。
1メール=1組織を DB で強制する以上どう返しても差は出るため許容する。
ただし **相手の組織名・氏名は返さない**（誰がどこに居るかまでは出さない）。

## 2026-08-04（段階5-確定）で直したこと
1. **転籍受諾の総当たり口を塞いだ。** accept-transfer は認証不要でパスワードを
   検証するのに、レート制限のデコレータが無く既定の 300回/分が効いていた
   （ログインは 10回/分）。＝ログイン保護の外側に30倍緩い口を新設していた。
   いまは 5回/分/IP（`TRANSFER_RATE_LIMIT`）＋招待1枚あたり
   `MAX_TRANSFER_PASSWORD_ATTEMPTS` 回の二段で縛る。
2. **他組織の未使用招待によるアドレス占有をやめた。** 作成時に全組織の未使用招待を
   409 で弾いていたため、任意のテナントが任意のメールアドレス（アカウントが
   まだ無いものも含む）を全社的に招待不能にできた。被害側は相手の招待を
   取り消せない。いまは併存を許し、**先着成立・後着は受諾時に失敗**とし、
   その事実を `warning` で管理者に返す。
3. **メールを正規形（小文字）で保存する。** 保存側が招待の表記のままだったため、
   ローカル部に大文字を含むアドレスで招待された人が **どの表記でもログインできない**
   状態になっていた（`normalize_email` と auth 側の大小無視引きで両側から塞ぐ）。
4. **所属の移動を記録する。** 以前は users.organization_id を上書きするだけで
   移動の事実がどこにも残らず、移動元からは人が黙って消えた。
   `invitations.transferred_from_organization_id` に残す。

## 残っている設計上の論点（翔さんの判断が要る）
任意の組織の管理者が、**関係の無い他組織のユーザー宛にも**転籍招待を作れる
（作れるだけで、本人がパスワードを入れない限り何も起きない）。
関係性の要求や「移動先の招待＋移動元の同意」の二段化はアーキテクチャの変更なので
ここでは行っていない。上の 1. は総当たりの成立可能性を潰す対症であり、
「誰が転籍招待を出せるか」は未決のまま（役割の上限は 2026-11-05 に適用済み。
`can_assign_role` が通常招待にも転籍招待にも効く）。
"""
import logging
from datetime import datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_db, get_current_user, get_current_org_id
from src.config import settings
from src.core.rate_limit import TRANSFER_RATE_LIMIT, limiter
from src.core.security import (
    generate_invitation_token,
    get_password_hash,
    verify_password,
    create_access_token,
    create_refresh_token,
    token_digest,
    password_policy_error,
)
from src.core.permissions import Role, can_assign_role, has_permission
from src.db.models import User, Invitation, Organization, RefreshToken

logger = logging.getLogger(__name__)

router = APIRouter()


# 一意制約違反を「メール重複」と特定するための制約名（alembic/models と一致させる）。
# 大小無視の関数索引（uq_users_email_lower）も同じ「メール重複」として扱う
_EMAIL_UNIQUE_CONSTRAINTS = ("uq_users_email", "uq_users_email_lower")

# 転籍受諾で現在のパスワードを間違えられる回数の上限（招待1枚あたり）。
#
# なぜ IP のレート制限だけでは足りないか（2026-08-04 の敵対検証で実測）:
#   accept-transfer は認証不要で、本人確認はリクエスト本文の current_password だけ。
#   ここにレート制限が無く、既定の 300回/分 が効いていた（ログインは 10回/分）。
#   ＝ログイン保護の外側に、実質30倍緩いパスワード総当たり口を新設していた。
#   しかも任意の組織の管理者が、無関係な他組織のユーザー宛に転籍招待を作れ、
#   トークンは作成APIの応答にそのまま返る（メール配送を経由する必要すらない）。
#   IP 単位の制限は接続元を変えれば回避できるので、**招待1枚で試せる回数**も縛る。
#   上限に達した招待はその場で閉じる（作り直しは認証＋レート制限＋記録の下でしかできない）。
MAX_TRANSFER_PASSWORD_ATTEMPTS = 5

# 既存ユーザーが居るときに管理者へ返す案内。何をすればいいかまで書く
_TRANSFER_GUIDE = (
    "このメールアドレスは既に別の組織のアカウントで使われています。"
    "同じメールアドレスを2つの組織で使うことはできません"
    "（できてしまうと双方がログインできなくなります）。"
    "転職・異動でこの方の所属を貴社へ移すのであれば、"
    "「所属を移す招待」として作り直してください（allow_transfer=true）。"
    "その招待は、ご本人が現在のパスワードを入力して承諾したときだけ有効になります。"
    "所属は移さず貴社でも別アカウントを持ちたい場合は、"
    "別のメールアドレスで招待してください。"
)


def normalize_email(email: str) -> str:
    """保存・照合に使うメールの正規形（前後の空白を落として小文字化）

    なぜ必要か（2026-08-04 の敵対検証で実測された締め出し）:
        重複判定は `func.lower(User.email)` で大小無視に統一されたのに、
        **ユーザー行に保存する値は招待に入力された表記のまま**だった。
        pydantic の EmailStr はドメイン部だけを小文字化しローカル部の大小を保つため、
        管理者が `Taro.Yamada@Example.com` を招待すると DB には
        `Taro.Yamada@example.com` という「招待した側も招待された側も知らない
        第三の表記」が入る。ログインは完全一致だったので、
        本人が届いた表記で入れても全部小文字で入れても 401 になり、
        文言は「メールアドレスまたはパスワードが正しくありません」でパスワード誤りと
        区別できず、本人にも管理者にも原因が分からず自力で回復できなかった。

    対処は入口での正規化（ここ）と、ログインの大小無視引き（src/api/auth.py）の両方。
    片方だけだと、既に第三の表記で入っている行が救えない／新規で増え続ける。
    """
    return email.strip().lower()


async def _find_users_by_email(db: AsyncSession, email: str) -> list[User]:
    """メールでユーザーを引く（大小無視・複数行でも落ちない）

    `scalar_one_or_none()` を使わないのは、既存DBに大小違いや
    移行前の重複が残っていても **ここで 500 にしないため**。
    件数は呼び出し側が意味づけする。
    """
    result = await db.execute(
        select(User).where(func.lower(User.email) == email.lower())
    )
    return list(result.scalars().all())


def _is_email_unique_violation(exc: IntegrityError) -> bool:
    """IntegrityError が users.email の一意制約違反かどうか（大小無視の索引も含む）"""
    text_body = str(getattr(exc, "orig", exc))
    return any(name in text_body for name in _EMAIL_UNIQUE_CONSTRAINTS)


# ============================================================
# Pydantic Schemas
# ============================================================

class InvitationCreate(BaseModel):
    """招待作成リクエスト"""
    email: EmailStr
    role: str = "member"
    # 既に別組織に居る人の所属を移す招待か。既定は false（明示しない限り転籍にしない）
    allow_transfer: bool = False


class InvitationResponse(BaseModel):
    """招待レスポンス（URLを含む）"""
    id: str
    email: str
    role: str
    invitation_link: str
    expires_at: datetime
    allow_transfer: bool = False
    # 招待は作れたが、管理者に知らせるべきことがある場合の一言（2026-08-04 段階5-確定）。
    # 「拒否する」と「黙って通す」の間を埋める。None なら特筆事項なし
    warning: str | None = None


class InvitationVerifyResponse(BaseModel):
    """招待検証レスポンス"""
    valid: bool
    email: str | None = None
    organization_name: str | None = None
    role: str | None = None
    # この招待は既存アカウントの所属を移すものか（受諾画面の出し分け用）。
    # true のとき、受諾には新規パスワードではなく **現在のパスワード** が要る
    allow_transfer: bool = False
    # 招待先のメールに既存アカウントがあるか。招待リンクを持っている本人にしか
    # 見えない情報なので、ここは正直に返して受諾画面を間違えさせない
    existing_account: bool = False
    # 無効な場合の理由（画面に「なぜ使えないか」を出すため。valid=true なら None）
    reason: str | None = None


class InvitationAcceptRequest(BaseModel):
    """招待受諾リクエスト（新規アカウント作成）"""
    token: str
    password: str
    full_name: str


class InvitationTransferRequest(BaseModel):
    """招待受諾リクエスト（既存アカウントの所属を移す）

    `current_password` は本人確認そのもの。これが無いと、招待を出した側が
    他社のアカウントを一方的に自社へ移せてしまう。
    """
    token: str
    current_password: str
    # 移動先で表示する氏名を変えたい場合のみ。None なら現在の氏名を維持する
    # （送られてこなかった値を勝手に書き換えない）
    full_name: str | None = None


class InvitationAcceptResponse(BaseModel):
    """招待受諾レスポンス"""
    status: str
    user: dict




def _invite_base_url(request: Request) -> str:
    """招待URLの基点。ブラウザの Origin（ngrok 等の実公開URL）を優先する。

    旧実装は settings.INVITATION_BASE_URL（既定 localhost:3000）固定で、
    ngrok 経由で作った招待リンクが檀社長の端末から開けなかった（2026-07-28 是正）。
    """
    origin = request.headers.get("origin") or ""
    if origin.startswith("http://") or origin.startswith("https://"):
        return f"{origin}/invite"
    return settings.INVITATION_BASE_URL

# ============================================================
# Endpoints
# ============================================================

@router.post("", response_model=InvitationResponse)
async def create_invitation(
    request: Request,
    data: InvitationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """招待を作成

    管理者がユーザーを招待。招待URLをレスポンスで返す。
    """
    # 権限チェック (owner または admin のみ)
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="招待を作成する権限がありません",
        )

    # ロール検証
    try:
        role = Role(data.role)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"無効なロール: {data.role}",
        )

    # 役割の上限。メールの照合より前に置き、権限のない者へメールの存在を返さない
    if not can_assign_role(current_user.role, role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ご自身の役割より上の役割では招待できません。オーナーの招待はオーナーだけが作成できます。",
        )

    # ------------------------------------------------------------------
    # 既存ユーザーチェック（**全組織を見る**）
    # 旧実装は自組織だけを見ており、他社に同じメールが居ても招待を作れた。
    # 受諾すると users.email の一意制約に当たって落ちる（制約導入前は
    # そのまま2行入り、双方がログイン不能になった）
    # ------------------------------------------------------------------
    # 保存する表記をここで確定させる。以降はこの値だけを使う
    # （招待に入った表記のまま users に入れると、本人がどの表記でもログインできなくなる）
    email = normalize_email(data.email)

    existing_users = await _find_users_by_email(db, email)
    same_org = [u for u in existing_users if u.organization_id == org_id]
    other_org = [u for u in existing_users if u.organization_id != org_id]

    if same_org:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="このメールアドレスは既に貴社に登録されています。"
                   "ログインできない場合はパスワードの再設定をご案内ください。",
        )

    if other_org and not data.allow_transfer:
        # 「拒否するだけ」にしない: 何をすれば通るのかを本文に書く
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_TRANSFER_GUIDE,
        )

    if data.allow_transfer and not other_org:
        # 転籍のつもりで出したが移す相手が居ない。黙ってフラグを落として
        # 通常招待にすると、管理者は「転籍招待を出した」と思い込んだままになる
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="所属を移す招待にはできません。"
                   "このメールアドレスの既存アカウントが見つかりませんでした。"
                   "新しく参加していただく場合は通常の招待（allow_transfer なし）"
                   "を作成してください。",
        )

    # ------------------------------------------------------------------
    # 既存の未使用招待をチェック
    #
    # 自組織の重複は今までどおり拒否する（作り直しなら先に取り消させる）。
    #
    # 他組織の未使用招待は **拒否しない**（2026-08-04 段階5-確定で緩和）。
    # 段階5-1 はここを全組織スコープの 409 にしていたが、実測すると
    # **任意のテナントが任意のメールアドレスを全社的に招待不能にできた**:
    #   - 判定は「そのメールのユーザーが実在するか」を見ないので、
    #     まだ誰のアカウントも無いアドレス（これから採用する人・他社の担当者）にも効く
    #   - 被害側は相手の招待を取り消せない（DELETE は organization_id で絞られ 404）
    #   - 加害側は期限前に貼り直せば無期限に占有できる
    #   - エラー本文が「別の組織から有効な招待が出ています」と明かすので、
    #     他社の採用動向の偵察にもなる
    # 受諾時には既に重複を弾く実装がある（accept の 409 と IntegrityError 捕捉）ので、
    # 作成時点で全組織を止めるのは過剰。**併存を許して先着成立**にし、
    # 後着が失敗し得ることは警告として管理者に返す（黙って通しはしない）。
    # ------------------------------------------------------------------
    result = await db.execute(
        select(Invitation).where(
            func.lower(Invitation.email) == email,
            Invitation.used_at.is_(None),
            Invitation.expires_at > datetime.utcnow()
        )
    )
    pending = list(result.scalars().all())
    if any(inv.organization_id == org_id for inv in pending):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="このメールアドレスには既に有効な招待があります。"
                   "作り直す場合は、先に既存の招待を取り消してください。",
        )

    warning: str | None = None
    if pending:
        # 相手が誰かは明かさない（組織名・人数を出すと他社の動向が読める）
        warning = ("このメールアドレスには、別の組織からも有効な招待が出ています。"
                   "先に承諾された方だけが成立し、もう一方は承諾の時点で失敗します"
                   "（1つのメールアドレスは1つの組織にしか所属できないため）。"
                   "ご本人に、どちらの招待を使うかを確認してください。")

    # 招待トークン生成
    token = generate_invitation_token()
    expires_at = datetime.utcnow() + timedelta(hours=settings.INVITATION_EXPIRE_HOURS)

    # 招待作成
    invitation = Invitation(
        organization_id=org_id,
        email=email,
        role=data.role,
        allow_transfer=data.allow_transfer,
        token=token,
        invited_by=current_user.id,
        expires_at=expires_at,
    )
    db.add(invitation)
    await db.commit()
    await db.refresh(invitation)

    # 招待URLを生成
    invitation_link = f"{_invite_base_url(request)}/{token}"

    return InvitationResponse(
        id=str(invitation.id),
        email=invitation.email,
        role=invitation.role,
        invitation_link=invitation_link,
        expires_at=invitation.expires_at,
        allow_transfer=bool(invitation.allow_transfer),
        warning=warning,
    )


@router.get("", response_model=list[InvitationResponse])
async def list_invitations(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """招待一覧を取得"""
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="招待一覧を表示する権限がありません",
        )

    result = await db.execute(
        select(Invitation).where(
            Invitation.organization_id == org_id,
            Invitation.used_at.is_(None)
        ).order_by(Invitation.created_at.desc())
    )
    invitations = result.scalars().all()

    return [
        InvitationResponse(
            id=str(inv.id),
            email=inv.email,
            role=inv.role,
            invitation_link=f"{_invite_base_url(request)}/{inv.token}",
            expires_at=inv.expires_at,
            allow_transfer=bool(inv.allow_transfer),
        )
        for inv in invitations
        # 上位の役割の招待リンクを見せると、読み取った本人が受諾して役割が上がる
        if can_assign_role(current_user.role, inv.role)
    ]


@router.delete("/{invitation_id}")
async def delete_invitation(
    invitation_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """招待を取り消し"""
    if not has_permission(current_user.role, Role.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="招待を取り消す権限がありません",
        )

    # IDOR対策: org_idでフィルタ
    result = await db.execute(
        select(Invitation).where(
            Invitation.id == invitation_id,
            Invitation.organization_id == org_id
        )
    )
    invitation = result.scalar_one_or_none()

    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="招待が見つかりません",
        )

    await db.delete(invitation)
    await db.commit()

    return {"status": "success", "message": "招待を取り消しました"}


@router.get("/verify/{token}", response_model=InvitationVerifyResponse)
async def verify_invitation(
    token: str,
    db: AsyncSession = Depends(get_db),
):
    """招待トークンを検証（認証不要）

    受諾画面がどちらの入力を出すか（新規パスワード / 現在のパスワード）を
    決められるよう、転籍招待かどうかと既存アカウントの有無を返す。
    無効なときは理由も返す（旧実装は valid=false だけで、利用者は
    期限切れなのか使用済みなのか分からなかった）。
    """
    result = await db.execute(
        select(Invitation).where(Invitation.token == token)
    )
    invitation = result.scalar_one_or_none()

    if not invitation:
        return InvitationVerifyResponse(
            valid=False, reason="この招待リンクは存在しません。")

    if invitation.used_at:
        return InvitationVerifyResponse(
            valid=False, reason="この招待は既に使用されています。")

    if invitation.expires_at < datetime.utcnow():
        return InvitationVerifyResponse(
            valid=False, reason="この招待は有効期限が切れています。")

    # 組織名を取得
    org_result = await db.execute(
        select(Organization).where(Organization.id == invitation.organization_id)
    )
    organization = org_result.scalar_one_or_none()

    existing_users = await _find_users_by_email(db, invitation.email)
    existing_account = bool(existing_users)

    # 既存アカウントがあるのに転籍招待でない＝受諾すると必ず失敗する招待。
    # 入力させてから落とすのではなく、この時点で無効と伝える
    if existing_account and not invitation.allow_transfer:
        return InvitationVerifyResponse(
            valid=False,
            email=invitation.email,
            organization_name=organization.name if organization else None,
            role=invitation.role,
            existing_account=True,
            reason="このメールアドレスには既にアカウントがあります。"
                   "同じメールアドレスで新しくアカウントを作ることはできません。"
                   "所属を移す場合は、招待した組織の管理者に"
                   "「所属を移す招待」を作り直してもらってください。",
        )

    # 転籍招待なのに移す相手が居ない＝受諾しようがない
    if invitation.allow_transfer and not existing_account:
        return InvitationVerifyResponse(
            valid=False,
            email=invitation.email,
            organization_name=organization.name if organization else None,
            role=invitation.role,
            allow_transfer=True,
            reason="所属を移す招待ですが、このメールアドレスの既存アカウントが"
                   "見つかりません。招待した組織の管理者にご連絡ください。",
        )

    return InvitationVerifyResponse(
        valid=True,
        email=invitation.email,
        organization_name=organization.name if organization else None,
        role=invitation.role,
        allow_transfer=bool(invitation.allow_transfer),
        existing_account=existing_account,
    )


@router.post("/accept", response_model=InvitationAcceptResponse)
async def accept_invitation(
    response: Response,
    data: InvitationAcceptRequest,
    db: AsyncSession = Depends(get_db),
):
    """招待を受諾してユーザー作成（認証不要）"""
    # 招待検証
    result = await db.execute(
        select(Invitation).where(Invitation.token == data.token)
    )
    invitation = result.scalar_one_or_none()

    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="招待が見つかりません",
        )

    if invitation.used_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="この招待は既に使用されています",
        )

    if invitation.expires_at < datetime.utcnow():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="招待の有効期限が切れています",
        )

    if invitation.allow_transfer:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="この招待は既存アカウントの所属を移すためのものです。"
                   "新しいパスワードではなく、現在お使いのパスワードで"
                   "承諾してください（所属の移動）。",
        )

    # パスワード検証
    if error := password_policy_error(data.password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error,
        )

    # 既存アカウントの二重作成を防ぐ（users.email は全体で一意）。
    # DB 制約だけに任せると IntegrityError の生文が利用者に出るので、
    # 先に人が読める言葉で止める
    if await _find_users_by_email(db, invitation.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="このメールアドレスには既にアカウントがあります。"
                   "同じメールアドレスで新しくアカウントを作ることはできません。"
                   "既存のアカウントでログインするか、所属を移す場合は"
                   "招待元の管理者に「所属を移す招待」を作り直してもらってください。",
        )

    # ユーザー作成。メールは必ず正規形で保存する。
    # ここを invitation.email のまま入れると、招待の表記に大文字が混ざっていた場合に
    # 「招待した側も本人も知らない第三の表記」が users に入り、本人がログインできなくなる
    # （2026-08-04 実測。既存の招待行は正規化前の値を持ち得るのでここでも通す）
    user = User(
        organization_id=invitation.organization_id,
        email=normalize_email(invitation.email),
        hashed_password=get_password_hash(data.password),
        full_name=data.full_name,
        role=invitation.role,
    )
    db.add(user)

    # 招待を使用済みに
    invitation.used_at = datetime.utcnow()

    try:
        await db.commit()
    except IntegrityError as exc:
        # 上のチェックと commit の間に別の受諾が入った場合（競合）。
        # DB 制約が最後の砦として効く。500 にせず、何が起きたか伝える
        await db.rollback()
        if _is_email_unique_violation(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="このメールアドレスのアカウントが同時に作成されました。"
                       "既存のアカウントでログインしてください。",
            )
        raise
    await db.refresh(user)

    # トークン生成
    access_token = create_access_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
        token_version=user.token_version or 0,
    )
    refresh_token = create_refresh_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
        token_version=user.token_version or 0,
    )

    # リフレッシュトークンをDBに保存
    refresh_token_record = RefreshToken(
        user_id=user.id,
        token_hash=token_digest(refresh_token),
        expires_at=datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(refresh_token_record)
    await db.commit()

    # Cookieにセット
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=not settings.DEBUG,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=not settings.DEBUG,
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    )

    return InvitationAcceptResponse(
        status="success",
        user={
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "organization_id": str(user.organization_id),
        }
    )


# ============================================================
# 所属を移す（転籍・2026-08-03 段階5-1）
# ============================================================
#
# なぜ「拒否するだけ」で終わらせないのか:
#     users.email が全体で一意になると、転職・異動した人は
#     「同じメールでは新しい会社に入れない」状態になる。拒否だけで導線が無いと、
#     現場は「別のメールを作る」か「片方のアカウントを消す」しか選べない。
#     前者は同一人物の履歴が分断され、後者はデータの消失になる。
#
# 誰が実行できるのか:
#     招待した側の管理者が `allow_transfer=true` を明示した招待に対して、
#     **本人が現在のパスワードを入力した場合だけ**成立する。
#     管理者だけで他社のユーザーを引き抜ける経路は作らない。
#
# 移動して何が変わるか（変わらないか）:
#     変わるのは users.organization_id と role だけ。
#     元の組織のプロジェクト・部材・数量は organization_id が別列で保持されており
#     **1件も動かない**（この人が作った案件も元の組織に残る）。
#     Project.created_by は履歴としてこの user_id を指したままにする
#     （作った人の記録を書き換えないため）。
#
# セッションの扱い:
#     所属判定は毎リクエスト DB から引く（deps.get_current_org_id は
#     current_user.organization_id を返し、JWT の組織クレームは使っていない）。
#     よって古いアクセストークンで前の組織のデータが見える窓は無い。
#     既存のリフレッシュトークンも意図的に消さない
#     （消すと他端末が黙ってログアウトされる。安全上の必要が無いのに
#     利用者の状態を勝手に壊さない）。


@router.post("/accept-transfer", response_model=InvitationAcceptResponse)
@limiter.limit(TRANSFER_RATE_LIMIT)
async def accept_transfer_invitation(
    request: Request,
    response: Response,
    data: InvitationTransferRequest,
    db: AsyncSession = Depends(get_db),
):
    """既存アカウントの所属を移す（認証不要・現在のパスワードで本人確認）

    ブルートフォース対策は二段（2026-08-04 段階5-確定）:
      1. `@limiter.limit(TRANSFER_RATE_LIMIT)` = 5回/分/IP（ログインの 10回/分 より厳しい）
      2. 招待1枚あたりの失敗上限 `MAX_TRANSFER_PASSWORD_ATTEMPTS` 回
         （接続元を変えられても、1枚の招待で試せる回数は有限）

    どちらも入る前は既定の 300回/分だけが効いており、
    **ログイン保護の外側にパスワード総当たり口があった**（誤パスワード15連投で 429 が0回）。
    """
    result = await db.execute(
        select(Invitation).where(Invitation.token == data.token)
    )
    invitation = result.scalar_one_or_none()

    if not invitation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="招待が見つかりません",
        )

    if invitation.used_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="この招待は既に使用されています",
        )

    if invitation.expires_at < datetime.utcnow():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="招待の有効期限が切れています",
        )

    if not invitation.allow_transfer:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="この招待は所属を移すためのものではありません。"
                   "所属を移すには、招待元の管理者に"
                   "「所属を移す招待」を作成してもらってください。",
        )

    existing = list((await db.execute(
        select(User).where(func.lower(User.email) == normalize_email(invitation.email))
        .with_for_update().execution_options(populate_existing=True)
    )).scalars().all())
    if not existing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="このメールアドレスのアカウントが見つかりません。"
                   "先に通常の招待でアカウントを作成してください。",
        )
    if len(existing) > 1:
        # 移行前の重複が残っているDB。どれを移すか機械に決めさせない
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="このメールアドレスのアカウントが複数見つかりました。"
                   "どれを移すか判断できないため中止しました。"
                   "システム管理者にご連絡ください"
                   "（users テーブルのメールアドレス重複の解消が必要です）。",
        )
    user = existing[0]

    # 試行上限に達した招待は使えない。IP を変えても回避できない縛り
    if (invitation.failed_attempts or 0) >= MAX_TRANSFER_PASSWORD_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"パスワードの入力を{MAX_TRANSFER_PASSWORD_ATTEMPTS}回間違えたため、"
                   "この招待は使えなくなりました。"
                   "招待元の管理者に「所属を移す招待」を作り直してもらってください。",
        )

    # 本人確認。ここが転籍の同意そのもの
    try:
        password_ok = verify_password(data.current_password, user.hashed_password)
    except Exception:
        password_ok = False
    if not password_ok:
        # 失敗を数える。数えないと「何回でも試せる」に戻る。
        # 上限に達したらその場で招待を閉じる（黙って無効にはせず、次の要求で理由を返す）
        invitation.failed_attempts = (invitation.failed_attempts or 0) + 1
        remaining = MAX_TRANSFER_PASSWORD_ATTEMPTS - invitation.failed_attempts
        await db.commit()
        logger.warning(
            "転籍受諾のパスワード誤り: invitation=%s email=%s 失敗%d回目 残り%d回",
            invitation.id, invitation.email, invitation.failed_attempts, max(remaining, 0),
        )
        if remaining <= 0:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"パスワードの入力を{MAX_TRANSFER_PASSWORD_ATTEMPTS}回間違えたため、"
                       "この招待は使えなくなりました。"
                       "招待元の管理者に「所属を移す招待」を作り直してもらってください。",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"現在のパスワードが正しくありません（残り{remaining}回で"
                   "この招待は使えなくなります）",
        )

    if not user.is_active:
        # 無効化されたアカウントを転籍でこっそり復活させない
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="このアカウントは無効化されています。"
                   "所属を移す前に、現在の組織の管理者に有効化を依頼してください。",
        )

    if user.organization_id == invitation.organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="既にこの組織に所属しています。",
        )

    # 移動元の最後の owner を連れ出さない（組織が管理者不在になる）
    if has_permission(user.role, Role.OWNER):
        remaining_owners = await db.scalar(
            select(func.count()).select_from(User).where(
                User.organization_id == user.organization_id,
                User.id != user.id,
                func.lower(User.role) == Role.OWNER.value,
                User.is_active.is_(True),
            )
        )
        if not remaining_owners:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="現在の組織で唯一の owner のため、所属を移せません。"
                       "組織に管理者が居なくなり、以後だれも設定変更や招待が"
                       "できなくなります。先に現在の組織で別の方を owner に"
                       "してから、もう一度お試しください。",
            )

    previous_org_id = user.organization_id
    previous_role = user.role

    # 所属とロールを移す。氏名は送られてきた時だけ変える
    user.organization_id = invitation.organization_id
    user.role = invitation.role
    if data.full_name is not None and data.full_name.strip():
        user.full_name = data.full_name.strip()
    invitation.used_at = datetime.utcnow()
    # 移動の事実を残す（2026-08-04 段階5-確定）。
    # 以前は previous_org_id を応答JSONに一度返すだけで永続化しておらず、
    # 移動元の管理者から見ると「利用者一覧から人が黙って消える」だけだった。
    # テナント所属＝アクセス権の根幹の変更が記録の外にあるのはおかしい。
    # 移動元は次で追える:
    #   SELECT * FROM invitations WHERE transferred_from_organization_id = <自組織>
    invitation.transferred_from_organization_id = previous_org_id

    await db.flush()
    await db.refresh(user)

    # 新しい所属でトークンを発行し直す
    access_token = create_access_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
        token_version=user.token_version or 0,
    )
    refresh_token = create_refresh_token(
        user_id=user.id,
        organization_id=user.organization_id,
        role=user.role,
        token_version=user.token_version or 0,
    )
    db.add(RefreshToken(
        user_id=user.id,
        token_hash=token_digest(refresh_token),
        expires_at=datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    ))
    await db.commit()

    # 通行証の保存まで確定してから、成立を記録する。
    logger.warning(
        "所属の移動が成立: user=%s email=%s %s(role=%s) → %s(role=%s) invitation=%s",
        user.id, user.email, previous_org_id, previous_role,
        user.organization_id, user.role, invitation.id,
    )

    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=not settings.DEBUG,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=not settings.DEBUG,
        samesite="lax",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    )

    return InvitationAcceptResponse(
        status="transferred",
        user={
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "organization_id": str(user.organization_id),
            "previous_organization_id": str(previous_org_id),
        }
    )
