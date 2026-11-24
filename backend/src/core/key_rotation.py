"""保存済みの組織設定を暗号化し直す、停止保守用の道具。

鍵と接続先は ROTATION_* 環境変数のみ。アプリの .env は読まない。
予行が既定。全行の検査→交換→読み直しを1取引で行い、成功時だけ確定する。
途中終了は巻き戻る。確定後の再実行でも、交換済みの行は書き換えない。
"""
import argparse
import hashlib
import hmac
import json
import os

from cryptography.fernet import InvalidToken
import psycopg2

from src.core.secret_cipher import encryption_key_problem, fernet_from_secret


class RotationError(Exception):
    """値を含まない固定の識別子と件数だけを外へ出す。"""

    def __init__(self, code: str, **counts: int):
        super().__init__(code)
        self.code = code
        self.counts = counts


def rotate(connection, old_key: str, new_key: str, *, apply: bool = False,
           expected_count: int | None = None, rollback: bool = False) -> dict:
    """全組織を対象にする。呼出元は専用の、未使用の接続を渡す。"""
    if not old_key.strip() or encryption_key_problem(new_key):
        raise RotationError("invalid_key")
    if hmac.compare_digest(old_key.encode(), new_key.encode()):
        raise RotationError("same_keys")
    if apply and expected_count is None:
        raise RotationError("expected_count_required")
    if expected_count is not None and expected_count < 0:
        raise RotationError("invalid_arguments")

    source, target = (new_key, old_key) if rollback else (old_key, new_key)
    source_cipher, target_cipher = fernet_from_secret(source), fernet_from_secret(target)
    with connection:
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL search_path = public")
            cursor.execute("SET LOCAL lock_timeout = '5s'")
            cursor.execute("SET LOCAL statement_timeout = '60s'")
            # 行の追加も止める。行ロックだけでは件数の照合中に追加され得る。
            # 予行も同じ一貫した一覧を使う（データの書込みはしない）。
            cursor.execute("LOCK TABLE organization_settings IN EXCLUSIVE MODE")
            cursor.execute("SELECT organization_id, key, value_encrypted "
                           "FROM organization_settings ORDER BY organization_id, key")
            rows = cursor.fetchall()
            total = len(rows)
            if expected_count is not None and total != expected_count:
                raise RotationError("count_mismatch", total=total, expected=expected_count)

            changes, fingerprints = [], {}
            target_count = invalid = 0
            for organization_id, key, encrypted in rows:
                try:
                    token = encrypted.encode("utf-8")
                    try:
                        plaintext = target_cipher.decrypt(token)
                        already_rotated = True
                    except InvalidToken:
                        plaintext = source_cipher.decrypt(token)
                        already_rotated = False
                    plaintext.decode("utf-8")  # 製品が文字列として読めることも確かめる
                except (InvalidToken, ValueError, UnicodeError, AttributeError):
                    invalid += 1
                    continue
                fingerprints[(organization_id, key)] = hashlib.sha256(plaintext).digest()
                if already_rotated:
                    target_count += 1
                else:
                    replacement = target_cipher.encrypt(plaintext).decode("utf-8")
                    changes.append((replacement, organization_id, key, encrypted))
            if invalid:
                raise RotationError("unreadable_rows", total=total, invalid=invalid)

            if apply:
                for parameters in changes:
                    cursor.execute(
                        "UPDATE organization_settings SET value_encrypted=%s "
                        "WHERE organization_id=%s AND key=%s AND value_encrypted=%s",
                        parameters,
                    )
                    if cursor.rowcount != 1:
                        raise RotationError("write_count_mismatch")
                cursor.execute("SELECT organization_id, key, value_encrypted "
                               "FROM organization_settings ORDER BY organization_id, key")
                saved = cursor.fetchall()
                if len(saved) != total:
                    raise RotationError("verification_failed")
                for organization_id, key, encrypted in saved:
                    try:
                        actual = hashlib.sha256(target_cipher.decrypt(encrypted.encode())).digest()
                    except (InvalidToken, ValueError, UnicodeError, AttributeError):
                        raise RotationError("verification_failed") from None
                    expected = fingerprints.get((organization_id, key))
                    if expected is None or not hmac.compare_digest(expected, actual):
                        raise RotationError("verification_failed")
    # この地点に来た時だけ COMMIT が成功している。結果に暗号文も指紋も含めない。
    mode = "apply" if apply else "dry-run"
    return dict(mode=f"rollback-{mode}" if rollback else mode, total=total,
                source_count=len(changes), target_count=target_count,
                changed=len(changes) if apply else 0, verified=total, committed=apply)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # 誤って鍵を引数に渡しても、その引数を表示しない。
        raise RotationError("invalid_arguments")


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description="保存済み設定の暗号鍵を交換（既定は書き込まない予行）")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true", help="照合成功時だけ書き込む")
    action.add_argument("--dry-run", action="store_true", help="書き込まずに照合する（既定）")
    parser.add_argument("--expected-count", type=int, help="予行で確かめた全行数。書込み時は必須")
    parser.add_argument("--rollback", action="store_true", help="同じ環境変数で、新鍵から旧鍵へ戻す")
    connection = None
    try:
        args = parser.parse_args(argv)
        names = ("ROTATION_DATABASE_URL", "ROTATION_OLD_KEY", "ROTATION_NEW_KEY")
        if any(not os.environ.get(name, "").strip() for name in names):
            raise RotationError("missing_environment")
        if args.apply and args.expected_count is None:
            raise RotationError("expected_count_required")
        if args.expected_count is not None and args.expected_count < 0:
            raise RotationError("invalid_arguments")
        url = os.environ[names[0]].replace("postgresql+asyncpg://", "postgresql://", 1)
        if not url.startswith(("postgresql://", "postgres://")):
            raise RotationError("invalid_database_url")
        connection = psycopg2.connect(url, connect_timeout=5, application_name="formwork-key-rotation")
        report = rotate(connection, os.environ[names[1]], os.environ[names[2]],
                        apply=args.apply, expected_count=args.expected_count, rollback=args.rollback)
        print(json.dumps(report))
        return 0
    except RotationError as error:
        print(json.dumps(dict(error=error.code, **error.counts)))
        return 2
    except psycopg2.Error:
        # 接続先・SQLの束縛値・サーバのエラー詳細を表示しない。
        print(json.dumps(dict(error="database_error")))
        return 2
    except KeyboardInterrupt:
        print(json.dumps(dict(error="interrupted")))
        return 130
    except Exception:
        print(json.dumps(dict(error="operation_failed")))
        return 2
    finally:
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
