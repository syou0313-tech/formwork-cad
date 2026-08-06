"""寸法オラクル照合（S7・2026-08-06）のテスト

固定する仕様:
- JWW は MFC 長さ前置き文字列走査（cp932）で文字要素だけを読む（図形は読まない）
- DXF は TEXT/MTEXT/DIMENSION の文字だけを読む
- 寸法数値は「文字列全体が数値」のみ採用（"W40" の 40 を拾わない）
- 照合候補 = 階×軸の隣接スパン＋両端全長＋anchors 全長（全ペア間距離にしない）
- 一致しない入力値は entered_not_in_cad（±200mm の近傍CAD値をサジェスト）
- 図面にあるが入力に無い寸法は cad_only_candidates（1,000mm以上・2回以上）
- API はステートレス（DB・ディスクに書かない）・org 分離・JWW/DXF 以外は 400

背景: 実案件で通り芯寸法7箇所の誤読（25〜50mm）を検出できた唯一の方法の製品化。
実JWW（469KB）での受入基準（誤読7件全件検出）は機密図面のためリポジトリに置かず、
docs/verification/2026-08-06-s7-dimension-oracle/ の実測記録で担保する。
"""
import io
from uuid import uuid4

import pytest
from httpx import AsyncClient

from src.db.models import Drawing, Floor, Grid, Member, Project
from src.services.dimension_oracle_service import DimensionOracleService as S


def mfc(s: str) -> bytes:
    """MFC CArchive の長さ前置き文字列（cp932）を作る"""
    body = s.encode("cp932")
    assert len(body) < 255
    return bytes([len(body)]) + body


def synthetic_jww(*texts: str) -> bytes:
    """JWWマジック＋バイナリノイズ＋長さ前置き文字列列のミニチュア"""
    noise = bytes([0x00, 0x01, 0xFE, 0xFA, 0x80, 0x00])
    out = b"JwwData." + noise
    for t in texts:
        out += mfc(t) + noise
    return out


# ------------------------------------------------------------------
# 数値正規化
# ------------------------------------------------------------------

class TestToDimValue:
    @pytest.mark.parametrize("raw,expected", [
        ("9,800", 9800),
        ("3700", 3700),
        ("９，８００", 9800),          # 全角
        ("φ600", 600),                 # 開口・マンホール系の前置き
        ("600mm", 600),
        ("=2,550", 2550),
        ("12,345", 12345),
        ("9,800.5", 9801),             # 丸めて mm 整数
    ])
    def test_accepts_dimension_strings(self, raw, expected):
        assert S.to_dim_value(raw) == expected

    @pytest.mark.parametrize("raw", [
        "W40",        # 符号の数字は拾わない（部分一致にしない）
        "S-201",
        "X5",
        "9,80",       # 桁区切りが不正
        "3.5",        # 100mm 未満
        "50",         # 100mm 未満
        "250000",     # 200,000mm 超
        "通り芯",
        "",
        "2025.06.17",  # 日付
    ])
    def test_rejects_non_dimension_strings(self, raw):
        assert S.to_dim_value(raw) is None


# ------------------------------------------------------------------
# JWW 走査
# ------------------------------------------------------------------

class TestJwwScan:
    def test_extracts_length_prefixed_strings(self):
        data = synthetic_jww("9,800", "通り芯X5", "9,800", "3,700")
        strings = S.scan_jww_strings(data)
        assert strings.count("9,800") == 2
        assert "通り芯X5" in strings
        assert "3,700" in strings

    def test_skips_undecodable_and_control_chunks(self):
        # 長さバイトの直後に cp932 で壊れる列・制御文字列を置いても拾わない
        data = b"JwwData." + bytes([5, 0x81, 0x00, 0x41, 0x42, 0x43]) \
            + bytes([4, 0x09, 0x41, 0x42, 0x43]) + mfc("4,600")
        strings = S.scan_jww_strings(data)
        assert "4,600" in strings
        assert all("\t" not in s for s in strings)

    def test_detect_format_by_magic_and_extension(self):
        assert S.detect_format(synthetic_jww("100"), "") == "jww"
        assert S.detect_format(b"\x00\x01", "drawing.JWW") == "jww"
        assert S.detect_format(b"  0\nSECTION\n", "plan.dxf") == "dxf"
        assert S.detect_format(b"%PDF-1.4", "plan.pdf") is None


# ------------------------------------------------------------------
# DXF 抽出
# ------------------------------------------------------------------

class TestDxfExtract:
    def _dxf_bytes(self, tmp_path, texts, mtexts=()):
        import ezdxf
        doc = ezdxf.new()
        msp = doc.modelspace()
        for t in texts:
            msp.add_text(t)
        for t in mtexts:
            msp.add_mtext(t)
        path = tmp_path / "oracle.dxf"
        doc.saveas(path)
        return path.read_bytes()

    def test_extracts_text_and_mtext(self, tmp_path):
        data = self._dxf_bytes(tmp_path, ["9,800", "W40"], mtexts=["3,700"])
        values, meta = S.collect_cad_values(data, "oracle.dxf")
        assert values[9800] == 1
        assert values[3700] == 1
        assert 40 not in values          # 符号 "W40" は数値化されない
        assert meta["format"] == "dxf"

    def test_unsupported_format_raises(self):
        with pytest.raises(ValueError):
            S.collect_cad_values(b"%PDF-1.4 xxxx", "plan.pdf")


# ------------------------------------------------------------------
# 照合（DB 統合）
# ------------------------------------------------------------------

async def _seed_project(db, org, user, *, grids_by_floor):
    """grids_by_floor: {floor_name: [(axis, label, coord), ...]}"""
    project = Project(id=uuid4(), organization_id=org.id,
                      name=f"寸法照合_{uuid4().hex[:6]}", created_by=user.id)
    db.add(project)
    for floor_name, grid_defs in grids_by_floor.items():
        floor = Floor(id=uuid4(), project_id=project.id,
                      name=floor_name, elevation=0.0)
        db.add(floor)
        member = Member(id=uuid4(), floor_id=floor.id, type="WAL",
                        name=f"W-{floor_name}", width=3.0, depth=0.2,
                        height=2.5, pos_x=0, pos_y=0, pos_z=1.25)
        db.add(member)
        for axis, label, coord in grid_defs:
            db.add(Grid(id=uuid4(), floor_id=floor.id, axis_type=axis,
                        label=label, coordinate=coord))
    await db.commit()
    return project


# 実案件の棟X軸を模した通り芯: X6-X7 を 3,875（誤読相当）で入力
WRONG_GRIDS = [("X", "X5", 0.0), ("X", "X6", 3.7), ("X", "X7", 7.575)]
# CAD 側の正値（3,700 / 3,900 / 7,600）＋入力に無い寸法 4,600
CAD_TEXTS = ["3,700", "3,700", "3,900", "7,600", "4,600", "4,600", "W40"]


class TestCheckIntegration:
    async def test_misread_is_flagged_with_suggestion(
            self, async_db_session, test_organization, test_user):
        project = await _seed_project(
            async_db_session, test_organization, test_user,
            grids_by_floor={"1F": WRONG_GRIDS})
        result = await S.check(async_db_session, project.id,
                               synthetic_jww(*CAD_TEXTS), "site.jww")

        matched_values = {m["value_mm"] for m in result["matched"]}
        assert 3700 in matched_values, "正しい入力スパンが一致扱いになっていない"

        flagged = {r["value_mm"]: r for r in result["entered_not_in_cad"]}
        # X6-X7 の誤読相当 3,875 と、それに引きずられた全長 7,575 の両方が挙がる
        assert 3875 in flagged, "誤読相当の隣接スパンが検出されていない"
        assert 7575 in flagged, "誤読が全長にも波及することを検出できていない"
        near = [n["value_mm"] for n in flagged[3875]["nearest"]]
        assert 3900 in near, "±200mm の近傍正値がサジェストされていない"

        cad_only = {c["value_mm"] for c in result["cad_only_candidates"]}
        assert 4600 in cad_only, "図面にあるが入力に無い寸法が挙がっていない"
        assert result["caveat"], "方式の限界の明記が消えている"

    async def test_multi_floor_same_grid_is_merged(
            self, async_db_session, test_organization, test_user):
        """棟の pit/1F/R階 が同じ通り芯を持つ場合、候補は1件に畳まれる"""
        project = await _seed_project(
            async_db_session, test_organization, test_user,
            grids_by_floor={"pit": WRONG_GRIDS, "1F": WRONG_GRIDS,
                            "R階": WRONG_GRIDS})
        result = await S.check(async_db_session, project.id,
                               synthetic_jww(*CAD_TEXTS), "site.jww")
        rows_3875 = [r for r in result["entered_not_in_cad"]
                     if r["value_mm"] == 3875]
        assert len(rows_3875) == 1, "階をまたぐ同一スパンが畳まれていない"
        assert sorted(rows_3875[0]["floors"]) == ["1F", "R階", "pit"]

    async def test_correct_grids_have_no_flags(
            self, async_db_session, test_organization, test_user):
        """全スパンが CAD と一致すれば誤読候補ゼロ"""
        project = await _seed_project(
            async_db_session, test_organization, test_user,
            grids_by_floor={"1F": [("X", "X5", 0.0), ("X", "X6", 3.7),
                                   ("X", "X7", 7.6)]})
        result = await S.check(async_db_session, project.id,
                               synthetic_jww(*CAD_TEXTS), "site.jww")
        assert result["entered_not_in_cad"] == []
        assert {m["value_mm"] for m in result["matched"]} == {3700, 3900, 7600}


# ------------------------------------------------------------------
# API
# ------------------------------------------------------------------

class TestApi:
    async def _project(self, db, org, user):
        return await _seed_project(db, org, user,
                                   grids_by_floor={"1F": WRONG_GRIDS})

    async def test_upload_check_returns_result(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project = await self._project(async_db_session, test_organization,
                                      test_user)
        client.cookies.update(auth_cookies)
        r = await client.post(
            f"/api/projects/{project.id}/dimension-oracle/check",
            files={"file": ("site.jww", synthetic_jww(*CAD_TEXTS),
                            "application/octet-stream")})
        assert r.status_code == 200, r.text
        payload = r.json()
        assert payload["meta"]["format"] == "jww"
        assert any(row["value_mm"] == 3875
                   for row in payload["entered_not_in_cad"])

    async def test_requires_exactly_one_source(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project = await self._project(async_db_session, test_organization,
                                      test_user)
        client.cookies.update(auth_cookies)
        r = await client.post(
            f"/api/projects/{project.id}/dimension-oracle/check")
        assert r.status_code == 400
        r2 = await client.post(
            f"/api/projects/{project.id}/dimension-oracle/check",
            data={"drawing_id": str(uuid4())},
            files={"file": ("a.jww", synthetic_jww("100"),
                            "application/octet-stream")})
        assert r2.status_code == 400

    async def test_pdf_upload_is_rejected_with_guidance(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project = await self._project(async_db_session, test_organization,
                                      test_user)
        client.cookies.update(auth_cookies)
        r = await client.post(
            f"/api/projects/{project.id}/dimension-oracle/check",
            files={"file": ("plan.pdf", b"%PDF-1.4 fake",
                            "application/pdf")})
        assert r.status_code == 400
        # HTTPException は統一フォーマット {"error": {"message": ...}} で返る
        assert "JWW / DXF" in r.json()["error"]["message"]

    async def test_other_org_project_is_404(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, other_organization, other_user,
            auth_cookies):
        other_project = await _seed_project(
            async_db_session, other_organization, other_user,
            grids_by_floor={"1F": WRONG_GRIDS})
        client.cookies.update(auth_cookies)
        r = await client.post(
            f"/api/projects/{other_project.id}/dimension-oracle/check",
            files={"file": ("a.jww", synthetic_jww("100"),
                            "application/octet-stream")})
        assert r.status_code == 404

    async def test_stored_drawing_dxf_can_be_checked(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies, tmp_path):
        import ezdxf
        project = await self._project(async_db_session, test_organization,
                                      test_user)
        doc = ezdxf.new()
        for t in CAD_TEXTS:
            doc.modelspace().add_text(t)
        path = tmp_path / "stored.dxf"
        doc.saveas(path)
        drawing = Drawing(id=uuid4(), project_id=project.id,
                          filename="stored.dxf",
                          mime="application/octet-stream",
                          size_bytes=path.stat().st_size, page_count=1,
                          path=str(path))
        async_db_session.add(drawing)
        await async_db_session.commit()

        client.cookies.update(auth_cookies)
        r = await client.post(
            f"/api/projects/{project.id}/dimension-oracle/check",
            data={"drawing_id": str(drawing.id)})
        assert r.status_code == 200, r.text
        assert r.json()["meta"]["format"] == "dxf"

    async def test_check_is_stateless(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """照合を実行しても grids / operation_logs に一切書かれない"""
        from sqlalchemy import text as sql_text
        project = await self._project(async_db_session, test_organization,
                                      test_user)

        async def counts():
            grid_count = (await async_db_session.execute(sql_text(
                "SELECT count(*) FROM grids"))).scalar()
            log_count = (await async_db_session.execute(sql_text(
                "SELECT count(*) FROM operation_logs"))).scalar()
            return grid_count, log_count

        before = await counts()
        client.cookies.update(auth_cookies)
        r = await client.post(
            f"/api/projects/{project.id}/dimension-oracle/check",
            files={"file": ("site.jww", synthetic_jww(*CAD_TEXTS),
                            "application/octet-stream")})
        assert r.status_code == 200
        assert await counts() == before, "ステートレス契約が破れている"
