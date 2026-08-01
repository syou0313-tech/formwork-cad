"""数量スナップショット／差分ツールの回帰テスト（段階0-1）

固定する仕様:
1. CSV の列名と並び順が固定であること
   （列を足す・並べ替えると過去のスナップショットと突合できなくなり、
     「変える前後の比較」という道具の存在意義が消える）
2. 丸め桁が固定であること
   採用値 = 小数2桁の JIS Z 8401 四捨五入（契約数量の精度・API と同一）
   A式/B式の生値 = 小数4桁の固定表記（採用値に出ない微差を追うため）
3. 採用値の確定規則が読込ハイブリッド（ロック > 幾何B > 積算A）と一致すること
4. --read-only 相当の読み取りが members / calculation_reasons を1行も書き換えないこと
   ※ members には updated_at 列が無い（information_schema で確認済み）。
     代わりに PostgreSQL のシステム列 xmin（その行を最後に更新したトランザクションID）を
     使う。UPDATE が1件でも走れば xmin が変わるため、updated_at より厳密に検知できる。
     calculation_reasons は created_at があるので行数＋最大 created_at で見る。
5. 差分ツールが「消えた／増えた／変わった」を区別し、差分ありで終了コード1を返すこと
"""
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from scripts.quantity_diff import (
    compare,
    diff_snapshots,
    format_report,
    main as diff_main,
    read_total,
)
from scripts.quantity_snapshot import (
    ADOPTED_DIGITS,
    COLUMNS,
    RAW_DIGITS,
    TOTAL_ROW_ID,
    MemberQuantity,
    fetch_quantities,
    main as snapshot_main,
    total_adopted_area,
    write_csv,
)
from src.db.models import Floor, Member, Organization, Project


# ================================================================
# 1. CSV の形（列・丸め桁）— DB 不要
# ================================================================

def test_columns_are_frozen():
    """CSV の列名と並び順は固定。変更＝過去スナップショットとの互換性喪失"""
    assert COLUMNS == (
        "member_id",
        "name",
        "type",
        "floor_name",
        "formwork_area",
        "formwork_area_sfcgal",
        "adopted_area",
        "area_source",
        "formwork_type",
        "location_type",
    )


def test_rounding_digits_are_frozen():
    """丸め桁の固定: 採用値2桁（契約精度）/ 生値4桁"""
    assert ADOPTED_DIGITS == 2
    assert RAW_DIGITS == 4


def _row(member_id: str, adopted: float, a: float | None = None,
         b: float | None = None, name: str = "C1", type_: str = "COL",
         floor: str = "1F", source: str = "geometry_b") -> MemberQuantity:
    return MemberQuantity(
        member_id=member_id, name=name, type=type_, floor_name=floor,
        formwork_area=a, formwork_area_sfcgal=b, adopted_area=adopted,
        area_source=source, formwork_type="NORMAL", location_type="ABOVE_GROUND",
    )


def test_csv_number_formatting_is_fixed(tmp_path: Path):
    """数値は桁を固定した文字列で書く（0.1 と 0.10 を別物にしないため）"""
    out = tmp_path / "snap.csv"
    write_csv([_row("m1", 13.3, a=13.3, b=13.3)], out)

    lines = out.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == ",".join(COLUMNS)
    assert lines[1] == "m1,C1,COL,1F,13.3000,13.3000,13.30,geometry_b,NORMAL,ABOVE_GROUND"


def test_csv_unclculated_stays_empty(tmp_path: Path):
    """未計算(NULL)は空文字。0埋めすると計算漏れが「数量ゼロの部材」に化ける"""
    out = tmp_path / "snap.csv"
    write_csv([_row("m1", 5.0, a=5.0, b=None)], out)

    cells = out.read_text(encoding="utf-8-sig").splitlines()[1].split(",")
    assert cells[COLUMNS.index("formwork_area_sfcgal")] == ""


def test_csv_has_total_row(tmp_path: Path):
    """合計行を必ず出す。member_id は TOTAL 固定で部材行と区別できる"""
    out = tmp_path / "snap.csv"
    write_csv([_row("m1", 10.01, a=10.01, b=10.01), _row("m2", 20.02, a=20.02, b=20.02)], out)

    last = out.read_text(encoding="utf-8-sig").splitlines()[-1].split(",")
    assert last[0] == TOTAL_ROW_ID
    assert last[COLUMNS.index("adopted_area")] == "30.03"


def test_total_is_per_member_round_then_sum():
    """合計は「部材単位で丸めた値の和」。先に合計してから丸めると API と 0.01 ずれる"""
    rows = [_row("m1", 0.005), _row("m2", 0.005)]  # 部材側は既に丸め済みの値が入る
    assert total_adopted_area(rows) == 0.01


def test_total_uses_round_half_up():
    """JIS Z 8401（ROUND_HALF_UP）。銀行丸めだと 0.125 → 0.12 になり契約数量が変わる"""
    assert total_adopted_area([_row("m1", 1.005), _row("m2", 0.0)]) == 1.01


# ================================================================
# 2. 採用値の確定規則と読み取りの副作用（DB 使用）
# ================================================================

@pytest.fixture
async def project_with_members(async_db_session: AsyncSession) -> Project:
    """採用規則の3系統（ロック / 幾何B / 積算A）を1つずつ持つ最小プロジェクト"""
    org = Organization(id=uuid4(), name="テスト株式会社", slug=f"snap-{uuid4()}")
    async_db_session.add(org)
    await async_db_session.flush()

    project = Project(id=uuid4(), name="数量スナップショット検証", organization_id=org.id)
    async_db_session.add(project)
    await async_db_session.flush()

    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    async_db_session.add(floor)
    await async_db_session.flush()

    async_db_session.add_all([
        # ロック部材: 人間確定値（formwork_area）が最優先。B があっても採らない
        Member(id=uuid4(), floor_id=floor.id, type="COL", name="C-locked",
               width=0.6, height=3.0, depth=0.6,
               formwork_area=10.0, formwork_area_sfcgal=99.0, is_locked=True),
        # コア型（HYBRID_B_TYPES）: 幾何B を採る
        Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W-hybrid",
               width=5.0, height=3.0, depth=0.2,
               formwork_area=20.0, formwork_area_sfcgal=21.005),
        # コア型だが B 未計算: A へフォールバック（数量欠損を出さない）
        Member(id=uuid4(), floor_id=floor.id, type="SLB", name="S-fallback",
               width=4.0, height=0.15, depth=4.0,
               formwork_area=16.0, formwork_area_sfcgal=None),
        # 特殊型枠（コア型外）: 常に積算A
        Member(id=uuid4(), floor_id=floor.id, type="MIZ", name="MIZ-1",
               width=1.0, height=1.0, depth=1.0,
               formwork_area=3.0, formwork_area_sfcgal=88.0),
        # 削除済みは母集団から除外（エディタ表示・API と同じ母集団に揃える）
        Member(id=uuid4(), floor_id=floor.id, type="COL", name="C-deleted",
               width=0.6, height=3.0, depth=0.6,
               formwork_area=777.0, is_deleted=True),
    ])
    await async_db_session.commit()
    return project


class TestAdoptionRule:
    """採用値＝読込ハイブリッド（ロック > 幾何B > 積算A）"""

    async def test_sources_and_values(
        self, async_db_session: AsyncSession, project_with_members: Project
    ):
        rows = await fetch_quantities(async_db_session, project_with_members.id)
        by_name = {r.name: r for r in rows}

        assert set(by_name) == {"C-locked", "W-hybrid", "S-fallback", "MIZ-1"}, \
            "削除済み部材は集計母集団に入れない"

        assert by_name["C-locked"].area_source == "locked"
        assert by_name["C-locked"].adopted_area == 10.0

        assert by_name["W-hybrid"].area_source == "geometry_b"
        assert by_name["W-hybrid"].adopted_area == 21.01  # 21.005 → ROUND_HALF_UP

        assert by_name["S-fallback"].area_source == "estimation_a"
        assert by_name["S-fallback"].adopted_area == 16.0

        assert by_name["MIZ-1"].area_source == "estimation_a"
        assert by_name["MIZ-1"].adopted_area == 3.0

    async def test_total_matches_sum_of_adopted(
        self, async_db_session: AsyncSession, project_with_members: Project
    ):
        rows = await fetch_quantities(async_db_session, project_with_members.id)
        # 10.00 + 21.01 + 16.00 + 3.00。素の float 加算は 50.010000000000005 になるため、
        # 合計側で jis_round(2) を掛けて 50.01 に確定するのが正しい挙動
        assert total_adopted_area(rows) == 50.01


class TestReadOnlyHasNoSideEffects:
    """読み取りが1行も書き換えないこと（測る道具が対象を変えたら測定にならない）"""

    @staticmethod
    async def _fingerprint(db: AsyncSession, project_id) -> tuple:
        """members は xmin（最終更新トランザクションID）、reasons は件数＋最大 created_at"""
        members = (await db.execute(text("""
            SELECT m.id::text AS id, m.xmin::text AS xmin
            FROM members m JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
            ORDER BY m.id
        """), {"pid": project_id})).fetchall()
        reasons = (await db.execute(text("""
            SELECT count(*) AS cnt, max(created_at) AS latest
            FROM calculation_reasons WHERE project_id = :pid
        """), {"pid": project_id})).one()
        return (
            [(r.id, r.xmin) for r in members],
            reasons.cnt,
            reasons.latest,
        )

    async def test_fetch_does_not_modify_rows(
        self, async_db_session: AsyncSession, project_with_members: Project, tmp_path: Path
    ):
        pid = project_with_members.id
        before = await self._fingerprint(async_db_session, pid)

        rows = await fetch_quantities(async_db_session, pid)
        write_csv(rows, tmp_path / "snap.csv")
        await async_db_session.commit()  # 書込があればここで確定してしまう＝検知できる

        after = await self._fingerprint(async_db_session, pid)

        assert after[0] == before[0], "members の行数または xmin が変化した（=UPDATE が走った）"
        assert after[1] == before[1], "calculation_reasons の行数が変化した"
        assert after[2] == before[2], "calculation_reasons の最終 created_at が変化した"


# ================================================================
# 3. 差分ツール
# ================================================================

class TestQuantityDiff:

    def test_classifies_removed_added_changed(self):
        """消えた／増えた／変わった を混ぜない（混ぜると原因が特定できない）"""
        before = {
            "keep": {"member_id": "keep", "name": "C1", "type": "COL", "floor_name": "1F",
                     "formwork_area": "10.0000", "formwork_area_sfcgal": "10.0000",
                     "adopted_area": "10.00", "area_source": "geometry_b",
                     "formwork_type": "NORMAL", "location_type": "ABOVE_GROUND"},
            "gone": {"member_id": "gone", "name": "W1", "type": "WAL", "floor_name": "1F",
                     "formwork_area": "5.0000", "formwork_area_sfcgal": "5.0000",
                     "adopted_area": "5.00", "area_source": "geometry_b",
                     "formwork_type": "NORMAL", "location_type": "ABOVE_GROUND"},
        }
        after = {
            "keep": {**before["keep"], "adopted_area": "9.50", "formwork_area_sfcgal": "9.5000"},
            "new": {**before["gone"], "member_id": "new", "name": "W2"},
        }

        removed, added, changed = compare(before, after)

        assert [r["member_id"] for r in removed] == ["gone"]
        assert [r["member_id"] for r in added] == ["new"]
        assert len(changed) == 1
        assert changed[0].member_id == "keep"
        assert changed[0].adopted_delta == -0.5

    def test_null_to_zero_is_a_change(self):
        """未計算(空) → 0.0000 は数値差ゼロでも変化として扱う（意味が違う）"""
        base = {"member_id": "m1", "name": "S1", "type": "SLB", "floor_name": "1F",
                "formwork_area": "0.0000", "formwork_area_sfcgal": "",
                "adopted_area": "0.00", "area_source": "estimation_a",
                "formwork_type": "NORMAL", "location_type": "ABOVE_GROUND"}
        _, _, changed = compare({"m1": base}, {"m1": {**base, "formwork_area_sfcgal": "0.0000"}})

        assert len(changed) == 1
        assert changed[0].changes[0].column == "formwork_area_sfcgal"

    def test_identical_snapshots_exit_zero(self, tmp_path: Path):
        """同じ内容なら差分0件・終了コード0（再現性チェックに使う経路）"""
        rows = [_row("m1", 13.3, a=13.3, b=13.3), _row("m2", 4.44, a=4.44, b=4.44)]
        a, b = tmp_path / "a.csv", tmp_path / "b.csv"
        write_csv(rows, a)
        write_csv(rows, b)

        result = diff_snapshots(a, b)
        assert not result.has_diff
        assert result.total_before == result.total_after == 17.74
        assert diff_main([str(a), str(b)]) == 0

    def test_difference_exits_one(self, tmp_path: Path):
        """差分があれば終了コード1（CI/テストから機械判定できる）"""
        a, b = tmp_path / "a.csv", tmp_path / "b.csv"
        write_csv([_row("m1", 13.3, a=13.3, b=13.3)], a)
        write_csv([_row("m1", 12.3, a=12.3, b=12.3)], b)

        assert diff_main([str(a), str(b)]) == 1

    def test_rejects_csv_with_different_columns(self, tmp_path: Path):
        """列が違う CSV は比較軸が違う。黙って誤った差分を出さず落とす"""
        bad = tmp_path / "bad.csv"
        bad.write_text("member_id,adopted_area\nm1,1.00\n", encoding="utf-8")
        good = tmp_path / "good.csv"
        write_csv([_row("m1", 1.0, a=1.0, b=1.0)], good)

        with pytest.raises(ValueError):
            diff_snapshots(good, bad)
        assert diff_main([str(good), str(bad)]) == 2

    @staticmethod
    def _rewrite_total(path: Path, adopted: str) -> None:
        """合計行の採用値だけを書き換える（手編集・切り詰め書き込みで実際に起きる形）"""
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        cells = lines[-1].split(",")
        cells[COLUMNS.index("adopted_area")] = adopted
        lines[-1] = ",".join(cells)
        path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8-sig")

    def test_total_only_change_is_a_diff(self, tmp_path: Path):
        """部材行が同一でも合計行が動いていたら差分あり・終了コード1

        「採用値合計 3503.16 -> 9999.99 と表示しながら差分なし」で終了コード0を返すと、
        金額直結のゲートが自己矛盾した結論を出す（2026-08-01 実測で発生）。
        """
        a, b = tmp_path / "a.csv", tmp_path / "b.csv"
        rows = [_row("m1", 10.0, a=10.0, b=10.0)]
        write_csv(rows, a)
        write_csv(rows, b)
        self._rewrite_total(b, "9999.99")

        result = diff_snapshots(a, b)
        assert result.changed == [] and result.removed == [] and result.added == []
        assert result.total_delta == pytest.approx(9989.99)
        assert result.has_diff, "合計だけが動いた変化を見逃している"
        assert "差分あり" in format_report(result, a, b), \
            "レポート本文と最終判定が食い違っている"
        assert diff_main([str(a), str(b)]) == 1

    def test_total_difference_respects_tolerance(self, tmp_path: Path):
        """許容値は合計差にも同じ基準で効く（部材差と合計差で基準を2本にしない）"""
        a, b = tmp_path / "a.csv", tmp_path / "b.csv"
        rows = [_row("m1", 10.0, a=10.0, b=10.0)]
        write_csv(rows, a)
        write_csv(rows, b)
        self._rewrite_total(b, "10.01")

        assert not diff_snapshots(a, b, tolerance=0.02).has_diff
        assert diff_snapshots(a, b, tolerance=0.005).has_diff

    def test_total_fallback_uses_round_half_up(self, tmp_path: Path):
        """合計行が無い CSV の積み上げも JIS 丸め（銀行丸めだと 2.675 → 2.67 になる）"""
        path = tmp_path / "no_total.csv"
        path.write_text(
            ",".join(COLUMNS) + "\r\n"
            "m1,C1,COL,1F,1.3400,1.3400,1.34,geometry_b,NORMAL,ABOVE_GROUND\r\n"
            "m2,C2,COL,1F,1.3350,1.3350,1.335,geometry_b,NORMAL,ABOVE_GROUND\r\n",
            encoding="utf-8-sig",
        )
        assert read_total(path) == 2.68


# ================================================================
# 4. CLI（quantity_snapshot.main）— 特に --recalc の安全装置
# ================================================================

class TestSnapshotCli:
    """--recalc は保存済みの契約数量を不可逆に上書きする。その手前の門を固定する"""

    @staticmethod
    def _use_test_db(monkeypatch, async_session_factory) -> None:
        """main が開くセッションをテスト用DBへ向ける（既定は開発DBを見に行くため）"""
        monkeypatch.setattr("src.db.session.async_session_maker", async_session_factory)

    async def test_read_only_writes_csv_and_exits_zero(
        self, monkeypatch, async_session_factory, project_with_members: Project,
        tmp_path: Path,
    ):
        """既定（読込専用）は現在値をCSVに書いて終了コード0"""
        self._use_test_db(monkeypatch, async_session_factory)
        out = tmp_path / "snap.csv"

        assert await snapshot_main([str(project_with_members.id), "-o", str(out)]) == 0
        assert read_total(out) == 50.01

    async def test_unknown_project_exits_two(
        self, monkeypatch, async_session_factory, tmp_path: Path,
    ):
        """部材が0件（存在しないID）は終了コード2。空CSVを作って「数量ゼロ」に化けさせない"""
        self._use_test_db(monkeypatch, async_session_factory)
        out = tmp_path / "snap.csv"

        assert await snapshot_main([str(uuid4()), "-o", str(out)]) == 2
        assert not out.exists()

    async def test_read_only_and_recalc_cannot_be_combined(self, tmp_path: Path):
        """取り違え防止。--read-only と --recalc の同時指定は argparse が落とす"""
        with pytest.raises(SystemExit):
            await snapshot_main([str(uuid4()), "-o", str(tmp_path / "x.csv"),
                                 "--read-only", "--recalc"])

    async def test_recalc_without_yes_does_not_touch_db(
        self, monkeypatch, async_session_factory, project_with_members: Project,
        tmp_path: Path,
    ):
        """--yes が無ければ再計算しない（不可逆な上書きを黙って始めない）"""
        self._use_test_db(monkeypatch, async_session_factory)
        called: list[str] = []

        async def fake_recalc(db, project_id):
            called.append(str(project_id))
            return {"spatial": {}, "estimation_total": 0.0}

        monkeypatch.setattr("scripts.quantity_snapshot.recalculate", fake_recalc)
        backup_dir = tmp_path / "backups"

        rc = await snapshot_main([
            str(project_with_members.id), "-o", str(tmp_path / "snap.csv"),
            "--recalc", "--backup-dir", str(backup_dir),
        ])

        assert rc == 2
        assert called == [], "確認なしで再計算が走った"
        assert not backup_dir.exists()

    async def test_recalc_backs_up_current_values_before_recalculating(
        self, monkeypatch, async_session_factory, project_with_members: Project,
        tmp_path: Path,
    ):
        """再計算に入る時点で、上書き前の値が永続ファイルとして残っていること

        退避が再計算の「後」だと、上書きされた値を退避することになり意味が無い。
        順序そのものを固定するため、再計算の中から退避先を覗いて検証する。
        """
        self._use_test_db(monkeypatch, async_session_factory)
        backup_dir = tmp_path / "backups"
        seen: dict[str, list[Path]] = {}

        async def fake_recalc(db, project_id):
            seen["files"] = sorted(backup_dir.glob("*.csv"))
            return {"spatial": {"formwork_updated": 0, "execution_time_ms": 0},
                    "estimation_total": 0.0}

        monkeypatch.setattr("scripts.quantity_snapshot.recalculate", fake_recalc)
        out = tmp_path / "after.csv"

        rc = await snapshot_main([
            str(project_with_members.id), "-o", str(out),
            "--recalc", "--yes", "--backup-dir", str(backup_dir),
        ])

        assert rc == 0
        assert len(seen["files"]) == 1, "再計算開始時点で退避ファイルが無い（順序が逆）"
        backup = seen["files"][0]
        assert backup.name.startswith(str(project_with_members.id))
        assert "before-recalc" in backup.name
        # 退避内容が再計算前の保存値そのものであること（差分ツールで突合できる形）
        assert read_total(backup) == 50.01

    async def test_recalc_on_unknown_project_does_not_recalculate(
        self, monkeypatch, async_session_factory, tmp_path: Path,
    ):
        """退避すべき値が取れない（部材0件）なら再計算に進まない"""
        self._use_test_db(monkeypatch, async_session_factory)
        called: list[str] = []

        async def fake_recalc(db, project_id):
            called.append(str(project_id))
            return {"spatial": {}, "estimation_total": 0.0}

        monkeypatch.setattr("scripts.quantity_snapshot.recalculate", fake_recalc)

        rc = await snapshot_main([
            str(uuid4()), "-o", str(tmp_path / "snap.csv"),
            "--recalc", "--yes", "--backup-dir", str(tmp_path / "backups"),
        ])

        assert rc == 2
        assert called == []
