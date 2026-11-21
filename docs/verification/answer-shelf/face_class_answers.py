"""型枠の区分の決まりの人の答え（答えの棚・2026-11-22・優先表 C5）。

元請の範囲図（フェローデッキ・フラットデッキの範囲など）は構造図の外の資料で、製品は読まない。人が範囲図を見て
「階・通り芯の範囲・部材の種類・符号・面 → 区分」の決まりを画面（`PUT /api/projects/{id}/face-classes`）で入れる。
棚はその答えを非公開のファイル（`cases.json` の `face_classes_file`: 置き場と sha256）に置き、流しごとに同じ入口で入れる。

ファイルの形: {"classes": [区分の一覧（足した区分）], "rules": [決まり。階は "floor_names"（階の名前）で書く], "note": …}
階の id は流しごとの写しで同じとは限らないので、名前で書いてここで id に直す。案件に無い名前は止める（黙って外さない）。
区分は面積を変えない（`face_classes.py`「面積は変えない」・入口は要再計算の印を付けない）ので、案件の定義の指紋に
入れず、速い流し方でも入れる（入れた答えの sha256 は流しの記録に残す）。
"""
from __future__ import annotations

RULE_KEYS = frozenset({"id", "face", "class", "floor_names", "types", "names", "grid", "note"})


def payload(spec: dict, floors: list[dict], revision: str | None = None) -> dict:
    """答えのファイルの中身と案件の階（{id, name} の一覧）から、PUT の本文を作る"""
    by_name: dict[str, list[str]] = {}
    for floor in floors:
        by_name.setdefault(str(floor["name"]), []).append(str(floor["id"]))
    rules = []
    for rule in spec.get("rules") or []:
        extra = set(rule) - RULE_KEYS
        if extra:
            raise ValueError(f"決まり {rule.get('id')}: 知らないキー {sorted(extra)}")
        out = {key: value for key, value in rule.items() if key != "floor_names"}
        names = rule.get("floor_names")
        if names is not None:
            ids = []
            for name in names:
                found = by_name.get(str(name)) or []
                if len(found) != 1:
                    raise ValueError(f"決まり {rule.get('id')}: 階「{name}」が案件に {len(found)} 個ある（1 個でない）")
                ids.append(found[0])
            out["floors"] = ids
        rules.append(out)
    body: dict = {"classes": list(spec.get("classes") or []), "rules": rules}
    if revision is not None:
        body["expected_revision"] = revision
    return body


def effects(saved: dict) -> dict:
    """保存後の決まりごとの効き方 {決まりの番号: {decides, undecided}} と、判定できなかった部材の数の合計"""
    per_rule = {str(key): dict(value) for key, value in (saved.get("rule_effects") or {}).items()}
    return {"rules": per_rule, "undecided": sum(int(v.get("undecided") or 0) for v in per_rule.values())}
