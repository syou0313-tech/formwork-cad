"""提供元の送信履歴と費用を同じ取引で保存する。"""

import json
import os
import sqlite3
from contextlib import closing


class AttemptJournal:
    def __init__(self, path):
        self.path = path
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600) if not path.exists() else None
        if descriptor is not None:
            os.close(descriptor)
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("CREATE TABLE IF NOT EXISTS budget (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
            database.execute("CREATE TABLE IF NOT EXISTS wires (id TEXT PRIMARY KEY, data TEXT NOT NULL)")

    def write(self, state, wire_key=None, wire=None):
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("INSERT OR REPLACE INTO budget VALUES (1, ?)", (json.dumps(state, ensure_ascii=False),))
            if wire_key is not None:
                database.execute("INSERT OR REPLACE INTO wires VALUES (?, ?)",
                                 (wire_key, json.dumps(wire, ensure_ascii=False)))

    def load(self):
        with closing(sqlite3.connect(self.path)) as database:
            database.execute("BEGIN")
            row = database.execute("SELECT data FROM budget WHERE id = 1").fetchone()
            if row is None:
                return None
            return {**json.loads(row[0]), "途中の試行": {
                key: json.loads(data) for key, data in database.execute("SELECT id, data FROM wires")
            }}
