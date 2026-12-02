"""突き合わせに使った元の記録を、保存先でたどれる索引にする。"""

from collections import defaultdict, deque
import re


LINK_FIELDS = ("番号", "段", "手", "状態", "出どころ", "根拠の位置", "問いの番号")
LEGACY_FIGURE_NUMBER = re.compile(r"S1-[0-9a-f]+-p[0-9]+-f[0-9]+")


def record_links(records):
    """元の値や審査の答えを複写せず、記録を特定する欄と依存だけを受け取る。"""
    for row in records:
        link = {key: row[key] for key in LINK_FIELDS if row.get(key) is not None}
        link["頼った値"] = list(row.get("頼った値") or ())
        yield link


def evidence_index(rows, upstream, *, fingerprint=None, questions=None):
    """段の出力から先に根拠をたどり、参照先が見つからない箇所も番号で残す。"""
    index = {link["番号"]: link for link in record_links(rows)}
    questions = questions or {}
    pending = deque(index)
    missing = defaultdict(list)
    while pending:
        number = pending.popleft()
        for ref in dict.fromkeys(index[number]["頼った値"]):
            if ref in index:
                continue
            source = upstream.get(ref) or questions.get(ref)
            if source is None and isinstance(ref, str) and LEGACY_FIGURE_NUMBER.fullmatch(ref):
                original = upstream.get(f"{ref}-split")
                if original and original.get("段") == "S1":
                    source = {**original, "番号": ref, "頼った値": [original["番号"]]}
            if source is None:
                missing[ref].append(number)
                continue
            index[ref], = record_links((source,))
            pending.append(ref)
    return {"原本の指紋": fingerprint, "記録": index, "見つからない記録": dict(missing)}



def dependent_numbers(records, starts):
    """差し替える番号から、実際にその値に頼る記録を順にたどる。"""
    children = defaultdict(dict)
    for row in records:
        for parent in row.get("頼った値", ()):
            children[parent][row["番号"]] = None
    scopes = {}
    for first in dict.fromkeys(starts):
        seen = {first: None}
        pending = deque([first])
        while pending:
            for child in children[pending.popleft()]:
                if child not in seen:
                    seen[child] = None
                    pending.append(child)
        scopes[first] = list(seen)
    return scopes
