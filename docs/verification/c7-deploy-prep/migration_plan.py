"""DB の移行を含む段の値の指紋（2026-11-25）。予行が記録し、反映の道具が照合する。
予行の後に段の値（移行・確かめの SQL・変わってよい表・試し）を変えたら、予行をやり直すまで反映できない。"""
import hashlib
import json
from pathlib import Path

KEYS = ("MIGRATIONS", "SCHEMA", "NEW_SCHEMA", "SAME_SQL", "POST_SQL", "MIGRATION_TABLES", "PROBE")


def fingerprint(plan, folder):
    value = {key: plan.get(key) for key in KEYS}
    value["probe_body"] = (Path(folder) / plan["PROBE"]).read_text() if plan.get("PROBE") else None
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
