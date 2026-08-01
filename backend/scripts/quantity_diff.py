"""数量スナップショットの差分（段階0-1・「測る道具」）

なぜ作るか:
    quantity_snapshot.py が出した 2 つの CSV を突合し、
    「何が・どれだけ・どちら向きに」変わったかを人が読める形で出す。
    目視や Excel 突合に頼ると、159 部材のうち 1 部材だけ 0.5 m2 減った、を見落とす。

区別すること（3 種類を混ぜると原因が分からなくなる）:
    消えた部材: before にあって after にない（削除・is_deleted 化・階の付け替え）
    増えた部材: after にあって before にない（新規追加・復活）
    値が変わった部材: 同じ member_id で数量や区分が変わった

終了コード:
    0 = 差分なし  /  1 = 差分あり  /  2 = 入力エラー
    CI やテストから「変えていないはずの数量が動いていないか」を機械判定できる。

使い方:
    python scripts/quantity_diff.py before.csv after.csv
    python scripts/quantity_diff.py before.csv after.csv --tolerance 0.01
"""
from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path

# quantity_snapshot.py と列定義を共有する（片方だけ列が増えても気づけるように）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.quantity_snapshot import COLUMNS, TOTAL_ROW_ID
from src.utils.jis_round import jis_round

# 数値として比較する列（差の大きさを出す）。それ以外は文字列一致で比較する
NUMERIC_COLUMNS: tuple[str, ...] = (
    "formwork_area",
    "formwork_area_sfcgal",
    "adopted_area",
)
LABEL_COLUMNS: tuple[str, ...] = (
    "name",
    "type",
    "floor_name",
    "area_source",
    "formwork_type",
    "location_type",
)


@dataclass(frozen=True)
class FieldChange:
    """1 部材の 1 列の変化"""

    column: str
    before: str
    after: str
    delta: float | None  # 数値列のみ。文字列列は None


@dataclass(frozen=True)
class MemberChange:
    """値が変わった部材 1 件"""

    member_id: str
    label: str  # 「2F COL C1」のような人が読める識別
    changes: list[FieldChange]

    @property
    def adopted_delta(self) -> float:
        for c in self.changes:
            if c.column == "adopted_area" and c.delta is not None:
                return c.delta
        return 0.0


@dataclass(frozen=True)
class DiffResult:
    removed: list[dict[str, str]]
    added: list[dict[str, str]]
    changed: list[MemberChange]
    total_before: float
    total_after: float
    tolerance: float = 0.0

    @property
    def has_diff(self) -> bool:
        """部材単位の差だけでなく、合計行の差も「差分あり」に含める

        部材行と合計行が食い違う CSV（手編集・書き込みの切り詰め・旧版や別ツールの出力）
        では、部材差 0 件のまま合計だけが動く。合計差を判定から外すと
        「採用値合計 3503.16 -> 9999.99 と表示しながら差分なし・終了コード0」という
        自己矛盾したゲートになる。金額直結の判定なので、どちらか一方でも動いたら赤にする。
        """
        if self.removed or self.added or self.changed:
            return True
        return abs(self.total_delta) > self.tolerance

    @property
    def total_delta(self) -> float:
        return round(self.total_after - self.total_before, 6)


def load_snapshot(path: Path) -> dict[str, dict[str, str]]:
    """CSV を member_id をキーにした辞書で読む（合計行は除外）

    列が想定と違う CSV は「比較軸が違う」ので、静かに誤った差分を出すより落とす。
    """
    with path.open(encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp)
        header = tuple(reader.fieldnames or ())
        if header != COLUMNS:
            raise ValueError(
                f"{path}: 列が想定と違います。\n  期待: {COLUMNS}\n  実際: {header}"
            )
        rows: dict[str, dict[str, str]] = {}
        for row in reader:
            if row["member_id"] == TOTAL_ROW_ID:
                continue
            rows[row["member_id"]] = row
    return rows


def read_total(path: Path) -> float:
    """CSV の合計行から採用値合計を読む（無ければ部材行から積み上げる）"""
    with path.open(encoding="utf-8-sig", newline="") as fp:
        reader = csv.DictReader(fp)
        total: float | None = None
        fallback = 0.0
        for row in reader:
            if row["member_id"] == TOTAL_ROW_ID:
                total = _to_float(row["adopted_area"])
            else:
                fallback += _to_float(row["adopted_area"])
    # 合計行が無い CSV の積み上げも jis_round（ROUND_HALF_UP）で締める。
    # 組込み round は銀行丸めで、このツールの丸め契約（JIS Z 8401）と結果がずれる
    return total if total is not None else jis_round(fallback, 2)


def _to_float(text: str) -> float:
    """空文字（未計算）は 0.0 として扱う。差分表示側で before/after の生文字列も出す"""
    return float(text) if text.strip() else 0.0


def _label(row: dict[str, str]) -> str:
    return f"{row['floor_name']} {row['type']} {row['name']}"


def compare(
    before: dict[str, dict[str, str]],
    after: dict[str, dict[str, str]],
    tolerance: float = 0.0,
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[MemberChange]]:
    """消えた／増えた／変わった を分けて返す"""
    removed = [before[k] for k in before if k not in after]
    added = [after[k] for k in after if k not in before]

    changed: list[MemberChange] = []
    for member_id, b_row in before.items():
        a_row = after.get(member_id)
        if a_row is None:
            continue
        field_changes: list[FieldChange] = []

        for col in NUMERIC_COLUMNS:
            b_raw, a_raw = b_row[col], a_row[col]
            # 「未計算(空)→0.0000」は数値上ゼロ差でも意味が違うため変化として扱う
            if (b_raw.strip() == "") != (a_raw.strip() == ""):
                field_changes.append(FieldChange(col, b_raw, a_raw, None))
                continue
            delta = _to_float(a_raw) - _to_float(b_raw)
            if abs(delta) > tolerance:
                field_changes.append(FieldChange(col, b_raw, a_raw, round(delta, 6)))

        for col in LABEL_COLUMNS:
            if b_row[col] != a_row[col]:
                field_changes.append(FieldChange(col, b_row[col], a_row[col], None))

        if field_changes:
            changed.append(MemberChange(member_id, _label(b_row), field_changes))

    # 影響の大きい順（採用値の変化量の絶対値）に並べる。人が上から読めば済むように
    changed.sort(key=lambda c: abs(c.adopted_delta), reverse=True)
    return removed, added, changed


def diff_snapshots(before_path: Path, after_path: Path, tolerance: float = 0.0) -> DiffResult:
    before = load_snapshot(before_path)
    after = load_snapshot(after_path)
    removed, added, changed = compare(before, after, tolerance)
    return DiffResult(
        removed=removed,
        added=added,
        changed=changed,
        total_before=read_total(before_path),
        total_after=read_total(after_path),
        # 合計差にも同じ許容値を使う（部材差だけ緩めて合計差を厳格にすると判定基準が2本になる）
        tolerance=tolerance,
    )


def format_report(result: DiffResult, before_path: Path, after_path: Path) -> str:
    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("数量差分レポート")
    lines.append(f"  変更前: {before_path}")
    lines.append(f"  変更後: {after_path}")
    lines.append("=" * 72)

    lines.append("")
    lines.append(f"消えた部材: {len(result.removed)} 件")
    for row in result.removed:
        lines.append(f"  - {_label(row)}  採用値 {row['adopted_area']} m2  [{row['member_id']}]")

    lines.append("")
    lines.append(f"増えた部材: {len(result.added)} 件")
    for row in result.added:
        lines.append(f"  + {_label(row)}  採用値 {row['adopted_area']} m2  [{row['member_id']}]")

    lines.append("")
    lines.append(f"値が変わった部材: {len(result.changed)} 件")
    for change in result.changed:
        lines.append(f"  * {change.label}  [{change.member_id}]")
        for fc in change.changes:
            if fc.delta is None:
                lines.append(f"      {fc.column}: {fc.before or '(未計算)'} -> {fc.after or '(未計算)'}")
            else:
                lines.append(f"      {fc.column}: {fc.before} -> {fc.after} ({fc.delta:+.4f})")

    lines.append("")
    lines.append("-" * 72)
    lines.append(f"採用値合計: {result.total_before:.2f} -> {result.total_after:.2f} m2 "
                 f"({result.total_delta:+.2f})")
    lines.append("-" * 72)
    lines.append("差分なし" if not result.has_diff else "差分あり（終了コード 1）")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="2つの数量スナップショットCSVを突合し、部材別・合計の差分を出す",
    )
    parser.add_argument("before", help="変更前のスナップショットCSV")
    parser.add_argument("after", help="変更後のスナップショットCSV")
    parser.add_argument(
        "--tolerance", type=float, default=0.0,
        help="この値以下の数値差は無視する（既定 0.0 = 完全一致を要求）",
    )
    args = parser.parse_args(argv)

    before_path = Path(args.before)
    after_path = Path(args.after)
    for p in (before_path, after_path):
        if not p.exists():
            print(f"ファイルがありません: {p}", file=sys.stderr)
            return 2

    try:
        result = diff_snapshots(before_path, after_path, args.tolerance)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2

    print(format_report(result, before_path, after_path))
    return 1 if result.has_diff else 0


if __name__ == "__main__":
    sys.exit(main())
