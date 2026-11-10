"""Page-by-page drawing review, independent of AI classification and quantities."""

import hashlib
import json
import re
from collections import Counter, defaultdict

from sqlalchemy import select

from src.db.models import Drawing, Floor, Member, Project

PAGE_STATUSES = {"pending", "reviewed", "excluded", "failed"}
TERMINAL_PAGE_STATUSES = {"reviewed", "excluded"}


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str, separators=(",", ":")).encode()
    ).hexdigest()


def validate_page_reviews(coverage, entries, *, checked, note):
    """Validate a complete inventory, including intentionally unfinished pages."""
    expected = {(row["drawing_id"], row["page"]): row for row in coverage["pages"]}
    seen = set()
    result = []
    for entry in entries:
        drawing_id, page = str(entry.get("drawing_id", "")), entry.get("page")
        if isinstance(page, bool) or not isinstance(page, int):
            raise ValueError("頁番号は正の整数で指定してください")
        key = (drawing_id, page)
        if key not in expected or key in seen:
            raise ValueError(
                "図面・頁の重複、範囲外、別案件の指定があります。全頁を再取得してください"
            )
        seen.add(key)
        status = entry.get("status")
        reason = entry.get("note")
        if status not in PAGE_STATUSES or not isinstance(reason, str) or len(reason) > 2000:
            raise ValueError("頁ごとの状態と2000文字以内の根拠を指定してください")
        reason = reason.strip()
        if status != "pending" and not reason:
            raise ValueError("確認済み・対象外・処理失敗の頁には根拠または理由が必要です")
        if status == "excluded" and expected[key]["member_count"]:
            raise ValueError(
                "部材が紐付く頁は対象外にできません。部材の出典と計上範囲を確認してください"
            )
        result.append({"drawing_id": drawing_id, "page": page, "status": status, "note": reason})
    if seen != set(expected):
        raise ValueError(
            "全頁について状態と根拠を指定してください。一括チェックだけでは確認できません"
        )
    if checked:
        if coverage.get("inventory_issues"):
            raise ValueError(
                "図面の頁数・内容指紋・部材の出典が未確定です。資料を確認してから全体照合してください"
            )
        if any(row["status"] not in TERMINAL_PAGE_STATUSES for row in result):
            raise ValueError("未確認・処理失敗の頁が残っています。途中保存してください")
        if not isinstance(note, str) or not note.strip():
            raise ValueError("全体照合には拾い漏れ・再掲・対象範囲の確認根拠が必要です")
    return sorted(result, key=lambda row: (row["drawing_id"], row["page"]))


def build_drawing_coverage(project, drawings, members):
    drawings = sorted(drawings, key=lambda d: str(d.id))
    members = sorted(members, key=lambda m: str(m.id))
    counts = Counter((str(m.source_drawing_id), m.source_page) for m in members if not m.is_deleted)
    groups = defaultdict(list)
    for m in members:
        if not m.is_deleted:
            key = (str(m.floor_id), m.type, m.pos_x, m.pos_y, m.pos_z, m.width, m.depth, m.height)
            groups[key].append(str(m.id))
    duplicates = [ids for ids in groups.values() if len(ids) > 1]
    pages = []
    unknown_counts = 0
    unknown_hashes = 0
    for drawing in drawings:
        count = drawing.page_count
        valid_count = isinstance(count, int) and not isinstance(count, bool) and count > 0
        unknown_counts += not valid_count
        content_hash = getattr(drawing, "content_sha256", None)
        unknown_hashes += (
            not isinstance(content_hash, str)
            or re.fullmatch(r"[0-9a-fA-F]{64}", content_hash) is None
        )
        roles = getattr(drawing, "page_roles", None)
        roles = roles if isinstance(roles, list) else []
        by_page = {
            r["page"]: r
            for r in roles
            if isinstance(r, dict)
            and isinstance(r.get("page"), int)
            and not isinstance(r["page"], bool)
        }
        for number in range(1, count + 1 if valid_count else 1):
            role = by_page.get(number, {})
            failed = role.get("ok") is False
            pages.append(
                {
                    "drawing_id": str(drawing.id),
                    "filename": drawing.filename,
                    "page": number,
                    "member_count": counts[(str(drawing.id), number)],
                    "content_sha256": content_hash,
                    "classification_role": role.get("role"),
                    "classification_failed": failed,
                    "status": "failed" if failed else "pending",
                    "note": str(role.get("error") or "頁の分類に失敗しました") if failed else "",
                }
            )
    valid_pages = {(row["drawing_id"], row["page"]) for row in pages}

    def invalid_source(member):
        if member.is_deleted:
            return False
        source_id, page = member.source_drawing_id, member.source_page
        if source_id:
            return (
                not isinstance(page, int)
                or isinstance(page, bool)
                or (str(source_id), page) not in valid_pages
            )
        return (
            page is not None
            or member.source_bbox is not None
            or bool(getattr(member, "ai_extracted", None))
        )

    invalid_source_count = sum(invalid_source(member) for member in members)
    inventory_issues = []
    if invalid_source_count:
        inventory_issues.append(f"出典図面・頁が不明または範囲外の部材 {invalid_source_count}件")
    if unknown_counts:
        inventory_issues.append(f"頁数が未確定の図面 {unknown_counts}件")
    if unknown_hashes:
        inventory_issues.append(f"内容指紋が未記録または不正な図面 {unknown_hashes}件")
    fields = (
        "id",
        "floor_id",
        "type",
        "name",
        "source_drawing_id",
        "source_page",
        "source_bbox",
        "pos_x",
        "pos_y",
        "pos_z",
        "width",
        "depth",
        "height",
        "is_deleted",
    )
    snapshot = {
        "version": 2,
        "quantity_basis": getattr(project, "quantity_basis", None),
        "drawings": [
            (str(d.id), d.content_sha256, d.page_count, getattr(d, "page_roles", None))
            for d in drawings
        ],
        "members": [
            {
                **{key: getattr(m, key) for key in fields},
                "ai_source_present": bool(getattr(m, "ai_extracted", None)),
            }
            for m in members
        ],
    }
    source_fingerprint = _digest(snapshot)
    settings = project.settings if isinstance(project.settings, dict) else {}
    saved = settings.get("drawing_coverage_review")
    saved = saved if isinstance(saved, dict) else {}
    if not drawings and (saved or invalid_source_count):
        inventory_issues.append(
            "確認履歴または部材の出典が残っていますが、照合対象の図面がありません"
        )
    current = saved.get("version") == 2 and saved.get("source_fingerprint") == source_fingerprint
    review_state = (
        "current"
        if current
        else "stale"
        if saved.get("version") == 2
        else "legacy"
        if saved
        else "none"
    )
    valid_record = False
    if current:
        try:
            entries = saved.get("pages")
            if not isinstance(entries, list) or any(not isinstance(row, dict) for row in entries):
                raise ValueError("保存された頁確認の形式が不正です")
            normalized = validate_page_reviews(
                {"pages": pages, "inventory_issues": inventory_issues},
                entries,
                checked=saved.get("checked") is True,
                note=saved.get("note"),
            )
            saved_pages = {(row["drawing_id"], row["page"]): row for row in normalized}
            for row in pages:
                entry = saved_pages[(row["drawing_id"], row["page"])]
                row.update(status=entry["status"], note=entry["note"])
            valid_record = True
        except (ValueError, TypeError, KeyError):
            valid_record = False
    states = Counter(row["status"] for row in pages)
    summary = {
        "total_page_count": len(pages),
        "reviewed_page_count": states["reviewed"],
        "excluded_page_count": states["excluded"],
        "pending_page_count": states["pending"],
        "failed_page_count": states["failed"],
        "unresolved_page_count": states["pending"] + states["failed"],
    }
    required = bool(drawings or saved or invalid_source_count)
    confirmed = not required or (
        current
        and valid_record
        and saved.get("checked") is True
        and not inventory_issues
        and not summary["unresolved_page_count"]
    )
    issues = list(inventory_issues)
    if required and not confirmed:
        if review_state == "legacy":
            issues.append(
                "旧方式の全体確認は保存されていますが、頁ごとの再確認が必要です（承認記録・数量は変更していません）"
            )
        elif review_state == "stale":
            issues.append("図面・分類・部材が変更されたため頁ごとの再確認が必要です")
        elif current and not valid_record:
            issues.append("保存された頁確認が不正です。全頁を再確認してください")
        if states["pending"]:
            issues.append(f"図面未確認 {states['pending']}頁")
        if states["failed"]:
            issues.append(f"図面処理失敗 {states['failed']}頁")
        if not summary["unresolved_page_count"] and not inventory_issues:
            issues.append("拾い漏れ・再掲・対象範囲の全体照合が未完了です")
    return {
        "version": 2,
        "source_fingerprint": source_fingerprint,
        # Include the prior review to reject lost updates by concurrent reviewers.
        "fingerprint": _digest({"source": source_fingerprint, "review": saved}),
        "required": required,
        "is_confirmed": confirmed,
        "review_state": review_state,
        "pages": pages,
        "summary": summary,
        "issues": issues,
        "inventory_issues": inventory_issues,
        "possible_duplicates": duplicates,
        "unassigned_count": sum(
            not m.is_deleted and (not m.source_drawing_id or invalid_source(m)) for m in members
        ),
        "invalid_source_count": invalid_source_count,
        "review": saved or None,
    }


def apply_coverage_completion(completion, coverage):
    """Retain a safe member subtotal, without pretending the whole drawing is done."""
    if not coverage or not coverage["required"]:
        return completion
    status = {
        "status": "complete" if coverage["is_confirmed"] else "partial",
        "review_state": coverage["review_state"],
        **coverage["summary"],
        "issues": coverage["issues"],
    }
    result = {**completion, "drawing_coverage": status}
    if not coverage["is_confirmed"]:
        result["status"] = "partial"
    return result


async def project_drawing_coverage(db, project):
    drawings = (
        (
            await db.execute(
                select(Drawing)
                .where(Drawing.project_id == project.id)
                .order_by(Drawing.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    members = (
        (
            await db.execute(
                select(Member)
                .join(Floor)
                .where(Floor.project_id == project.id)
                .order_by(Member.id)
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    return build_drawing_coverage(project, drawings, members)


async def apply_project_coverage(db, project_id, completion):
    """Caller has already checked project access. Reads only; never upgrades old reviews."""
    project = (
        await db.execute(
            select(Project)
            .where(Project.id == project_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if project is None:
        return completion
    coverage = await project_drawing_coverage(db, project)
    return apply_coverage_completion(completion, coverage)
