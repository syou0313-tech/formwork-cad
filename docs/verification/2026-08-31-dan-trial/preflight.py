#!/usr/bin/env python3
"""Read-only preflight for the Dan trial handover and observation loop.

The script does not log in, call an AI provider, change database rows, or reveal an API
key/account address.  It writes only this redacted readiness report.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlparse


PASS = "PASS"
WARN = "WARN"
BLOCKER = "BLOCKER"
NOT_RUN = "NOT_RUN"
VALID_TRIAL_ROLES = {"owner", "admin", "member"}
AI_PROVIDERS = {"anthropic", "gemini"}
AI_EXPIRY_STATES = {"not_applicable", "not_set", "valid", "expired", "invalid"}

# Keep secret values inside the existing settings loader. Do not decrypt organization
# settings, print masked key fragments, or instantiate a provider client.
AI_RUNTIME_PROBE = """
import json
from datetime import datetime, timezone
from src.config import settings

provider = settings.AI_PROVIDER
if provider not in {"anthropic", "gemini"}:
    print(json.dumps({"provider": "unsupported"}))
else:
    present = bool(getattr(settings, provider.upper() + "_API_KEY"))
    state = "not_applicable"
    if provider == "anthropic":
        expiry_text = settings.ANTHROPIC_API_KEY_EXPIRES_AT
        state = "not_set"
        if expiry_text:
            try:
                expiry = datetime.fromisoformat(expiry_text)
                if expiry.tzinfo is None:
                    raise ValueError("Timezone required")
                state = "expired" if datetime.now(timezone.utc) >= expiry else "valid"
            except (TypeError, ValueError):
                state = "invalid"
    print(json.dumps({"provider": provider, "environment_key_present": present,
                      "environment_expiry_state": state}))
"""


@dataclass(frozen=True, slots=True)
class CommandResult:
    returncode: int
    stdout: str


def _run(command: Sequence[str], *, timeout: int = 60) -> CommandResult:
    try:
        completed = subprocess.run(
            list(command),
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return CommandResult(returncode=127, stdout="")
    return CommandResult(returncode=completed.returncode, stdout=completed.stdout)


def _check(check_id: str, status: str, summary: str, **facts: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"id": check_id, "status": status, "summary": summary}
    if facts:
        result["facts"] = facts
    return result


def _compose_services(compose: list[str]) -> dict[str, Any]:
    result = _run([*compose, "ps", "--format", "json"])
    if result.returncode != 0:
        return _check("compose_services", BLOCKER, "Composeサービス状態を取得できません")
    try:
        stripped = result.stdout.strip()
        parsed = json.loads(stripped)
        rows = parsed if isinstance(parsed, list) else [parsed]
    except json.JSONDecodeError:
        try:
            rows = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        except json.JSONDecodeError:
            return _check("compose_services", BLOCKER, "Compose状態の出力を解析できません")

    expected = {"db", "redis", "backend", "celery-worker", "frontend", "ngrok"}
    by_service = {
        str(row.get("Service")): row
        for row in rows
        if isinstance(row, dict) and row.get("Service")
    }
    missing = sorted(expected - set(by_service))
    unhealthy: list[str] = []
    health_required = {"db", "redis", "backend"}
    for service in sorted(expected & set(by_service)):
        row = by_service[service]
        state = str(row.get("State") or "").lower()
        health = str(row.get("Health") or "").lower()
        if (
            state != "running"
            or (service in health_required and health != "healthy")
            or (health and health != "healthy")
        ):
            unhealthy.append(service)
    if missing or unhealthy:
        return _check(
            "compose_services",
            BLOCKER,
            "必要サービスが稼働・healthy条件を満たしていません",
            missing_services=missing,
            unhealthy_services=unhealthy,
        )
    return _check(
        "compose_services",
        PASS,
        "必要な6サービスは稼働し、healthcheck対象はhealthyです",
        service_count=len(expected),
    )


def _local_backend_health() -> dict[str, Any]:
    try:
        with urllib.request.urlopen(
            "http://127.0.0.1:8800/api/health", timeout=10
        ) as response:
            status = response.status
    except (urllib.error.URLError, TimeoutError, OSError):
        return _check("backend_health", BLOCKER, "ローカルbackend healthへ接続できません")
    if status != 200:
        return _check(
            "backend_health", BLOCKER, "ローカルbackend healthが200ではありません"
        )
    return _check("backend_health", PASS, "ローカルbackend healthはHTTP 200です")


def _celery_ping(compose: list[str]) -> dict[str, Any]:
    result = _run(
        [
            *compose,
            "exec",
            "-T",
            "celery-worker",
            "celery",
            "-A",
            "src.celery_app:celery_app",
            "inspect",
            "ping",
            "--timeout=10",
        ],
        timeout=25,
    )
    if result.returncode != 0 or "pong" not in result.stdout.lower():
        return _check("celery_ping", BLOCKER, "Celery workerからpongを確認できません")
    return _check("celery_ping", PASS, "Celery workerのpongを確認しました")


def _alembic_head(compose: list[str]) -> dict[str, Any]:
    result = _run([*compose, "exec", "-T", "backend", "alembic", "current"], timeout=30)
    if result.returncode != 0 or "(head)" not in result.stdout:
        return _check("alembic_head", BLOCKER, "適用migrationがAlembic headではありません")
    return _check("alembic_head", PASS, "適用migrationはAlembic headです")


def _ai_runtime(compose: list[str], service: str) -> dict[str, Any] | None:
    result = _run(
        [*compose, "exec", "-T", "-e", "PYTHONDONTWRITEBYTECODE=1",
         service, "python", "-c", AI_RUNTIME_PROBE],
        timeout=30,
    )
    try:
        facts = json.loads(result.stdout) if result.returncode == 0 else None
    except json.JSONDecodeError:
        return None
    if not isinstance(facts, dict):
        return None
    provider = facts.get("provider")
    present = facts.get("environment_key_present")
    expiry = facts.get("environment_expiry_state")
    if (
        not isinstance(provider, str) or provider not in AI_PROVIDERS
        or type(present) is not bool
        or not isinstance(expiry, str) or expiry not in AI_EXPIRY_STATES
        or (provider == "gemini" and expiry != "not_applicable")
        or (provider == "anthropic" and expiry == "not_applicable")
    ):
        return None
    # Never copy arbitrary subprocess output into the report.
    return {
        "provider": provider,
        "environment_key_present": present,
        "environment_expiry_state": expiry,
    }


def _ai_configuration(
    compose: list[str], provider_key_counts: dict[str, int], *, account_ok: bool
) -> dict[str, Any]:
    if not account_ok:
        return _check("ai_configuration", BLOCKER, "有効な試用アカウント・組織を特定できません")
    environments = {
        service: _ai_runtime(compose, service)
        for service in ("backend", "celery-worker")
    }
    if any(value is None for value in environments.values()):
        return _check("ai_configuration", BLOCKER, "backend/workerのAI設定を安全に確認できません")
    providers = {value["provider"] for value in environments.values() if value is not None}
    if len(providers) != 1:
        return _check("ai_configuration", BLOCKER, "backendとworkerのAI提供元が一致しません")
    provider = providers.pop()
    count = provider_key_counts.get(provider)
    if type(count) is not int or count < 0 or count > 1:
        return _check("ai_configuration", BLOCKER, "選択中のAI提供元の組織設定件数が不正・曖昧です")
    facts = {"provider": provider, "environments": environments,
             "organization_encrypted_setting_present": count == 1,
             "observation_scope": "fresh_settings_load_in_containers"}
    if count == 1:
        return _check(
            "ai_configuration", WARN,
            "選択中のAI提供元の組織設定があります。復号は行わないため、組織キーの使用可否と環境へのfallbackは未確認です",
            source="organization_unverified", **facts,
        )
    if any(not value["environment_key_present"] for value in environments.values() if value is not None):
        return _check(
            "ai_configuration", BLOCKER,
            "組織設定がなく、backend/workerの環境設定の少なくとも一方にAIキーがありません",
            source="environment", **facts,
        )
    expiry_states = {value["environment_expiry_state"] for value in environments.values() if value is not None}
    if expiry_states & {"expired", "invalid"}:
        return _check(
            "ai_configuration", BLOCKER,
            "環境のAnthropicキーの期限が切れているか、期限形式が不正です",
            source="environment", **facts,
        )
    if "not_set" in expiry_states:
        return _check(
            "ai_configuration", WARN,
            "両コンテナに環境のAnthropic設定がありますが、有効期限は未設定です。接続は未確認です",
            source="environment", **facts,
        )
    return _check(
        "ai_configuration", PASS,
        "選択中のAI提供元の環境設定は両コンテナにあり、設定上の期限条件を満たします（接続・稼働プロセスの保持値は未確認）",
        source="environment", **facts,
    )


def _organization_facts(
    compose: list[str], account_email_sha256: str | None
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    if not account_email_sha256:
        missing = _check(
            "trial_account",
            BLOCKER,
            "対象アカウントのSHA-256指定が無く、一意性・状態・roleを確認できません",
        )
        return (
            missing,
            _check("ai_configuration", BLOCKER, "対象組織を特定できません"),
            _check("unit_prices", WARN, "対象組織の単価を確認できません"),
            _check("money_handover", BLOCKER, "金額を含む試用の準備を確認できません"),
        )
    if not re.fullmatch(r"[0-9a-f]{64}", account_email_sha256):
        invalid = _check("trial_account", BLOCKER, "アカウントSHA-256の形式が不正です")
        return (
            invalid,
            _check("ai_configuration", BLOCKER, "対象組織を特定できません"),
            _check("unit_prices", WARN, "対象組織の単価を確認できません"),
            _check("money_handover", BLOCKER, "金額を含む試用の準備を確認できません"),
        )

    sql = f"""
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH target AS (
  SELECT u.organization_id, u.is_active, lower(u.role) AS role,
         o.is_active AS organization_active
  FROM users AS u
  JOIN organizations AS o ON o.id = u.organization_id
  WHERE encode(sha256(convert_to(lower(u.email), 'UTF8')), 'hex') =
        '{account_email_sha256}'
)
SELECT json_build_object(
  'account_count', (SELECT count(*) FROM target),
  'account_active', COALESCE((SELECT bool_and(is_active) FROM target), false),
  'roles', COALESCE((SELECT json_agg(DISTINCT role ORDER BY role) FROM target), '[]'::json),
  'organization_active', COALESCE((SELECT bool_and(organization_active) FROM target), false),
  'gemini_key_count', (
    SELECT count(*) FROM organization_settings AS s
    WHERE s.organization_id IN (SELECT organization_id FROM target)
      AND s.key = 'gemini_api_key'
      AND NULLIF(btrim(s.value_encrypted), '') IS NOT NULL
  ),
  'anthropic_key_count', (
    SELECT count(*) FROM organization_settings AS s
    WHERE s.organization_id IN (SELECT organization_id FROM target)
      AND s.key = 'anthropic_api_key'
      AND NULLIF(btrim(s.value_encrypted), '') IS NOT NULL
  ),
  'unit_price_count', (
    SELECT count(*) FROM unit_prices AS up
    WHERE up.organization_id IN (SELECT organization_id FROM target)
  ),
  'positive_price_count', (
    SELECT count(*) FROM unit_prices AS up
    WHERE up.organization_id IN (SELECT organization_id FROM target)
      AND up.price > 0
  )
);
COMMIT;
"""
    command = [
        *compose,
        "exec",
        "-T",
        "db",
        "psql",
        "-U",
        "postgres",
        "-d",
        "formwork_dev",
        "-X",
        "-qAt",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        sql,
    ]
    result = _run(command, timeout=30)
    try:
        facts = json.loads(result.stdout.strip()) if result.returncode == 0 else None
    except json.JSONDecodeError:
        facts = None
    if not isinstance(facts, dict):
        unavailable = _check("trial_account", BLOCKER, "対象アカウント状態を取得できません")
        return (
            unavailable,
            _check("ai_configuration", BLOCKER, "組織設定を確認できません"),
            _check("unit_prices", WARN, "単価設定を確認できません"),
            _check("money_handover", BLOCKER, "金額を含む試用の準備を確認できません"),
        )

    roles = [str(role) for role in facts.get("roles") or []]
    account_ok = (
        facts.get("account_count") == 1
        and facts.get("account_active") is True
        and facts.get("organization_active") is True
        and len(roles) == 1
        and roles[0] in VALID_TRIAL_ROLES
    )
    account = _check(
        "trial_account",
        PASS if account_ok else BLOCKER,
        (
            "対象アカウントは一意・有効で、試用操作可能なroleです"
            if account_ok
            else "対象アカウントの一意性・有効状態・roleが試用条件を満たしません"
        ),
        account_count=int(facts.get("account_count") or 0),
        account_active=bool(facts.get("account_active")),
        organization_active=bool(facts.get("organization_active")),
        roles=roles,
    )

    ai_configuration = _ai_configuration(
        compose,
        {provider: facts.get(f"{provider}_key_count") for provider in AI_PROVIDERS},
        account_ok=account_ok,
    )

    price_count = int(facts.get("unit_price_count") or 0)
    positive_count = int(facts.get("positive_price_count") or 0)
    prices = _check(
        "unit_prices",
        PASS if positive_count > 0 else WARN,
        (
            "正の単価があります。ただし全項目の網羅性はこのcheckでは保証しません"
            if positive_count > 0
            else "正の単価がありません。数量だけの試用として扱ってください"
        ),
        unit_price_row_count=price_count,
        positive_price_count=positive_count,
    )
    money = _check(
        "money_handover",
        WARN if positive_count > 0 else BLOCKER,
        (
            "正の単価はありますが、金額配布前に対象項目の網羅性を人が確認してください"
            if positive_count > 0
            else "金額を約束する試用・配布は不可です。数量確認に限定してください"
        ),
    )
    return account, ai_configuration, prices, money


def _pdf_info(path: Path) -> dict[str, str] | None:
    result = _run(["pdfinfo", str(path)], timeout=20)
    if result.returncode != 0:
        return None
    info: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            info[key.strip()] = value.strip()
    return info


def _pdf_text(path: Path) -> str | None:
    result = _run(["pdftotext", str(path), "-"], timeout=20)
    return result.stdout if result.returncode == 0 else None


def _customer_pdfs(repo_root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    material_dir = repo_root / "docs/customer-materials"
    renderer = material_dir / "render_pdf.py"
    specs = {
        "trial-guide": {
            "pages": 1,
            "markers": ["JWW", "PDF", "DXF", "自動分割", "下書き", "配布前の記入必須"],
        },
        "operation-manual": {
            "pages": None,
            "markers": ["タイル n/N", "第4版", "大判JWWでも下書き"],
        },
    }
    facts: dict[str, Any] = {}
    failures: list[str] = []
    trial_text = ""
    trial_html = ""
    for stem, spec in specs.items():
        html = material_dir / f"{stem}.html"
        pdf = material_dir / f"{stem}.pdf"
        if not html.is_file() or not pdf.is_file() or not renderer.is_file():
            failures.append(stem)
            continue
        info = _pdf_info(pdf)
        text = _pdf_text(pdf)
        if info is None or text is None:
            failures.append(stem)
            continue
        try:
            pages = int(info.get("Pages", "0"))
            size_bytes = pdf.stat().st_size
            fresh = pdf.stat().st_mtime_ns >= max(
                html.stat().st_mtime_ns, renderer.stat().st_mtime_ns
            )
        except (ValueError, OSError):
            failures.append(stem)
            continue
        markers_present = all(marker in text for marker in spec["markers"])
        page_ok = pages == spec["pages"] if spec["pages"] is not None else pages >= 1
        a4 = "A4" in info.get("Page size", "")
        if not (page_ok and a4 and size_bytes > 0 and fresh and markers_present):
            failures.append(stem)
        facts[stem] = {
            "pages": pages,
            "a4": a4,
            "size_bytes": size_bytes,
            "fresh": fresh,
            "required_text_present": markers_present,
        }
        if stem == "trial-guide":
            trial_text = text
            trial_html = html.read_text(encoding="utf-8")

    pdf_check = _check(
        "customer_pdfs",
        PASS if not failures else BLOCKER,
        (
            "試用ガイドと操作マニュアルのPDFはA4・本文・鮮度条件を満たします"
            if not failures
            else "顧客向けPDFがページ・A4・本文・鮮度条件を満たしません"
        ),
        documents=facts,
        failed_documents=failures,
    )
    template_open = (
        "＿＿" in trial_html
        or "＿＿" in trial_text
    )
    template = _check(
        "trial_guide_contact_and_url",
        BLOCKER if template_open else PASS,
        (
            "担当・連絡先・配布URLがテンプレートのままです。実値を確認してPDFを再生成してください"
            if template_open
            else "試用ガイドの担当・連絡先・配布URLに未記入テンプレートはありません"
        ),
    )
    return pdf_check, template


def _focused_tests(compose: list[str], enabled: bool) -> dict[str, Any]:
    if not enabled:
        return _check("focused_tests", NOT_RUN, "--run-focused-tests未指定のため実行していません")
    tests = [
        "tests/test_image_tiling_service.py",
        "tests/test_ai_vision_tiled.py",
        "tests/test_tiled_extraction_service.py",
        "tests/test_import_pipeline_tiled.py",
        "tests/test_jww_preprocess.py",
        "tests/test_drawing_preprocess.py",
        "tests/test_import_batch_pages.py",
        "tests/test_calculation_task_lifecycle.py",
    ]
    result = _run(
        [
            *compose,
            "exec",
            "-T",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "backend",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            *tests,
        ],
        timeout=900,
    )
    match = re.search(r"(\d+) passed", result.stdout)
    passed_count = int(match.group(1)) if match else None
    if result.returncode != 0 or passed_count is None:
        return _check("focused_tests", BLOCKER, "大判JWW集中テストが合格しませんでした")
    return _check(
        "focused_tests", PASS, "大判JWW集中テストが合格しました", passed_count=passed_count
    )


def _tiled_verifier(repo_root: Path, enabled: bool) -> dict[str, Any]:
    if not enabled:
        return _check("tiled_merge_verifier", NOT_RUN, "--run-verifier未指定のため実行していません")
    script = (
        "/workspace/docs/verification/2026-08-26-jww-manual-validation/"
        "verify_tiled_merge.py"
    )
    result = _run(
        [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "python",
            "-e",
            "PYTHONPATH=/workspace/backend",
            "-v",
            f"{repo_root}:/workspace:ro",
            "formwork-cad-backend:latest",
            script,
            "--output",
            "/tmp/tiled-merge-result.json",
        ],
        timeout=120,
    )
    if result.returncode != 0 or "passed=True raw=442 merged=364" not in result.stdout:
        return _check("tiled_merge_verifier", BLOCKER, "固定364部材のタイル統合検証が合格しませんでした")
    return _check(
        "tiled_merge_verifier",
        PASS,
        "固定正解の座標投影・重複統合は442観測から364部材へ一致しました",
        raw_observation_count=442,
        merged_member_count=364,
        duplicate_count=78,
    )


def _public_url(public_url: str | None) -> dict[str, Any]:
    if not public_url:
        return _check(
            "public_url",
            NOT_RUN,
            "--public-url未指定のため外部URLを確認していません（URL値は結果へ保存しません）",
        )
    parsed = urlparse(public_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return _check("public_url", BLOCKER, "明示指定された外部URLの形式が不正です")
    try:
        request = urllib.request.Request(public_url, method="GET")
        with urllib.request.urlopen(request, timeout=20) as response:
            status = response.status
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return _check("public_url", BLOCKER, "明示指定された外部URLへ接続できません")
    if status != 200:
        return _check("public_url", BLOCKER, "明示指定された外部URLがHTTP 200ではありません")
    return _check("public_url", PASS, "明示指定された外部URLはHTTP 200です")


def _manual_not_run() -> list[dict[str, Any]]:
    return [
        _check("live_ai", NOT_RUN, "外部AI提供元への呼び出しは行っていません"),
        _check(
            "authenticated_browser_smoke",
            NOT_RUN,
            "last_login等を変えるため認証ブラウザsmokeは行っていません",
        ),
        _check(
            "actual_device_excel_save",
            NOT_RUN,
            "実端末でのExcel保存・開封は本人確認が必要です",
        ),
        _check(
            "large_jww_live_ai_accuracy",
            NOT_RUN,
            "機密JWWを使うlive AI精度検証は行っていません",
        ),
    ]


def _build_result(args: argparse.Namespace, repo_root: Path) -> dict[str, Any]:
    compose = ["docker", "compose", "-f", str(repo_root / "docker-compose.dev.yml")]
    checks: list[dict[str, Any]] = [
        _compose_services(compose),
        _local_backend_health(),
        _celery_ping(compose),
        _alembic_head(compose),
    ]
    checks.extend(_organization_facts(compose, args.account_email_sha256))
    checks.extend(_customer_pdfs(repo_root))
    checks.append(_focused_tests(compose, args.run_focused_tests))
    checks.append(_tiled_verifier(repo_root, args.run_verifier))
    checks.append(_public_url(args.public_url))
    checks.extend(_manual_not_run())

    counts = _count_statuses(checks)
    if counts[BLOCKER] > 0:
        overall = "BLOCKED"
    elif counts[WARN] > 0 or counts[NOT_RUN] > 0:
        overall = "READY_WITH_WARNINGS"
    else:
        overall = "READY"
    return {
        "schema_version": 2,
        "read_only_scope": (
            "no login, no AI call, no database mutation, no organization key decryption; external URL only when explicitly supplied"
        ),
        "redaction": "no email, account UUID, organization UUID, URL, API key, or encrypted value",
        "overall_status": overall,
        "summary": {status: counts[status] for status in (PASS, WARN, BLOCKER, NOT_RUN)},
        "checks": checks,
    }


def _count_statuses(checks: Sequence[dict[str, Any]]) -> dict[str, int]:
    counts = {PASS: 0, WARN: 0, BLOCKER: 0, NOT_RUN: 0}
    for check in checks:
        status = str(check.get("status"))
        if status in counts:
            counts[status] += 1
    return counts


def main(argv: Sequence[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--account-email-sha256",
        help="lower-case account email SHA-256; the email itself is never output",
    )
    parser.add_argument(
        "--public-url",
        help="optional URL to probe; its value is not stored in the result",
    )
    parser.add_argument("--run-focused-tests", action="store_true")
    parser.add_argument("--run-verifier", action="store_true")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parent / "preflight-latest.json",
    )
    args = parser.parse_args(argv)
    result = _build_result(args, repo_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    summary = result["summary"]
    print(
        f"preflight={result['overall_status']} pass={summary[PASS]} warn={summary[WARN]} "
        f"blocker={summary[BLOCKER]} not_run={summary[NOT_RUN]}"
    )
    return 0 if result["overall_status"] in {"READY", "READY_WITH_WARNINGS"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
