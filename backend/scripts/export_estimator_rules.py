"""判断表（docs/ESTIMATOR_RULES.md）から、AI への指示に渡す行の写しを作る（板 T-P1 の (2)・2026-11-30）。

公開中のコンテナには ./backend しか見えないので、製品が AI に渡す判断表の行は
`src/services/reading/estimator_rules.json` に写して持つ。写すのは ID・部位・場面・判断・状態だけで、
出典の文・製品の印・備考は写さない（AI には判断の番号と中身だけを渡す。出典は判断表で引く）。

使い方（リポジトリの直下・ホストの python3 で。依存なし）:
  python3 -I backend/scripts/export_estimator_rules.py          # 写しを書き直す
  python3 -I backend/scripts/export_estimator_rules.py --check  # 写しが判断表と同じか（違えば終了値 1）
判断表を直したら書き直す。試験 `tests/test_estimator_role.py` も docs の見える環境で同じ照合をする。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "ESTIMATOR_RULES.md"
OUT = ROOT / "backend" / "src" / "services" / "reading" / "estimator_rules.json"


def rows_from_doc(text: str) -> list[dict[str, str]]:
    """表の 1 行 1 判断（`| ER-… |`）から、ID・部位・場面・判断・状態を取り出す（表の順のまま）。"""
    rows = []
    for line in text.splitlines():
        if not line.startswith("| ER-"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) < 6:
            raise ValueError(f"判断表の行の列が足りない: {line[:60]}")
        rows.append({"id": cells[0], "part": cells[1], "scene": cells[2], "judgement": cells[3],
                     "status": cells[5]})
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("判断表に同じ ID が 2 回ある")
    return rows


def render(rows: list[dict[str, str]]) -> str:
    return json.dumps({"source": "docs/ESTIMATOR_RULES.md", "rows": rows}, ensure_ascii=False, indent=1) + "\n"


def main(argv: list[str]) -> int:
    rows = rows_from_doc(DOC.read_text(encoding="utf-8"))
    expected = render(rows)
    if "--check" in argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != expected:
            print(f"写しが判断表と違う: {OUT.relative_to(ROOT)}（書き直すには --check を外して流す）")
            return 1
        print(f"写しは判断表と同じ（{len(rows)} 行）")
        return 0
    OUT.write_text(expected, encoding="utf-8")
    print(f"書いた: {OUT.relative_to(ROOT)}（{len(rows)} 行）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
