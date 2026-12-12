"""確定の後の書込を構文木で洗い出す部品（2026-11-15・反省の台帳 21・test_commit_order.py が使う）。

backend/src/api の関数ごとに、書込（db.add・add_all・delete・merge・flush、書く SQL の db.execute、要求の印を立てる部品、
ORM の行の属性への代入）と確定（db.commit()・確定する部品の呼び出し）を、行の順に並べる。読むだけで、DB は使わない。

- 確定の後の書込で、その後にもう一度の確定が無い物は誤り（要求の終わりで get_db が閉じ、巻き戻る）。
- 書く入口（PUT・POST・PATCH・DELETE）で、自分では確定しない物は、許しの一覧に頼る部品と理由を書く。

静的な近似なので、迷う所は書込の側に倒す（見落とすより、許しの一覧で理由を書かせる）。
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
import re

DB_NAMES = {"db", "session"}
WRITE_METHODS = {"add", "add_all", "delete", "merge", "flush"}
# 要求の状態を書く部品（呼べば書込）
WRITE_FUNCTIONS = {
    "mark_stale", "mark_stale_if_clear", "mark_stale_for_log_entries", "clear_stale", "flag_modified",
    "apply_schedule",  # 断面表から部材と輪郭を更新。呼び出し元が監査記録と一緒に確定する
}
# ORM の行として扱う名前（属性への代入を書込とみなす）
ORM_NAMES = {"project", "member", "drawing", "floor", "opening", "task", "schedule", "grid", "snapshot", "invitation",
             "organization", "org", "user", "trial", "record", "background_task"}
SQL_WRITE = re.compile(r"\b(insert\s+into|update\s+\w|delete\s+from)\b", re.IGNORECASE)
WRITE_ROOTS = {"update", "insert", "delete"}
READ_ROOTS = {"select", "exists", "union", "union_all"}
MUTATING_METHODS = {"put", "post", "patch", "delete"}


@dataclass
class Event:
    line: int
    kind: str      # "commit"・"write"
    what: str


@dataclass
class FunctionReport:
    module: str
    name: str
    line: int
    events: list[Event] = field(default_factory=list)
    method: str | None = None   # route の HTTP の動詞（入口なら）

    @property
    def key(self) -> str:
        return f"{self.module}:{self.name}"

    def commits(self) -> list[Event]:
        return [e for e in self.events if e.kind == "commit"]

    def writes(self) -> list[Event]:
        return [e for e in self.events if e.kind == "write"]

    def writes_after_last_commit(self) -> list[Event]:
        commits = self.commits()
        if not commits:
            return []
        last = commits[-1].line
        return [e for e in self.writes() if e.line > last]


def _string_of(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
    return None


def _root_call(node):
    """select(...).where(...).values(...) のような連なりの根の呼び出し"""
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Call):
        node = node.func.value
    return node


def _call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    if isinstance(node.func, ast.Name):
        return node.func.id
    return None


class _Statements:
    """名前 → 値（text("UPDATE ...") の定数・関数の中の SQL の変数を引くため）と、SQLAlchemy の関数の別名"""

    def __init__(self, tree: ast.Module, aliases: dict[str, str] | None = None):
        self.values: dict[str, ast.AST] = {}
        self.aliases: dict[str, str] = dict(aliases or {})
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                self.values[node.targets[0].id] = node.value
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sqlalchemy"):
                for alias in node.names:
                    if alias.asname and alias.name in WRITE_ROOTS | READ_ROOTS:
                        self.aliases[alias.asname] = alias.name

    def within(self, function) -> "_Statements":
        """関数の中の単純な代入（sql = text("SELECT ...")）を足した物"""
        inner = _Statements(ast.Module(body=[], type_ignores=[]), self.aliases)
        inner.values = dict(self.values)
        for node in ast.walk(function):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                inner.values.setdefault(node.targets[0].id, node.value)
        return inner

    def classify(self, node, depth: int = 0) -> str:
        """SQL の文の種類: "write"・"read"・"unknown"（迷う物は呼ぶ側が書込に倒す）"""
        if depth > 3:
            return "unknown"
        if isinstance(node, ast.Name) and node.id in self.values:
            return self.classify(self.values[node.id], depth + 1)
        if isinstance(node, ast.Call):
            root = _root_call(node)
            name = _call_name(root) if isinstance(root, ast.Call) else None
            name = self.aliases.get(name, name)
            if name in WRITE_ROOTS:
                return "write"
            if name in READ_ROOTS:
                return "read"
            if name == "text" and isinstance(root, ast.Call) and root.args:
                sql = _string_of(root.args[0])
                if sql is None:
                    return "unknown"
                return "write" if SQL_WRITE.search(sql) else "read"
        return "unknown"


def _events(function, statements: _Statements, committing: set[str]) -> list[Event]:
    out: list[Event] = []

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                continue
            if isinstance(child, ast.Call):
                name = _call_name(child)
                receiver = child.func.value if isinstance(child.func, ast.Attribute) else None
                on_db = isinstance(receiver, ast.Name) and receiver.id in DB_NAMES
                if on_db and name == "commit":
                    out.append(Event(child.lineno, "commit", "db.commit"))
                elif name in committing:
                    out.append(Event(child.lineno, "commit", name))
                elif on_db and name in WRITE_METHODS:
                    out.append(Event(child.lineno, "write", f"db.{name}"))
                elif on_db and name == "execute" and child.args:
                    kind = statements.classify(child.args[0])
                    if kind != "read":
                        out.append(Event(child.lineno, "write", f"db.execute({kind})"))
                elif name in WRITE_FUNCTIONS:
                    out.append(Event(child.lineno, "write", name))
            if isinstance(child, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = child.targets if isinstance(child, ast.Assign) else [child.target]
                for target in targets:
                    if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                            and target.value.id in ORM_NAMES):
                        out.append(Event(child.lineno, "write", f"{target.value.id}.{target.attr}="))
            visit(child)

    for statement in function.body:
        visit(ast.Module(body=[statement], type_ignores=[]))
    return sorted(out, key=lambda e: (e.line, e.kind))


def _route_method(function) -> str | None:
    for decorator in function.decorator_list:
        if (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)
                and isinstance(decorator.func.value, ast.Name) and decorator.func.value.id == "router"):
            return decorator.func.attr
    return None


def _nested_committing(function, statements: _Statements, committing: set[str]) -> set[str]:
    """関数の中で定義した関数のうち、確定する物の名前（取り消しの入口の _append_undo_log が log_operations を呼ぶなど）"""
    names = set()
    for node in ast.walk(function):
        if node is not function and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if any(e.kind == "commit" for e in _events(node, statements, committing)):
                names.add(node.name)
    return names


def scan(api_dir: Path, committing: set[str]) -> list[FunctionReport]:
    reports: list[FunctionReport] = []
    for path in sorted(api_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module_statements = _Statements(tree)
        for node in tree.body:
            functions = [node] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else []
            if isinstance(node, ast.ClassDef):
                functions = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            for function in functions:
                statements = module_statements.within(function)
                local = committing | _nested_committing(function, statements, committing)
                report = FunctionReport(path.stem, function.name, function.lineno,
                                        _events(function, statements, local), _route_method(function))
                reports.append(report)
    return reports


def callee_commits(reports: list[FunctionReport], callees: set[str]) -> dict[str, set[str]]:
    """自分では db.commit() を呼ばず、確定する部品の呼び出しで確定している関数 → 頼る部品の名前"""
    out: dict[str, set[str]] = {}
    for report in reports:
        commits = report.commits()
        if commits and report.writes() and not any(e.what == "db.commit" for e in commits):
            used = {e.what for e in commits if e.what in callees}
            if used:
                out[report.key] = used
    return out


def writes_after_commit(reports: list[FunctionReport]) -> dict[str, list[Event]]:
    """決まり 1 に当たる関数 → 最後の確定の後の書込"""
    return {r.key: r.writes_after_last_commit() for r in reports if r.writes_after_last_commit()}


def writing_entries_without_commit(reports: list[FunctionReport]) -> dict[str, list[Event]]:
    """決まり 2 に当たる入口 → 書込（確定は関数の中に無い）"""
    return {r.key: r.writes() for r in reports
            if r.method in MUTATING_METHODS and r.writes() and not r.commits()}
