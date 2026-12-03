"""大きい保存記録は、指定された欄だけを小分けにして読む。"""

import json
import mmap
import re
from sys import intern

from src.services.harness_v2 import s8_stage
from src.services.harness_v2.pipeline import read_json

WHOLE_FILE_LIMIT = 1024**3
DECODE_CHUNK = 8 * 1024**2
TOKENS = re.compile(rb'"[^"\\]*(?:\\.[^"\\]*)*"|[][{}]')
WHITE = re.compile(rb"\s*")
SCALAR = re.compile(rb"[^\s,}\]]+")
REPORT_CANDIDATE_FIELDS = {
    "S5": s8_stage.MEMBER_KEYS,
    "S6": s8_stage.MEMBER_KEYS,
    "S7": ("梁の高さ", "柱の高さ", "床の高さ"),
    "S8": ("部材の突き合わせ",),
    "S9": ("帳票の検算",),
}


def report_candidates(stages):
    selected = {
        row["番号"]
        for stage, fields in REPORT_CANDIDATE_FIELDS.items()
        for field in fields
        for row in stages.get(stage, {}).get(field, ())
        if row.get("番号")
    }
    selected.update(
        row["値"]["部材の番号"]
        for row in stages.get("S8", {}).get("部材の突き合わせ", ())
        if row.get("値") and row["値"].get("部材の番号")
    )
    return selected


def report_quantity_records(entries, selected, handoff, read_record):
    """数量の依存先は記録を丸ごと残し、仮の一覧だけに使う値は表示に必要な欄を残す。"""
    rows, locations, links = {}, {}, {}
    for location, row in entries:
        number = row["番号"]
        locations[number] = location
        if target := row.get("差し替え先"):
            links[number] = target
        if number in selected or row.get("状態") == "手拾い":
            rows[number] = row
        elif row.get("状態") == "仮":
            rows[number] = {
                key: row[key] for key in ("番号", "段", "手", "状態", "対象", "理由", "頼った値",
                                          "根拠の位置", "差し替え先", "仮置き") if key in row
            }
            value = row.get("値")
            rows[number]["値"] = ({"行き先": value["行き先"]}
                                   if isinstance(value, dict) and "行き先" in value else {})
    additions = {
        number for columns in handoff.get("追加の引き渡し", {}).values()
        for identifiers in columns.values() for number in identifiers
    }
    pending = sorted(selected | additions | {n for n, row in rows.items() if row["状態"] == "手拾い"})
    seen = set()
    while pending:
        number = pending.pop()
        if number in seen or number not in locations:
            continue
        seen.add(number)
        if number in links:
            pending.append(links[number])
        row = rows[number] = read_record(locations[number])
        pending.extend(row.get("頼った値", ()))
        value = row.get("値")
        if isinstance(value, dict):
            pending.extend(value.get("接続部材の記録") or ())
    return list(rows.values())


def compact_report_records(handoff, before):
    records = handoff["値の記録"]
    return {
        **handoff,
        "値の記録": report_quantity_records(
            enumerate(records), report_candidates(before), handoff, records.__getitem__,
        ),
    }


def _intern_keys(items):
    return {intern(key): value for key, value in items}


def _end(data, start):
    """引用符の中を構造の区切りとみなさず、値の終端を返す。"""
    first = data[start]
    if first not in b'{["':
        return SCALAR.match(data, start).end()
    tokens = TOKENS.finditer(data, start)
    token = next(tokens)
    if first == ord('"'):
        return token.end()
    depth = 1
    for token in tokens:
        marker = data[token.start()]
        if marker in b"{[":
            depth += 1
        elif marker in b"}]":
            depth -= 1
            if depth == 0:
                return token.end()
    raise ValueError("保存記録の途中で JSON が終わりました")


def _object_items(data, start):
    cursor = start + 1
    while data[WHITE.match(data, cursor).end()] != ord("}"):
        cursor = WHITE.match(data, cursor).end()
        token = TOKENS.match(data, cursor)
        key = json.loads(data[cursor : token.end()])
        colon = WHITE.match(data, token.end()).end()
        if data[colon] != ord(":"):
            raise ValueError("保存記録の欄名の後ろに区切りがありません")
        value_start = WHITE.match(data, colon + 1).end()
        value_end = _end(data, value_start)
        yield key, value_start, value_end
        cursor = WHITE.match(data, value_end).end()
        if data[cursor] != ord(","):
            if data[cursor] != ord("}"):
                raise ValueError("保存記録の項目の後ろに区切りがありません")
            break
        cursor += 1


def _array_items(data, start):
    cursor = WHITE.match(data, start + 1).end()
    while data[cursor] != ord("]"):
        end = _end(data, cursor)
        yield cursor, end
        cursor = WHITE.match(data, end).end()
        if data[cursor] != ord(","):
            if data[cursor] != ord("]"):
                raise ValueError("保存記録の配列の項目に区切りがありません")
            break
        cursor = WHITE.match(data, cursor + 1).end()


def _decode(data, start, end):
    if end - start > DECODE_CHUNK:
        if data[start] == ord("{"):
            return {intern(k): _decode(data, a, b) for k, a, b in _object_items(data, start)}
        if data[start] == ord("["):
            return [_decode(data, a, b) for a, b in _array_items(data, start)]
    return json.loads(data[start:end], object_pairs_hook=_intern_keys)


def read_fields(path, fields):
    """元の JSON を変更せず、不要な欄と多数の項目を一度に展開するのを避ける。"""
    if path.stat().st_size <= WHOLE_FILE_LIMIT:
        return {key: value for key, value in read_json(path).items() if key in fields}
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        start = WHITE.match(data).end()
        return {
            key: _decode(data, a, b) for key, a, b in _object_items(data, start) if key in fields
        }
