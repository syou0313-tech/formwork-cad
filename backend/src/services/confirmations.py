"""確かめ（読みの確かめ・図面の質疑）の書く入口と状態の移り方（板 T-Q0 の (4)・2026-11-29）。

決まりは `docs/confirmations-foundation.md` 第 3 節:
1. 見張り・読取が確かめを作る。同じ（案件・種類・出どころ・指紋）の行があれば新しく作らず、材料の指紋
   （basis_digest）・質問・選択肢・根拠・AI の案を更新する。
2. 答えた行の材料が答えた時と違えば `stale`（聞き直す）。答えは消さずに残す（画面は前の答えを推奨に出す）。
   材料が答えた時に戻れば `answered` に戻る。
3. 疑いが消えた行は `withdrawn`（消さない・答えた記録が残る）。同じ指紋がまた出たら、答えと材料を見て
   `answered`／`stale`／`open` に戻す。
4. 値の項目（value_key）を持つ確かめの答えは、値の契約の状態「答え」になる（`contract_answer`）。

出どころが一部でも確かめられなかった時（見張りの失敗）は、取り下げを行わない（確かめられなかった物を「疑いが
消えた」と読まない・黙って捨てない）。

この段では、見張りの答えの置き場は今のまま（案件の設定 `watch_answers`）で、計算もそれを読む。確かめの表へ移して
読む側を切り替えるのは (5)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
from typing import Any, Iterable
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import CONFIRMATION_KINDS, Confirmation, Floor, Member
from src.services.question_list import STAGE_TITLES, WATCH_STAGE
from src.services.value_contract import ContractValue

WATCH_SOURCE_PREFIX = "watch:"
# 見張りの種類のうち、図面そのものの食い違い（図面の質疑・案件の責任者へ）を聞く物。今の見張りはどれも
# 読みの確かめ（AI の読み違いの恐れ・使う人へ）。図面の質疑を作る見張りを足す時にここへ足す（2 つを混ぜない）
DRAWING_QUERY_WATCHES: frozenset[str] = frozenset()
DIGEST_LENGTH = 64          # basis_digest の列の長さ
OPEN, ANSWERED, STALE, WITHDRAWN = "open", "answered", "stale", "withdrawn"
LIVE_STATUSES = (OPEN, ANSWERED, STALE)
NO_STAGE_TITLE = "段の決まらない確かめ"


@dataclass(frozen=True)
class ConfirmationDraft:
    """見張り・読取が出す確かめ 1 件（まだ DB に無い形）"""
    kind: str
    source: str
    fingerprint: str
    target_key: str
    question: str
    basis_digest: str | None = None
    stage: int | None = None
    member_id: UUID | None = None
    value_key: str | None = None
    options: list[dict] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)
    proposal: dict | None = None


class ConfirmationChanged(Exception):
    """答えようとした確かめの中身が、画面が見ていた時から変わった（409）"""


class ConfirmationRefused(ValueError):
    """答えの形が確かめに合わない（422）"""


def _digest(value: str | None) -> str | None:
    """材料の指紋を列の長さに収める（長い物は sha256 にする。同じ材料なら同じ値）"""
    if value is None or value == "":
        return None
    if len(value) <= DIGEST_LENGTH:
        return value
    return hashlib.sha256(value.encode()).hexdigest()


def drafts_from_watch(watch: dict | None) -> list[ConfirmationDraft]:
    """見張りの結果（run_watches）から、人に聞く疑い（handling ask・質問あり）だけを確かめにする。

    指紋は疑いの鍵（見張りの種類と場所から作る・同じ所なら同じ値）、材料の指紋は回答用の指紋を優先
    （部材・図面が変わると変わる）。知らせるだけの疑い（notify）は確かめにしない（答えを求めない）。
    """
    drafts: list[ConfirmationDraft] = []
    for item in (watch or {}).get("suspicions") or []:
        if item.get("handling") != "ask" or not isinstance(item.get("question"), str) or not item["question"].strip():
            continue
        kind_name = str(item.get("kind") or "")
        key = str(item.get("key") or "")
        if not kind_name or not key:
            continue
        stage, _member = WATCH_STAGE.get(kind_name, (5, "other"))
        recommended = item.get("recommended")
        options = [{"value": o.get("value"), "label": o.get("label"), "resolves": bool(o.get("resolves")),
                    "recommended": o.get("value") == recommended}
                   for o in item.get("options") or [] if isinstance(o, dict)]
        evidence = [{"text": item.get("evidence"), "location": item.get("location") or {},
                     "details": list(item.get("details") or []),
                     "low_m2": item.get("low_m2"), "high_m2": item.get("high_m2")}]
        drafts.append(ConfirmationDraft(
            kind="drawing_query" if kind_name in DRAWING_QUERY_WATCHES else "reading",
            source=f"{WATCH_SOURCE_PREFIX}{kind_name}"[:64], fingerprint=key, target_key=key,
            question=item["question"].strip(),
            basis_digest=_digest(item.get("answer_fingerprint") or item.get("fingerprint")), stage=stage,
            options=options, evidence=evidence,
        ))
    return drafts


def _answered_digest(row: Confirmation) -> str | None:
    return (row.answer or {}).get("basis_digest") if isinstance(row.answer, dict) else None


def _status_for(row: Confirmation, digest: str | None) -> str:
    """材料の指紋が digest の時の状態（答えが無ければ未回答・答えた時と同じなら答えた・違えば聞き直す）"""
    if row.answer is None or row.answered_at is None:
        return OPEN
    return ANSWERED if _answered_digest(row) == digest else STALE


async def sync_confirmations(db: AsyncSession, project_id: UUID, source_prefix: str,
                             drafts: Iterable[ConfirmationDraft], *, complete: bool = True) -> dict[str, int]:
    """出どころの頭が source_prefix の確かめを、今の drafts に合わせる（決まりは冒頭の 1〜3）。

    complete が False（出どころの一部が確かめられなかった）の時は、出ていない行を取り下げない。
    flush までで、確定（commit）は呼ぶ側が行う。戻り値は数（created・updated・stale・withdrawn・reopened・unchanged）。
    """
    counts = {"created": 0, "updated": 0, "stale": 0, "withdrawn": 0, "reopened": 0, "unchanged": 0}
    seen: dict[tuple[str, str, str], ConfirmationDraft] = {}
    for draft in drafts:
        if not draft.source.startswith(source_prefix):
            raise ValueError(f"出どころ {draft.source} は {source_prefix} の確かめではありません")
        if draft.kind not in CONFIRMATION_KINDS:
            raise ValueError(f"確かめの種類 {draft.kind} は使えません")
        seen[(draft.kind, draft.source, draft.fingerprint)] = draft     # 同じ指紋が 2 回出たら後の物（重ねない）
    rows = (await db.execute(
        select(Confirmation).where(Confirmation.project_id == project_id)
        .where(Confirmation.source.startswith(source_prefix, autoescape=True))
        .with_for_update()
    )).scalars().all()
    existing = {(row.kind, row.source, row.fingerprint): row for row in rows}
    for identity, draft in seen.items():
        digest = _digest(draft.basis_digest)
        row = existing.get(identity)
        if row is None:
            db.add(Confirmation(
                project_id=project_id, kind=draft.kind, source=draft.source, stage=draft.stage,
                member_id=draft.member_id, value_key=draft.value_key, target_key=draft.target_key,
                fingerprint=draft.fingerprint, basis_digest=digest, question=draft.question,
                proposal=draft.proposal, options=list(draft.options), evidence=list(draft.evidence), status=OPEN,
            ))
            counts["created"] += 1
            continue
        status = _status_for(row, digest)
        content = {"stage": draft.stage, "member_id": draft.member_id, "value_key": draft.value_key,
                   "target_key": draft.target_key, "basis_digest": digest, "question": draft.question,
                   "proposal": draft.proposal, "options": list(draft.options), "evidence": list(draft.evidence)}
        changed = {name: value for name, value in content.items() if getattr(row, name) != value}
        if row.status == WITHDRAWN:
            counts["reopened"] += 1
        elif status == STALE and row.status != STALE:
            counts["stale"] += 1
        elif changed or status != row.status:
            counts["updated"] += 1
        else:
            counts["unchanged"] += 1
        for name, value in changed.items():
            setattr(row, name, value)
        row.status = status
    if complete:
        for identity, row in existing.items():
            if identity not in seen and row.status in LIVE_STATUSES:
                row.status = WITHDRAWN
                counts["withdrawn"] += 1
    await db.flush()
    return counts


async def sync_from_watch(db: AsyncSession, project_id: UUID, watch: dict | None) -> dict[str, Any]:
    """見張りの結果から確かめを作り直す。見張り全体が落ちた時は何もしない（理由を返す）"""
    if not watch or watch.get("error"):
        return {"synced": False, "reason": "見張りを確かめられなかったので、確かめを作り直していません"}
    complete = not watch.get("failed_watches")
    counts = await sync_confirmations(db, project_id, WATCH_SOURCE_PREFIX, drafts_from_watch(watch),
                                      complete=complete)
    return {"synced": True, "complete": complete, **counts}


def contract_answer(row: Confirmation) -> ContractValue | None:
    """値の項目を持つ確かめの答えを、値の契約の状態「答え」にする（答えていない・値の項目が無い時は None）。

    単位は AI の案（proposal・ContractValue の JSON）の単位を使う。案が無い確かめは値の答えを持てない。
    """
    if row.status != ANSWERED or not row.value_key or not isinstance(row.answer, dict):
        return None
    unit = (row.proposal or {}).get("unit") if isinstance(row.proposal, dict) else None
    if not unit:
        return None
    extra = {name: row.proposal.get(name) for name in ("reference", "datum") if row.proposal.get(name)}
    return ContractValue(field=row.value_key, unit=unit, state="answer", value=row.answer.get("value"),
                         answered_by=str(row.answered_by) if row.answered_by else "unknown",
                         answered_at=row.answered_at.isoformat() if row.answered_at else None, **extra)


async def answer_confirmation(db: AsyncSession, project_id: UUID, confirmation_id: UUID, *, value: Any,
                              reason: str, basis_digest: str | None, user_id: UUID,
                              now: datetime | None = None) -> tuple[Confirmation, dict | None]:
    """確かめに答える。戻り値は（行・前の答え）。

    - 他の案件の確かめは見つからない扱い（LookupError）。
    - 取り下げた確かめ・画面が見ていた材料の指紋と今の指紋が違う確かめは ConfirmationChanged（開き直して答える）。
    - 選択肢がある確かめは選択肢の値だけ。値の項目を持つ確かめは値の契約の型と範囲を通る値だけ（ConfirmationRefused）。
    - value が None は答えを外す（未回答に戻す。記録は呼ぶ側が残す）。
    """
    row = (await db.execute(
        select(Confirmation).where(Confirmation.id == confirmation_id).where(Confirmation.project_id == project_id)
        .with_for_update()
    )).scalar_one_or_none()
    if row is None:
        raise LookupError("確かめが見つかりません")
    if row.status == WITHDRAWN:
        raise ConfirmationChanged("この確かめは今の部材と図面では出ていません。開き直してください")
    if (basis_digest or None) != (row.basis_digest or None):
        raise ConfirmationChanged("部材や図面が変わり、この確かめの中身が変わりました。開き直してから答えてください")
    before = row.answer
    if value is None:
        row.answer, row.answered_by, row.answered_at, row.status = None, None, None, OPEN
        await db.flush()
        return row, before
    if row.options:
        if value not in {option.get("value") for option in row.options if isinstance(option, dict)}:
            raise ConfirmationRefused("答えは選択肢の中から選んでください")
    elif row.value_key:
        unit = (row.proposal or {}).get("unit") if isinstance(row.proposal, dict) else None
        if not unit:
            raise ConfirmationRefused("この確かめは値の単位が分からないので、値で答えられません")
        try:
            ContractValue(field=row.value_key, unit=unit, state="answer", value=value,
                          answered_by=str(user_id), answered_at=(now or datetime.now(timezone.utc)).isoformat(),
                          reference=(row.proposal or {}).get("reference"), datum=(row.proposal or {}).get("datum"))
        except ValidationError as exc:
            raise ConfirmationRefused(f"値が使えません（{exc.errors()[0].get('msg')}）") from exc
    row.answer = {"value": value, "reason": reason.strip(), "basis_digest": row.basis_digest}
    row.answered_by = user_id
    row.answered_at = now or datetime.now(timezone.utc)
    row.status = ANSWERED
    await db.flush()
    return row, before


async def member_belongs(db: AsyncSession, project_id: UUID, member_id: UUID) -> bool:
    """部材がその案件の部材か（確かめを書く入口で確かめる。表をまたぐので DB の制約で縛れない）"""
    found = (await db.execute(
        select(Member.id).join(Floor, Floor.id == Member.floor_id)
        .where(Member.id == member_id).where(Floor.project_id == project_id)
    )).scalar_one_or_none()
    return found is not None


def row_json(row: Confirmation) -> dict[str, Any]:
    return {
        "id": str(row.id), "kind": row.kind, "source": row.source, "stage": row.stage,
        "member_id": str(row.member_id) if row.member_id else None, "value_key": row.value_key,
        "target_key": row.target_key, "fingerprint": row.fingerprint, "basis_digest": row.basis_digest,
        "question": row.question, "options": row.options or [], "evidence": row.evidence or [],
        "proposal": row.proposal, "status": row.status, "answer": row.answer,
        "answered_by": str(row.answered_by) if row.answered_by else None,
        "answered_at": row.answered_at.isoformat() if row.answered_at else None,
    }


async def listing(db: AsyncSession, project_id: UUID, *, include_withdrawn: bool = False) -> dict[str, Any]:
    """確かめを質問の一覧の段ごとに並べる（段の無い確かめは最後の「段の決まらない確かめ」へ）。

    並びは 聞き直す → 未回答 → 答えた（→ 取り下げ）、同じ状態の中は作った順。数は状態ごと・種類ごと。
    """
    rows = (await db.execute(
        select(Confirmation).where(Confirmation.project_id == project_id)
        .order_by(Confirmation.created_at, Confirmation.id)
    )).scalars().all()
    totals = {status: 0 for status in (OPEN, ANSWERED, STALE, WITHDRAWN)}
    kinds = {kind: 0 for kind in CONFIRMATION_KINDS}
    order = {STALE: 0, OPEN: 1, ANSWERED: 2, WITHDRAWN: 3}
    stages: dict[int | None, list[dict]] = {}
    for row in rows:
        totals[row.status] = totals.get(row.status, 0) + 1
        if row.status != WITHDRAWN:
            kinds[row.kind] = kinds.get(row.kind, 0) + 1
        if row.status == WITHDRAWN and not include_withdrawn:
            continue
        stages.setdefault(row.stage, []).append(row_json(row))
    out = []
    for stage in sorted(stages, key=lambda s: (s is None, s or 0)):
        items = sorted(stages[stage], key=lambda item: order.get(item["status"], 9))
        out.append({"stage": stage, "title": STAGE_TITLES.get(stage) or NO_STAGE_TITLE, "items": items})
    return {"stages": out, "totals": totals, "kinds": kinds}


async def drawing_queries(db: AsyncSession, project_id: UUID) -> list[dict[str, Any]]:
    """図面の質疑の一覧（取り下げを除く・根拠つき）。帳票に出す元。外へは送らない（送るのは人）"""
    rows = (await db.execute(
        select(Confirmation).where(Confirmation.project_id == project_id)
        .where(Confirmation.kind == "drawing_query").where(Confirmation.status != WITHDRAWN)
        .order_by(Confirmation.stage.nulls_last(), Confirmation.created_at, Confirmation.id)
    )).scalars().all()
    return [row_json(row) for row in rows]
