#!/usr/bin/env python3
"""成功した日次退避を一組で写す。失敗は知らせ、本体の終了値を変えない。"""
import datetime
import fcntl
import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile

NOTICE = "【要対応】型枠CADの退避の写しを作れません.txt"
KEEP = 14


def log(message):
    print(f"{datetime.datetime.now():%F %T} backup mirror {message}", flush=True)


def configuration():
    # cron はログインシェルの環境を読まない。専用ファイルの値だけを読み、実行しない。
    values = {}
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "formwork-cad/backup.env"
    if config.exists():
        for line in config.read_text().splitlines():
            parts = shlex.split(line, comments=True)
            if not parts:
                continue
            if len(parts) != 1 or "=" not in parts[0]:
                raise ValueError("backup.env は 1 行に 1 つの名前=値で指定してください")
            key, value = parts[0].split("=", 1)
            if key not in ("FORMWORK_BACKUP_MIRROR_DIR", "FORMWORK_ALERT_DIR"):
                raise ValueError("backup.env に未対応の設定名があります")
            values[key] = value
    for key in ("FORMWORK_BACKUP_MIRROR_DIR", "FORMWORK_ALERT_DIR"):
        if key in os.environ:
            values[key] = os.environ[key]
    return values


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def owned_files(folder, database):
    """自分の完成した組だけ。似た名前・余分な物・リンクを削除対象にしない。"""
    if folder.is_symlink() or not folder.is_dir():
        return None
    manifest = folder / "SHA256SUMS"
    if manifest.is_symlink() or not manifest.is_file():
        return None
    lines = manifest.read_text().splitlines()
    if len(lines) != 3 or lines[0] != f"# formwork-cad backup mirror v1 ({database})":
        return None
    patterns = (rf"{database}_[0-9]{{8}}_[0-9]{{6}}\.sql\.gz",
                r"formwork_uploads_[0-9]{8}_[0-9]{6}\.tar\.gz")
    files = []
    for line, pattern in zip(lines[1:], patterns):
        match = re.fullmatch(rf"[0-9a-f]{{64}}  ({pattern})", line)
        if not match:
            return None
        path = folder / match[1]
        if path.is_symlink() or not path.is_file():
            return None
        files.append(path)
    if set(folder.iterdir()) != {*files, manifest}:
        return None
    return files + [manifest]


def mirror_backup(source, target, database, today):
    if database not in ("formwork_dev", "formwork_prod") or not re.fullmatch(r"[0-9]{8}", today):
        raise ValueError("退避の種類または日付が不正です")
    sources = []
    stamps = []
    hashes = {}
    for kind, prefix, suffix in (("db", database, "sql.gz"), ("uploads", "formwork_uploads", "tar.gz")):
        pattern = re.compile(rf"{prefix}_({today}_[0-9]{{6}})\.{re.escape(suffix)}")
        record = source / f".{database}-{kind}-mirror-ready"
        if record.is_symlink() or not record.is_file():
            raise ValueError(f"退避の成功確認の印がありません: {prefix}（次の正常取得後に写します）")
        match = re.fullmatch(r"([0-9a-f]{64})  ([^\n]+)\n", record.read_text())
        if not match or not pattern.fullmatch(match[2]):
            raise ValueError(f"本日分の成功確認の印が不正です: {prefix}")
        path = source / match[2]
        if path.is_symlink() or not path.is_file() or sha256(path) != match[1]:
            raise ValueError(f"退避が成功確認時の SHA-256 と一致しません: {prefix}")
        sources.append(path)
        hashes[path.name] = match[1]
        stamps.append(pattern.fullmatch(path.name)[1])
    # 親まで自動作成しない。Windows が未マウントなら WSL 内に代わりの道を作らず失敗する。
    if not target.is_absolute():
        raise ValueError("写し先は絶対パスで指定してください")
    target.mkdir(exist_ok=True)
    if target.resolve() == source.resolve():
        raise ValueError("写し先が本体の退避先と同じです")
    environment = database.removeprefix("formwork_")
    prefix = f"formwork_mirror_{environment}_"
    final = target / (prefix + max(stamps))
    # 同時起動の確定・世代削除が競合しないよう、写しの種類ごとに直列化する。
    with (target / f".formwork-mirror-{environment}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        manifest = f"# formwork-cad backup mirror v1 ({database})\n" + "".join(
            f"{digest}  {name}\n" for name, digest in hashes.items())
        if os.path.lexists(final):
            if (not owned_files(final, database) or (final / "SHA256SUMS").read_text() != manifest
                    or any(sha256(final / name) != digest for name, digest in hashes.items())):
                raise ValueError("同じ世代の写しが既にあり、SHA-256 または所有の印が一致しません")
        else:
            stage = Path(tempfile.mkdtemp(prefix="." + prefix, dir=target))
            try:
                for path in sources:
                    copied = stage / path.name
                    shutil.copyfile(path, copied)
                    with copied.open("rb") as handle:
                        os.fsync(handle.fileno())
                    if sha256(copied) != hashes[path.name]:
                        raise ValueError(f"SHA-256 が一致しません: {path.name}")
                with (stage / "SHA256SUMS").open("w") as handle:
                    handle.write(manifest)
                    handle.flush()
                    os.fsync(handle.fileno())
                stage.rename(final)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
        # 完成した組だけを数える。不明なフォルダ・別種類・リンクには触れない。
        generations = []
        for folder in sorted(target.iterdir()):
            if re.fullmatch(rf"{prefix}[0-9]{{8}}_[0-9]{{6}}", folder.name):
                files = owned_files(folder, database)
                if files:
                    generations.append((folder, files))
        for folder, files in generations[:-KEEP]:
            for path in files:
                path.unlink()
            folder.rmdir()
        log(f"ok: {final.name}（DB・図面の SHA-256 一致、{KEEP} 世代保持）")


def alert_path(values, target):
    if values.get("FORMWORK_ALERT_DIR"):
        return Path(values["FORMWORK_ALERT_DIR"]) / NOTICE
    if target is not None and target.parts[:4] == ("/", "mnt", "c", "Users") and len(target.parts) >= 6:
        return Path(*target.parts[:5]) / "Downloads" / NOTICE
    return None


def main(argv=None):
    values = dict(os.environ)
    target = None
    try:
        source, database, today = sys.argv[1:] if argv is None else argv
        values = configuration()
        if not values.get("FORMWORK_BACKUP_MIRROR_DIR"):
            log("skip: 写し先が未設定")
            return 0
        target = Path(values["FORMWORK_BACKUP_MIRROR_DIR"])
        mirror_backup(Path(source), target, database, today)
        alert = alert_path(values, target)
        if alert is not None:
            try:
                alert.unlink(missing_ok=True)
            except OSError as notice_error:
                log(f"WARNING: 写しは成功しましたが古い知らせを消せません: {notice_error}")
    except (OSError, ValueError) as error:
        reason = f"{type(error).__name__}: {error}"
        log(f"FAILED: {reason}（本体の退避の成功は維持）")
        alert = alert_path(values, target)
        try:
            if alert is None:
                raise ValueError("知らせ先を特定できません。FORMWORK_ALERT_DIR を指定してください")
            alert.write_text(
                "型枠積算CAD の退避の写しを作れません。\n\n"
                "本体の退避は成功しています。WSL の外の写しは確認できていません。\n"
                f"理由: {reason}\n写し先: {target}\n"
                "対応: 写し先の接続・書込権限・空き容量を確認してください。\n"
                f"検知日時: {datetime.datetime.now():%F %T}\n")
        except (OSError, ValueError) as notice_error:
            log(f"FAILED: 知らせも置けません: {notice_error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
