"""描き方の知識の一覧（コード）と文書のずれを防ぐ（計画の追記 8 の変更 3・2026-11-12）。

正本は src/services/drawing_conventions.py の番号つきの一覧。docs/DRAWING_CONVENTIONS.md は人が読む写し。
見張り・質問・貯めた答えは同じ番号でつながるので、番号と描き方の文がずれないようにする。
"""
import importlib
import re
from pathlib import Path

import pytest

from src.services.drawing_conventions import BY_NUMBER, CONVENTIONS

# リポジトリでは backend/tests/ の 2 つ上、手元の CI と同じ手順の道具では /app/tests の 2 つ上（/docs を読み取り専用で見せる）
DOC = Path(__file__).resolve().parents[2] / "docs" / "DRAWING_CONVENTIONS.md"
TESTS = Path(__file__).resolve().parent


def _document_rows() -> dict[int, str]:
    rows = {}
    for line in DOC.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\| (\d+) \| ([^|]+?) \|", line)
        if match:
            rows[int(match.group(1))] = match.group(2).replace("**", "").strip()
    return rows


def test_numbers_are_unique_and_in_order():
    numbers = [item.number for item in CONVENTIONS]
    assert len(numbers) == len(set(numbers)) == len(BY_NUMBER)
    assert numbers == sorted(numbers)


@pytest.mark.skipif(not DOC.exists(), reason="docs が無い環境（公開中の dev のコンテナ）。CI と手元の CI と同じ手順では読む")
def test_document_lists_the_same_numbers_and_titles():
    assert _document_rows() == {item.number: item.title for item in CONVENTIONS}


def test_code_references_exist():
    """見分ける所（モジュール.名前）が実在する。消したり名前を変えたりしたら、一覧も直す"""
    for item in CONVENTIONS:
        for reference in item.code:
            parts = reference.split(".")
            # いちばん長く読み込めるモジュールの道から始め、残りを名前としてたどる（部品の中のモジュール・クラスの中の名前）
            for size in range(len(parts), 0, -1):
                try:
                    target = importlib.import_module("src.services." + ".".join(parts[:size]))
                except ModuleNotFoundError:
                    continue
                break
            else:
                raise AssertionError((item.number, reference, "モジュールが無い"))
            for name in parts[size:]:
                assert hasattr(target, name), (item.number, reference)
                target = getattr(target, name)


def test_named_tests_exist():
    for item in CONVENTIONS:
        for test_file in item.tests:
            assert (TESTS / test_file).exists(), (item.number, test_file)


def test_handled_conventions_point_at_code_and_tests():
    """扱いありの描き方は、見分ける所と試験を少なくとも 1 つずつ持つ（空のまま「扱いあり」にしない）"""
    assert all(item.code and item.tests for item in CONVENTIONS if item.handled), \
        [item.number for item in CONVENTIONS if item.handled and not (item.code and item.tests)]


def test_unhandled_conventions_are_marked_and_have_no_code():
    """扱いが無い描き方（見張りか質問をまだ付けていない）は、見分ける所を持たない。

    2026-11-12 の見張りの段 2 で 14 を扱いありにして、扱い無しは 0 件になった（それでよい）。
    新しく分かった描き方は、扱いが付くまで扱い無し（見分ける所も試験も空）で足す"""
    unhandled = [item for item in CONVENTIONS if not item.handled]
    assert all(not item.code and not item.tests for item in unhandled)

