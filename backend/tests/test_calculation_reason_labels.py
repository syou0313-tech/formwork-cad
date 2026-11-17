"""計算根拠の種類の、画面に出す名前（2026-11-15・壁打ちの頼み）。

backend が calculation_reasons に書く種類を、ソースから全部拾い（構文木のキーワード・辞書・*_REASON_TYPE の定数と、
SQL の INSERT INTO calculation_reasons の列の位置）、名前の表（services/calculation_reason_labels.py）と突き合わせる。
新しい種類を足して名前を足し忘れると落ちる。計算根拠の一覧の API は、行ごとに type_label を返す。
"""
import ast
from pathlib import Path
import re

from src.services.calculation_reason_labels import REASON_TYPE_LABELS, reason_type_label

SRC = Path(__file__).resolve().parents[1] / "src"
_INSERT = re.compile(r"INSERT\s+INTO\s+calculation_reasons\s*\(([^)]*)\)\s*(SELECT|VALUES)\s*\(?(.*)", re.IGNORECASE | re.S)


def _split_top_level(text_value: str) -> list[str]:
    parts, depth, current = [], 0, ""
    for char in text_value:
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                break
            depth -= 1
        if char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
            continue
        current += char
    parts.append(current.strip())
    return parts


def _types_in_insert(sql: str) -> set[str]:
    match = _INSERT.search(sql)
    if not match:
        return set()
    columns = [c.strip() for c in match.group(1).split(",")]
    if "calculation_type" not in columns:
        return set()
    values = _split_top_level(match.group(3))
    index = columns.index("calculation_type")
    if index >= len(values):
        return set()
    literal = re.fullmatch(r"'([a-z_]+)'", values[index].strip())
    return {literal.group(1)} if literal else set()


def _strings(node) -> set[str]:
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def written_types() -> set[str]:
    found: set[str] = set()
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    if keyword.arg == "calculation_type":
                        found |= _strings(keyword.value)
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if isinstance(key, ast.Constant) and key.value == "calculation_type" and value is not None:
                        found |= _strings(value)
            elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                if node.targets[0].id.endswith("REASON_TYPE") and isinstance(node.value, ast.Constant):
                    found.add(node.value.value)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and "calculation_reasons" in node.value:
                found |= _types_in_insert(node.value)
            if isinstance(node, ast.JoinedStr):
                text_value = "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
                if "calculation_reasons" in text_value:
                    found |= _types_in_insert(text_value)
    # 種類でない文字列（引数の値として渡す変数名など）を除く: 種類は英小文字と _ だけ
    return {value for value in found if re.fullmatch(r"[a-z][a-z_]*", value)}


def test_every_written_reason_type_has_a_japanese_name():
    written = written_types()
    # 今 backend が書く種類（2026-11-15 に全部見た 7 つ）。拾い方が壊れて 0 になっても通らないように、数も見る
    assert written >= {"formwork", "error", "formwork_b", "formwork_b_error", "geometry_volume_before_openings",
                       "opening_deduction", "lowest_column"}
    assert sorted(written - set(REASON_TYPE_LABELS)) == []


def test_the_scan_finds_an_insert_with_a_literal_type():
    sql = """INSERT INTO calculation_reasons (id, project_id, member_id, calculation_type, rule_applied)
             SELECT gen_random_uuid(), f.project_id, m.id, 'new_kind', 'x' FROM members m"""
    assert _types_in_insert(sql) == {"new_kind"}
    assert "new_kind" not in REASON_TYPE_LABELS   # 名前の無い種類を足すと、上の試験が落ちる


def test_names_are_practitioner_words_and_unknown_types_stay_visible():
    assert reason_type_label("formwork_b") == "型枠（形の計算）"
    assert reason_type_label("geometry_volume_before_openings") == "体積（開口を引く前）"
    assert reason_type_label("unknown_kind") == "unknown_kind"
    assert reason_type_label(None) == "（種類なし）"
    assert all(not re.search(r"[A-Za-z]", label) for label in REASON_TYPE_LABELS.values())


async def test_the_reasons_api_returns_the_name(client, async_db_session, test_organization, test_user, auth_cookies):
    from uuid import uuid4

    from sqlalchemy import text

    from src.db.models import Project

    project = Project(id=uuid4(), name="根拠の名前", organization_id=test_organization.id, created_by=test_user.id)
    async_db_session.add(project)
    await async_db_session.commit()
    await async_db_session.execute(text("""
        INSERT INTO calculation_reasons (id, project_id, member_id, calculation_type, rule_applied, input_values,
                                         output_value, reasoning)
        VALUES (gen_random_uuid(), :pid, NULL, 'formwork_b', '試験', '{}'::jsonb, 1.0, '型枠面積 1.0 m²')
    """), {"pid": project.id})
    await async_db_session.commit()
    response = await client.get(f"/api/projects/{project.id}/calculation-reasons", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    (row,) = response.json()["reasons"]
    assert (row["calculation_type"], row["type_label"]) == ("formwork_b", "型枠（形の計算）")
