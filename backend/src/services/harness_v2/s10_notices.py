"""保存済みの問いを時計で見張り、宛先別の受け箱と受領を記録する。"""

import argparse
import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

from . import s10_questions

RECIPIENTS = {"積算者": ("REMIND_AFTER", "積算者に知らせる"),
              "管理": ("ESCALATE_AFTER", "管理に上げる")}


def _connect(directory):
    connection = sqlite3.connect(Path(directory) / "S10-notices.sqlite3")
    with connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS notices (
                   id TEXT PRIMARY KEY, recipient TEXT NOT NULL,
                   payload TEXT NOT NULL, received TEXT
               )"""
        )
    return connection


def _publish_due(directory, now):
    with (Path(directory) / "S10.json").open(encoding="utf-8") as stream:
        stage = json.load(stream)
    settings = s10_questions.notice_settings()
    if not 0 < settings["REMIND_AFTER"].total_seconds() < settings["ESCALATE_AFTER"].total_seconds():
        raise ValueError("通知設定は積算者、管理の順にしてください")
    next_due = None
    issued, _ = s10_questions.issued_notice_times(stage)
    with closing(_connect(directory)) as connection, connection:
        for row in stage.get("手ごとの記録", {}).get("10-1", ()):
            for inquiry in row["値"]["元の問い"]:
                number = inquiry["番号"]
                opened = issued.get(number)
                if (opened is None or inquiry["状態"] not in s10_questions.OPEN_QUESTION_STATES
                        or inquiry.get("答え") is not None):
                    continue
                for role, (setting, decision) in RECIPIENTS.items():
                    due = opened + settings[setting]
                    if due > now:
                        next_due = min(next_due, due) if next_due else due
                        continue
                    identity = sha256(
                        json.dumps([stage["原本の指紋"], number, opened.isoformat(), role]).encode()
                    ).hexdigest()
                    notice = {
                        "番号": identity, "宛て": role, "問いの番号": number, "判定": decision,
                        "根拠の記録": row["番号"], "期限": due.isoformat(), "保存時刻": now.isoformat(),
                    }
                    connection.execute(
                        "INSERT OR IGNORE INTO notices VALUES (?, ?, ?, NULL)",
                        (identity, role, json.dumps(notice, ensure_ascii=False)),
                    )
    return next_due


def _now():
    return datetime.now(timezone.utc)


def watch_answers(directory, *, clock=_now, wait=time.sleep):
    """現在の問いを読み直し、各期限に発行する。次の期限が無ければ終了する。"""
    while next_due := _publish_due(directory, clock()):
        wait(max((next_due - clock()).total_seconds(), 0))


def inbox(directory, recipient):
    with closing(_connect(directory)) as connection:
        rows = connection.execute(
            "SELECT payload FROM notices WHERE recipient = ? AND received IS NULL ORDER BY rowid",
            (recipient,),
        )
        return [json.loads(payload) for (payload,) in rows]


def acknowledge(directory, recipient, number, *, now=None):
    with closing(_connect(directory)) as connection, connection:
        cursor = connection.execute(
            "UPDATE notices SET received = ? WHERE recipient = ? AND id = ? AND received IS NULL",
            ((now or _now()).isoformat(), recipient, number),
        )
        return cursor.rowcount == 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("watch")
    commands.add_parser("check")
    commands.add_parser("inbox").add_argument("recipient", choices=RECIPIENTS)
    received = commands.add_parser("acknowledge")
    received.add_argument("recipient", choices=RECIPIENTS)
    received.add_argument("number")
    args = parser.parse_args()
    if args.command == "watch":
        watch_answers(args.directory)
    elif args.command == "check":
        _publish_due(args.directory, _now())
    elif args.command == "inbox":
        print(json.dumps(inbox(args.directory, args.recipient), ensure_ascii=False))
    else:
        return int(not acknowledge(args.directory, args.recipient, args.number))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
