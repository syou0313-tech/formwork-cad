"""実プロジェクトの現行数量ベースライン回帰（段階0-2）

何を固定する仕様か:
    「変えるつもりのなかった部材の数量が動いた」を自動検知する。
    tests/golden/uacj_2f.py は人が原図から読み取った**正解値**で、部材1件ずつの
    手計算を守る層。対してこのテストが守るのは**プロジェクト全体 159 部材の現状**で、
    正しさではなく**変化の有無**だけを見る。この2層は役割が違うので混同しない。

    ベースライン CSV: tests/golden/baseline_uacj_2f_snapshot.csv
    比較軸（列・採用規則・丸め桁）は scripts/quantity_snapshot.py から import して
    共有する。ここで再定義すると物差しが2本になり、差分が信用できなくなる。

更新の規律（これを破るとテストがただのノイズになる）:
    意図した変更のときだけ人が CSV を更新し、**更新理由をコミットメッセージに残す**。
        FORMWORK_BASELINE_UPDATE=1 pytest tests/test_baseline_snapshot.py -q
    赤いから更新する、は禁止。赤は「変わった」という報告であって、その変化が
    意図通りかを判断できるのは人だけ。差分の中身（どの部材が・どちら向きに）を
    読んでから更新する。

2つの実行モード（既定を読み取りにしている理由）:
    既定（保存値の読み取り・約1秒）
        DB に保存されている数量が動いていないかを見る。開発の内側ループで毎回
        走らせても邪魔にならない速度を優先した。
    FORMWORK_BASELINE_RECALC=1（再計算してから比較・約60秒・DB を書き換える）
        計算式そのものが動いていないかを見る。**A式（estimation_service）を触ったら
        こちらで確認する**。既定モードは保存値を読むだけなので、再計算を挟まない限り
        式の変更は数字に出ない。

        ⚠ このモードは **DBを不可逆に書き換える**。壊れたコードのまま走らせると
        壊れた数量がDBに残り、コードを git checkout で戻しても既定モードは赤のままになる。
        復旧するには、正しいコードに戻したうえで**もう一度このモードを走らせる**
        （約60〜80秒でDBの値が入れ替わり緑に戻る）。
        この状態で FORMWORK_BASELINE_UPDATE=1 を実行すると壊れた値を固定してしまうので、
        赤の原因が (a) 自分の変更なのか (b) 前回の再計算の残骸なのかを必ず切り分けること。

このテストが動く場所:
    開発機の formwork_dev に実プロジェクト（159部材）が居ることが前提。
    テスト用 DB（formwork_test_dev）ではなく開発 DB を直接読むため、
    conftest の async_db_session フィクスチャは使わない。
    プロジェクトが無い環境では skip する（CI で網を張るには別途シードが要る）。
"""
from __future__ import annotations

import csv
import os
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from scripts.quantity_diff import DiffResult, MemberChange, diff_snapshots
from scripts.quantity_snapshot import (
    COLUMNS,
    TOTAL_ROW_ID,
    MemberQuantity,
    fetch_quantities,
    recalculate,
    total_adopted_area,
    write_csv,
)
from src.config import settings

# 実図面（UACJ構造図・2階伏図）から構築した 157 部材のプロジェクト。
# DB上の名称も「_基準_UACJ実図面（ベースラインの土台・削除しないこと）」にしてある。
# このプロジェクトを消すとベースラインの根拠が消えるため、削除・再取込をしない。
# 部材数や合計値が過去どう動いたかは BASELINE_HISTORY（下）に集約している。
BASELINE_PROJECT_ID = UUID("45e3180f-0de0-46a4-9c49-8ee8b5026b5d")

BASELINE_CSV = Path(__file__).parent / "golden" / "baseline_uacj_2f_snapshot.csv"

# 冒頭の注意書きの行頭記号。CSV としては不正なので読み込み時に落とす
COMMENT_PREFIX = "#"

ENV_RECALC = "FORMWORK_BASELINE_RECALC"
ENV_UPDATE = "FORMWORK_BASELINE_UPDATE"

# 失敗メッセージに並べる部材の上限。159 部材全部が動いた時に画面が流れて
# 「一番大きく動いたのはどれか」が読めなくなるのを防ぐ（並びは差分の大きい順）
MAX_LISTED_MEMBERS = 40

# ベースラインを更新した理由の履歴。**ここがこの履歴の原本**で、CSV へは
# write_baseline が毎回ここから書き出す（新しいものを上に足す）。
#
# なぜコードに持たせるか（2026-08-01 に実害が出たため）:
#   FORMWORK_BASELINE_UPDATE=1 は CSV を注意書きごと丸ごと作り直す。
#   CSV に手で書き足した由来メモは次の更新で消える。実際、消えるのを避けようと
#   手編集した結果、注意書きの「採用値合計: 3503.16」だけが 159 部材時代のまま残り、
#   同じファイルの合計行（3455.56・157 部材）と食い違っていた。
#   「なぜ変わったか」を残す場所が再生成で消える設計だと、いずれ理由の無い数字だけが残る。
BASELINE_HISTORY: tuple[str, ...] = (
    "2026-08-01 段階1: 3455.56 -> 3460.96 m2（+5.40）。動いたのは 2F の壁 2 件だけで、",
    "  EW28-X1-Y1Y2 が 29.16 -> 31.86、W15-Y1-X1X2 が 41.58 -> 44.28（各 +2.70）。",
    "  原因は削除済み部材による幽霊控除。段階0で 3F の検証用部材（probe-柱 / probe-スラブ）を",
    "  削除したあと**再計算せずに保存値を読んだ**ため、probe が居た時に引かれた控除が",
    "  2F の壁 2 件に残ったままベースラインへ固定されていた。",
    "  裏取り: (1) 現行コードで全再計算すると 3460.96 が再現し、3455.56 は再現しない。",
    "         (2) 動いた 2 件は X1-Y1 の角に集まり、更新後は対称位置の同型部材",
    "             （EW28-X1-Y3Y4=31.86 / W15-Y4-X1X2=44.28）と一致する。",
    "         (3) 段階1 で数量計算の式は触っていない（calculation_constants の追加は定数1つのみ、",
    "             spatial_calculation_service_v2 / spatial_queries は未変更）。155 件は完全一致。",
    "  この現象自体が監査 critical「階をまたぐ誤控除」の実例である。控除相手の探索は",
    "  spatial_calculation_service_v2.py:368-403 で **案件スコープのみ**（階の一致条件が無い）。",
    "  3F の部材が 2F の壁の控除に効いた。段階2 で根治する。",
    "2026-08-01 段階0: 初版（157 部材 / 3455.56 m2）。3F に手で挿入された検証用の合成部材2件",
    "  （probe-柱 / probe-スラブ・47.60 m2）が混入し「実案件159部材」という記述と",
    "  食い違っていたため、合成部材を削除して取り直した。",
    "  土台プロジェクト名も「（削除可）」から「_基準_...（削除しないこと）」へ改名済み。",
)


# ================================================================
# ベースライン CSV の読み書き
# ================================================================

def _disclaimer_lines(rows: list[MemberQuantity]) -> list[str]:
    """CSV 冒頭の注意書き。「これは正解値ではない」を最初に読ませる

    golden の正解値と混同されると、間違った値を「守るべき値」として固定し続ける
    ことになる。ファイル名だけでは防げないので中身の先頭に書く。
    """
    return [
        "# ===========================================================================",
        "# これは【正解値ではない】。現行コードが今こう出す、という現状記録にすぎない。",
        "# ===========================================================================",
        "# tests/golden/uacj_2f.py = 人が原図から読み取った正解値（守るべき値）",
        "# このファイル             = 現時点の出力を固定しただけの値（守るべき値ではない）",
        "#",
        "# docs/2026-07-31-product-audit.md で金額直結の欠陥が9件出ている。",
        "# ここに並ぶ数字にも誤った値が混じっている前提で扱うこと。",
        "#",
        "# 用途: 「直すつもりのなかった部材まで動いた」を検知する回帰の網。",
        "#       値の正しさではなく、値の“変化”だけを見る。",
        "#",
        "# 更新の規律: 意図した変更のときだけ人が更新し、更新理由をコミットメッセージに残す。",
        "#   FORMWORK_BASELINE_UPDATE=1 pytest tests/test_baseline_snapshot.py -q",
        "#   赤いからという理由だけで更新しない。",
        "#",
        f"# 対象: project_id={BASELINE_PROJECT_ID} / {len(rows)} 部材 / DB=formwork_dev",
        f"# 採用値合計: {total_adopted_area(rows):.2f} m2",
        "# 列・丸め桁: scripts/quantity_snapshot.py と同一",
        "#",
        "# 差分ツールに直接かける場合は先頭の # 行を落とす:",
        "#   grep -v '^#' tests/golden/baseline_uacj_2f_snapshot.csv > /tmp/base.csv",
        "#   python scripts/quantity_snapshot.py <project_id> -o /tmp/now.csv",
        "#   python scripts/quantity_diff.py /tmp/base.csv /tmp/now.csv",
        "# ===========================================================================",
        "#",
        "# 更新履歴（原本は tests/test_baseline_snapshot.py の BASELINE_HISTORY。",
        "#          この CSV は更新のたびに丸ごと作り直されるため、ここへ直接書き足さない）",
        *[f"# {line}" for line in BASELINE_HISTORY],
        "# ===========================================================================",
    ]


def write_baseline(rows: list[MemberQuantity], path: Path) -> None:
    """注意書き＋スナップショット本体を書き出す

    本体は write_csv（=スナップショットツール本体）にそのまま生成させる。
    ここで列や丸めを作り直すと、ツールとベースラインで物差しがずれる。
    """
    write_csv(rows, path)
    with path.open("r", encoding="utf-8-sig", newline="") as fp:
        body = fp.read()
    # BOM を付けない（write_csv は Excel 用に付けるが、ここでは外す）。
    # BOM があると先頭行が "﻿#..." になり `grep -v '^#'` が1行目だけ落とせず、
    # 注意書きに書いた手順がそのまま動かなくなる。読み込み側は utf-8-sig なので
    # BOM 無しでも読める（utf-8-sig は BOM が無い UTF-8 もそのまま読む）
    with path.open("w", encoding="utf-8", newline="") as fp:
        # csv.writer の行末（\r\n）に合わせる。混在させると diff が読みにくい
        fp.write("".join(line + "\r\n" for line in _disclaimer_lines(rows)))
        fp.write(body)


def strip_comments(src: Path, dest: Path) -> None:
    """注意書きを落とした素の CSV を作る（差分ツールが読める形にする）"""
    with src.open("r", encoding="utf-8-sig", newline="") as fp:
        body = [line for line in fp if not line.lstrip().startswith(COMMENT_PREFIX)]
    with dest.open("w", encoding="utf-8-sig", newline="") as fp:
        fp.writelines(body)


def load_baseline_rows(path: Path) -> list[dict[str, str]]:
    """ベースライン CSV の部材行を読む（注意書きと合計行を除く）"""
    with path.open("r", encoding="utf-8-sig", newline="") as fp:
        lines = [line for line in fp if not line.lstrip().startswith(COMMENT_PREFIX)]
    reader = csv.DictReader(lines)
    header = tuple(reader.fieldnames or ())
    if header != COLUMNS:
        raise ValueError(
            f"{path}: 列が想定と違います。\n  期待: {COLUMNS}\n  実際: {header}"
        )
    return [row for row in reader if row["member_id"] != TOTAL_ROW_ID]


def load_baseline_total(path: Path) -> float:
    """ベースライン CSV の合計行から採用値合計を読む"""
    with path.open("r", encoding="utf-8-sig", newline="") as fp:
        lines = [line for line in fp if not line.lstrip().startswith(COMMENT_PREFIX)]
    for row in csv.DictReader(lines):
        if row["member_id"] == TOTAL_ROW_ID:
            return float(row["adopted_area"])
    raise ValueError(f"{path}: 合計行（member_id={TOTAL_ROW_ID}）がありません")


# 注意書きに書かれた「対象:」「採用値合計:」の行を読み戻すための目印。
# 文言を変えるときは _disclaimer_lines と同時に直す（片方だけ変えると下の整合テストが落ちる）
_STATED_MEMBER_COUNT = "# 対象: project_id="
_STATED_TOTAL = "# 採用値合計: "


def load_stated_header(path: Path) -> tuple[int, float]:
    """注意書きが自称している (部材数, 採用値合計) を読む

    人が読む先は注意書きで、機械が読む先は合計行。両者がずれると
    「人だけが古い数字を信じ続ける」ので、読み戻して突き合わせられるようにする。
    """
    count: int | None = None
    total: float | None = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith(_STATED_MEMBER_COUNT):
            # "# 対象: project_id=<uuid> / 157 部材 / DB=formwork_dev"
            count = int(line.split("/")[1].replace("部材", "").strip())
        elif line.startswith(_STATED_TOTAL):
            total = float(line[len(_STATED_TOTAL):].replace("m2", "").strip())
    if count is None or total is None:
        raise ValueError(
            f"{path}: 注意書きの「対象:」「採用値合計:」行が見つかりません。"
            "_disclaimer_lines の文言を変えたなら、この読み戻しも直すこと"
        )
    return count, total


# ================================================================
# 開発DBから現在値を取る
# ================================================================

async def _load_current_quantities(recalc: bool) -> list[MemberQuantity]:
    """開発DB（formwork_dev）の現在値を読む

    conftest のフィクスチャはテスト用DB（formwork_test_dev）を向いており、
    実プロジェクトはそこに居ない。エンジンはこの関数の中で作って必ず捨てる
    （モジュール共有にすると別テストのイベントループに紐づいて壊れる）。
    """
    url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(url, echo=False)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        if (make_url(url).database or "").startswith("formwork_test"):
            async with maker() as db:
                tables = (await db.execute(text(
                    "SELECT to_regclass('public.projects'), to_regclass('public.members')"
                ))).one()
                if all(table is None for table in tables):
                    pytest.skip("隔離DBに実案件の表がありません。保存済み実案件の基準比較は対象外です")
        if recalc:
            # 幾何B → 積算A の順で回す（Celery の calculate_project_geometries と同順）
            async with maker() as db:
                await recalculate(db, BASELINE_PROJECT_ID)
        async with maker() as db:
            rows = await fetch_quantities(db, BASELINE_PROJECT_ID)
            await db.rollback()  # 読むだけ。コミット経路を残さない
        return rows
    finally:
        await engine.dispose()


async def _has_any_project() -> bool:
    """開発DBにプロジェクトが1件でもあるか

    「土台だけが消えた（＝誰かが削除した）」のか「そもそも実データが無い環境」なのかを
    区別するために使う。前者は落として気づかせ、後者は skip する。
    """
    from sqlalchemy import text as _text

    url = settings.DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(url, echo=False)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with maker() as db:
            n = (await db.execute(_text("SELECT count(*) FROM projects"))).scalar_one()
            await db.rollback()
        return bool(n)
    except Exception:
        # DBに繋がらない環境では「消された」と断定できないので skip 側へ倒す
        return False
    finally:
        await engine.dispose()


def _format_member_change(change: MemberChange) -> list[str]:
    lines = [f"  * {change.label}  [{change.member_id}]"]
    for fc in change.changes:
        if fc.delta is None:
            lines.append(
                f"      {fc.column}: {fc.before or '(未計算)'} -> {fc.after or '(未計算)'}"
            )
        else:
            lines.append(f"      {fc.column}: {fc.before} -> {fc.after} ({fc.delta:+.4f})")
    return lines


def _failure_message(result: DiffResult, mode: str) -> str:
    """どの部材がどれだけ動いたかを列挙する

    「合計が違う」だけでは直せない。部材名・列・前後の値・差分を出す。
    """
    lines = [
        "",
        "=" * 72,
        f"ベースラインと現在値が一致しません（モード: {mode}）",
        f"  ベースライン: {BASELINE_CSV}",
        "=" * 72,
        "",
        f"消えた部材: {len(result.removed)} 件",
    ]
    for row in result.removed:
        lines.append(
            f"  - {row['floor_name']} {row['type']} {row['name']}"
            f"  採用値 {row['adopted_area']} m2  [{row['member_id']}]"
        )

    lines += ["", f"増えた部材: {len(result.added)} 件"]
    for row in result.added:
        lines.append(
            f"  + {row['floor_name']} {row['type']} {row['name']}"
            f"  採用値 {row['adopted_area']} m2  [{row['member_id']}]"
        )

    lines += ["", f"値が変わった部材: {len(result.changed)} 件（差分の大きい順）"]
    for change in result.changed[:MAX_LISTED_MEMBERS]:
        lines += _format_member_change(change)
    if len(result.changed) > MAX_LISTED_MEMBERS:
        lines.append(f"  ... 他 {len(result.changed) - MAX_LISTED_MEMBERS} 件（全件は下記コマンドで）")

    lines += [
        "",
        "-" * 72,
        f"採用値合計: {result.total_before:.2f} -> {result.total_after:.2f} m2 "
        f"({result.total_delta:+.2f})",
        "-" * 72,
        "この変化が意図通りなら、理由をコミットメッセージに書いた上で更新する:",
        f"  {ENV_UPDATE}=1 pytest tests/test_baseline_snapshot.py -q",
        "意図していないなら、原因は次の2つのどちらか。",
        "",
        "  (a) 直前のコード変更が数量に波及している",
        "  (b) 前回の再計算（FORMWORK_BASELINE_RECALC=1）が壊れたコードで走り、",
        "      **DBに壊れた数量が残っている**",
        "",
        "  (b) の見分け方と直し方:",
        "    再計算はDBを書き換えるため、コードを git checkout で戻しても",
        "    既定モード（保存値の読み取り）は赤のままになる。",
        "    正しいコードに戻したうえで、もう一度 FORMWORK_BASELINE_RECALC=1 で",
        "    再計算を回すとDBの値が入れ替わり、緑に戻る（約60〜80秒）。",
        "    ※ この状態で FORMWORK_BASELINE_UPDATE=1 を実行してはいけない。",
        "      壊れた値をベースラインとして固定してしまう。",
        "",
    ]
    return "\n".join(lines)


# ================================================================
# テスト
# ================================================================

class TestBaselineFileItself:
    """ベースライン CSV 自体の壊れを検出する（DB 不要）"""

    def test_baseline_file_exists_with_disclaimer(self):
        """冒頭に「正解値ではない」と書いてあること

        この一文が消えると、golden の正解値と同格に扱われ、
        誤った値を「守るべき値」として固定し続けることになる。
        """
        assert BASELINE_CSV.exists(), f"ベースラインがありません: {BASELINE_CSV}"
        head = BASELINE_CSV.read_text(encoding="utf-8-sig").splitlines()[:5]
        assert any("正解値ではない" in line for line in head), \
            "冒頭の注意書き（これは正解値ではない）が消えている"

    def test_documented_strip_command_actually_works(self):
        """注意書きに書いた `grep -v '^#'` がそのまま動くこと

        BOM が付いていると先頭行が "﻿#..." になり grep が1行目だけ落とせず、
        差分ツールが「列が想定と違う」で落ちる（実際に踏んだ）。
        手順書きと実物のずれをここで止める。
        """
        assert not BASELINE_CSV.read_bytes().startswith(b"\xef\xbb\xbf"), \
            "BOM が付いている。注意書きの grep -v '^#' が効かなくなる"
        kept = [
            line for line in BASELINE_CSV.read_text(encoding="utf-8").splitlines()
            if not line.startswith(COMMENT_PREFIX)
        ]
        assert tuple(csv.DictReader(kept).fieldnames or ()) == COLUMNS

    def test_columns_match_snapshot_tool(self):
        """列はスナップショットツールと同一。ずれたら比較軸が2本になる"""
        with BASELINE_CSV.open("r", encoding="utf-8-sig", newline="") as fp:
            lines = [ln for ln in fp if not ln.lstrip().startswith(COMMENT_PREFIX)]
        assert tuple(csv.DictReader(lines).fieldnames or ()) == COLUMNS

    def test_total_row_matches_sum_of_members(self):
        """合計行と部材行の積み上げが一致すること

        人が CSV を手で編集して部材行だけ書き換える事故（合計だけ古い）を検出する。
        """
        rows = load_baseline_rows(BASELINE_CSV)
        assert rows, "部材行が0件（ベースラインが空）"
        stated = load_baseline_total(BASELINE_CSV)
        summed = round(sum(float(r["adopted_area"]) for r in rows), 2)
        assert stated == summed, f"合計行 {stated} と部材行の積み上げ {summed} が不一致"

    def test_header_matches_total_row(self):
        """注意書きの自称値（部材数・採用値合計）が合計行と一致すること

        実害があったので足した検査。2026-08-01 時点のベースラインは
        注意書きが「157 部材 / 採用値合計 3503.16 m2」、合計行が「157 部材 / 3455.56」で、
        採用値合計だけ 159 部材時代（probe 混入時）の値が残っていた。
        人が最初に読むのは注意書きなので、ここがずれると人だけが古い数字を信じ続ける。
        既存の test_total_row_matches_sum_of_members は合計行しか見ないため素通りしていた。
        """
        stated_count, stated_total = load_stated_header(BASELINE_CSV)
        rows = load_baseline_rows(BASELINE_CSV)
        assert stated_count == len(rows), \
            f"注意書きの部材数 {stated_count} と実際の部材行 {len(rows)} が不一致"
        assert stated_total == load_baseline_total(BASELINE_CSV), \
            (f"注意書きの採用値合計 {stated_total} と合計行 "
             f"{load_baseline_total(BASELINE_CSV)} が不一致。"
             "CSV を手編集した可能性がある（更新は FORMWORK_BASELINE_UPDATE=1 で行う）")

    def test_update_history_is_written_into_csv(self):
        """更新理由（BASELINE_HISTORY）が CSV 本体に載っていること

        更新のたびに CSV は丸ごと作り直される。理由を CSV へ手で書き足す運用だと
        次の更新で消え、いずれ「なぜこの値なのか誰も言えない数字」だけが残る。
        原本をコード側に置き、書き出されていることをここで担保する。
        """
        assert BASELINE_HISTORY, "更新履歴が空（更新理由を残さない運用になっている）"
        text = BASELINE_CSV.read_text(encoding="utf-8-sig")
        missing = [line for line in BASELINE_HISTORY if f"# {line}" not in text]
        assert not missing, (
            "BASELINE_HISTORY が CSV に反映されていません（更新履歴を足したあと "
            f"{ENV_UPDATE}=1 での再生成を忘れていませんか）:\n  "
            + "\n  ".join(missing)
        )


class TestCurrentQuantitiesMatchBaseline:
    """「変えるつもりのない部材が動いた」を検知する本体"""

    async def test_no_unintended_quantity_drift(self, tmp_path: Path):
        """現在の数量がベースラインと1部材も違わないこと

        既定は保存値の読み取り。FORMWORK_BASELINE_RECALC=1 で再計算してから比較する
        （A式・B式そのものを触った時はこちらでないと変化が数字に出ない）。
        """
        recalc = os.environ.get(ENV_RECALC) == "1"
        mode = "再計算してから比較" if recalc else "保存値の読み取り"

        rows = await _load_current_quantities(recalc=recalc)
        if not rows:
            # 土台が消えると回帰の網が「無言で」消滅する（skip は緑に見える）。
            # 開発機（土台があるはずの環境）では落として気づかせ、
            # そもそも実データを持たない環境（CI等）だけ skip する。
            # 判定材料: ベースラインCSVは常に存在するので、
            # 「CSVはあるのに対象プロジェクトだけ無い」＝消されたとみなす
            if await _has_any_project():
                pytest.fail(
                    f"ベースライン対象プロジェクト {BASELINE_PROJECT_ID} が見つかりません。"
                    "DBに他のプロジェクトは存在するため、土台が削除された可能性があります。"
                    "削除された場合、この回帰の網は機能していません。"
                    "復旧するか、別プロジェクトへ土台を張り直して "
                    f"{ENV_UPDATE}=1 でベースラインを取り直してください"
                )
            pytest.skip(
                f"ベースライン対象プロジェクト {BASELINE_PROJECT_ID} が "
                f"{settings.DATABASE_URL.rsplit('/', 1)[-1]} にありません。"
                "この回帰は実プロジェクトが入っている開発機でのみ成立します"
            )

        if os.environ.get(ENV_UPDATE) == "1":
            write_baseline(rows, BASELINE_CSV)
            pytest.skip(
                f"{ENV_UPDATE}=1 のためベースラインを更新しました "
                f"（{len(rows)} 部材 / 合計 {total_adopted_area(rows):.2f} m2）。"
                "更新理由を必ずコミットメッセージに残してください"
            )

        current_csv = tmp_path / "current.csv"
        write_csv(rows, current_csv)
        baseline_csv = tmp_path / "baseline_stripped.csv"
        strip_comments(BASELINE_CSV, baseline_csv)

        # 比較そのものは差分ツールに任せる。判定ロジックを2箇所に持たないため
        result = diff_snapshots(baseline_csv, current_csv)

        assert not result.has_diff, _failure_message(result, mode)
