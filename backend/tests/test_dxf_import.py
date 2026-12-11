"""S1-4: DXF インポート実証テスト

テスト用 DXF フィクスチャ（test_simple.dxf）を使って
ImportService.parse_dxf の E2E パスを検証する。

フィクスチャ構成:
  - COL レイヤー: 柱2本（600x600mm）
  - WALL レイヤー: 壁1枚（200x6400mm）
  - BEAM レイヤー: 梁1本（350x7600mm）
  - SLB レイヤー: スラブ1枚（7000x4000mm）
  - TEXT レイヤー: テキスト1個（スキップ対象）
"""
import io
import os
from uuid import uuid4

import ezdxf
import pytest
from ezdxf import units

from src.db.models import Floor, Organization, Project, User
from src.services.import_service import ImportService
from src.services.member_input_requirements import missing_required_dimensions

FIXTURE_PATH = os.path.join(os.path.dirname(__file__), 'fixtures', 'test_simple.dxf')


@pytest.fixture
def dxf_content():
    """テスト用DXFファイルのバイナリ"""
    with open(FIXTURE_PATH, 'rb') as f:
        content = f.read()
    # この旧fixtureは座標をmmで作った一方、$INSUNITSだけm(6)になっている。
    # 単位対応の回帰テストが実データの意味どおりになるよう、読込時だけmm(4)へ正す。
    return content.replace(b"$INSUNITS\n 70\n6\n", b"$INSUNITS\n 70\n4\n", 1)


def _doc_bytes(doc) -> bytes:
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode(doc.encoding or "utf-8")


@pytest.fixture
def project_id():
    return uuid4()


@pytest.fixture
def floor_id():
    return uuid4()


class TestDxfParseBasic:
    """DXF パース基本テスト"""

    def test_parse_returns_members(self, dxf_content, project_id, floor_id):
        """パース結果が空でないこと"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        assert len(result) > 0

    def test_member_count(self, dxf_content, project_id, floor_id):
        """5エンティティ中、TEXTはスキップされるので4部材"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        # COL x 2 + WALL x 1 + BEAM x 1 + SLB x 1 = 5
        assert len(result) == 5

    def test_text_layer_skipped(self, dxf_content, project_id, floor_id):
        """TEXTレイヤーのエンティティはスキップ"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        names = [m['name'] for m in result]
        assert not any('TEXT' in n for n in names)


class TestDxfLayerMapping:
    """レイヤー → 部材型マッピングの検証"""

    def test_column_type_mapping(self, dxf_content, project_id, floor_id):
        """COL レイヤー → COL（柱）タイプ"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        columns = [m for m in result if m['type'] == 'COL']
        assert len(columns) == 2

    def test_wall_type_mapping(self, dxf_content, project_id, floor_id):
        """WALL レイヤー → WAL（壁）タイプ"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        walls = [m for m in result if m['type'] == 'WAL']
        assert len(walls) == 1

    def test_beam_type_mapping(self, dxf_content, project_id, floor_id):
        """BEAM レイヤー → GIR（大梁）タイプ"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        beams = [m for m in result if m['type'] == 'GIR']
        assert len(beams) == 1

    def test_slab_type_mapping(self, dxf_content, project_id, floor_id):
        """SLB レイヤー → SLB（スラブ）タイプ"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        slabs = [m for m in result if m['type'] == 'SLB']
        assert len(slabs) == 1


class TestDxfDimensions:
    """パース結果の寸法照合（mm → m 変換）"""

    def test_column_dimensions(self, dxf_content, project_id, floor_id):
        """柱: 600mm → 0.6m"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        col = [m for m in result if m['type'] == 'COL'][0]
        assert abs(col['width'] - 0.6) < 0.01
        assert abs(col['depth'] - 0.6) < 0.01

    def test_wall_dimensions(self, dxf_content, project_id, floor_id):
        """壁: 幅6400mm=6.4m, 厚200mm=0.2m"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        wall = [m for m in result if m['type'] == 'WAL'][0]
        assert abs(wall['width'] - 6.4) < 0.01
        assert abs(wall['depth'] - 0.2) < 0.01

    def test_slab_dimensions(self, dxf_content, project_id, floor_id):
        """スラブ: 7000x4000mm → 7.0x4.0m"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        slab = [m for m in result if m['type'] == 'SLB'][0]
        assert abs(slab['width'] - 7.0) < 0.01
        assert abs(slab['depth'] - 4.0) < 0.01

    def test_height_is_not_invented(self, dxf_content, project_id, floor_id):
        """DXFに高さの情報は無いので未入力のまま（旧: 全部材に 3.0m を入れて数量へ流れていた）"""
        members, diagnostics = ImportService.parse_dxf_with_diagnostics(dxf_content, project_id, floor_id)
        assert diagnostics['height_missing'] == 5
        for m in members:
            assert m['height'] == 0.0
            assert m['pos_z'] == 0.0
            assert m['needs_review'] is True
            assert missing_required_dimensions(m['type'], m['width'], m['depth'], m['height']) == ['height']


class TestDxfGeometry:
    """WKTジオメトリの検証"""

    def test_geometry_is_polygon_wkt(self, dxf_content, project_id, floor_id):
        """全部材にPOLYGON WKTが設定されている"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        for m in result:
            assert m['geometry'].startswith('POLYGON')

    def test_floor_id_set(self, dxf_content, project_id, floor_id):
        """floor_id が正しくセットされている"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        for m in result:
            assert m['floor_id'] == floor_id


class TestDxfErrorHandling:
    """異常系テスト"""

    def test_invalid_dxf_raises_valueerror(self, project_id, floor_id):
        """不正なバイナリ → ValueError"""
        with pytest.raises(ValueError, match="DXFを読み込めません"):
            ImportService.parse_dxf(b"not a dxf file", project_id, floor_id)

    def test_empty_dxf(self, project_id, floor_id):
        """空のDXF（エンティティなし）→ 空リスト"""
        doc = ezdxf.new('R2010')
        result = ImportService.parse_dxf(_doc_bytes(doc), project_id, floor_id)
        assert result == []


class TestDxfCompatibility:
    """実案件で差が出る単位・ブロック配置・0件診断を固定する。"""

    @pytest.mark.parametrize(
        ("unit_code", "width_in_source", "expected_width"),
        [
            (units.MM, 600.0, 0.6),
            (units.M, 0.6, 0.6),
            (units.IN, 24.0, 0.6096),
        ],
    )
    def test_insunits_are_converted_to_meters(
        self, project_id, floor_id, unit_code, width_in_source, expected_width,
    ):
        doc = ezdxf.new("R2010", units=unit_code)
        doc.layers.add("COL")
        doc.modelspace().add_lwpolyline(
            [
                (0, 0),
                (width_in_source, 0),
                (width_in_source, width_in_source),
                (0, width_in_source),
            ],
            close=True,
            dxfattribs={"layer": "COL"},
        )

        member = ImportService.parse_dxf(_doc_bytes(doc), project_id, floor_id)[0]
        assert member["width"] == pytest.approx(expected_width)
        assert member["depth"] == pytest.approx(expected_width)

    def test_unitless_dxf_keeps_legacy_millimeter_assumption(
        self, project_id, floor_id,
    ):
        doc = ezdxf.new("R2010", units=0)
        doc.layers.add("COL")
        doc.modelspace().add_lwpolyline(
            [(0, 0), (600, 0), (600, 600), (0, 600)],
            close=True,
            dxfattribs={"layer": "COL"},
        )

        members, diagnostics = ImportService.parse_dxf_with_diagnostics(
            _doc_bytes(doc), project_id, floor_id,
        )
        assert members[0]["width"] == pytest.approx(0.6)
        assert "mm" in diagnostics["unit_warning"]

    @pytest.mark.parametrize("legacy", [True, False])
    def test_curved_outline_does_not_turn_into_a_straight_member(self, project_id, floor_id, legacy):
        doc = ezdxf.new("R2010", units=units.MM)
        layout = doc.modelspace()
        layout.add_lwpolyline([(0, 0), (100, 0), (100, 100)], close=True, dxfattribs={"layer": "COL"})
        vertices = [(0, 0, 0.5), (1000, 0, 0), (1000, 300, 0), (0, 300, 0)]
        if legacy:
            curve = layout.add_polyline2d([(x, y) for x, y, _ in vertices], close=True, dxfattribs={"layer": "WALL"})
            curve.vertices[0].dxf.bulge = 0.5
        else:
            layout.add_lwpolyline(vertices, format="xyb", close=True, dxfattribs={"layer": "WALL"})
        with pytest.raises(ValueError, match="WALL.*円弧"):
            ImportService.parse_dxf(_doc_bytes(doc), project_id, floor_id)

    def test_insert_expands_block_and_inherits_insert_layer(
        self, project_id, floor_id,
    ):
        doc = ezdxf.new("R2010", units=units.MM)
        doc.layers.add("COL")
        block = doc.blocks.new("COLUMN_BLOCK")
        block.add_lwpolyline(
            [(0, 0), (600, 0), (600, 600), (0, 600)],
            close=True,
            dxfattribs={"layer": "0"},
        )
        doc.modelspace().add_blockref(
            "COLUMN_BLOCK", (1000, 2000), dxfattribs={"layer": "COL"},
        )

        members, diagnostics = ImportService.parse_dxf_with_diagnostics(
            _doc_bytes(doc), project_id, floor_id,
        )
        assert len(members) == 1
        assert members[0]["type"] == "COL"
        assert members[0]["pos_x"] == pytest.approx(1.3)
        assert members[0]["pos_y"] == pytest.approx(2.3)
        assert diagnostics["insert_count"] == 1

    @staticmethod
    def _column_array(layout, *, rows=2, columns=3, row_spacing=2000):
        return layout.add_blockref("COLUMN", (0, 0), dxfattribs={
            "row_count": rows, "column_count": columns,
            "row_spacing": row_spacing, "column_spacing": 1000,
        })

    @staticmethod
    def _column_document(*, legacy=False):
        doc = ezdxf.new("R2010", units=units.MM)
        block = doc.blocks.new("COLUMN")
        add_outline = block.add_polyline2d if legacy else block.add_lwpolyline
        add_outline([(-100, -100), (100, -100), (100, 100), (-100, 100)], close=True)
        return doc

    @pytest.mark.parametrize("nested", [False, True])
    def test_column_array_preserves_all_centers(self, project_id, floor_id, nested):
        doc = self._column_document()
        if nested:
            layout = doc.blocks.new("ASSEMBLY")
            self._column_array(layout)
            reference = doc.modelspace().add_blockref(
                "ASSEMBLY", (5000, 6000), dxfattribs={"xscale": 2, "yscale": 2, "rotation": 90},
            )
            centers = {(5 - 4 * row, 6 + 2 * col) for row in range(2) for col in range(3)}
        else:
            reference = self._column_array(doc.modelspace())
            centers = {(col, 2 * row) for row in range(2) for col in range(3)}
        reference.dxf.layer = "COL"

        members = ImportService.parse_dxf(_doc_bytes(doc), project_id, floor_id)
        assert len(members) == 6
        assert {(round(m["pos_x"], 8), round(m["pos_y"], 8)) for m in members} == centers
        assert all(m["type"] == "COL" for m in members)

    @pytest.mark.parametrize("legacy", [False, True])
    def test_mirrored_array_keeps_world_coordinates(self, project_id, floor_id, legacy):
        doc = self._column_document(legacy=legacy)
        layout = doc.blocks.new("ASSEMBLY")
        self._column_array(layout)
        doc.modelspace().add_blockref("ASSEMBLY", (5000, 6000), dxfattribs={
            "layer": "COL", "xscale": -1,
        })
        members = ImportService.parse_dxf(_doc_bytes(doc), project_id, floor_id)
        assert {(round(m["pos_x"], 8), round(m["pos_y"], 8)) for m in members} == {
            (5 - col, 6 + 2 * row) for row in range(2) for col in range(3)
        }

    def test_coincident_rows_are_counted_once(self, project_id, floor_id):
        doc = self._column_document()
        self._column_array(doc.modelspace(), row_spacing=0).dxf.layer = "COL"
        members = ImportService.parse_dxf(_doc_bytes(doc), project_id, floor_id)
        assert sorted((m["pos_x"], m["pos_y"]) for m in members) == [(0, 0), (1, 0), (2, 0)]

    def test_unsupported_block_outline_transform_rejects_the_drawing(self, project_id, floor_id):
        doc = self._column_document()
        block = doc.blocks.new("CURVED")
        block.add_lwpolyline([(-100, 0, 1), (100, 0, 1)], format="xyb", close=True)
        doc.modelspace().add_blockref("COLUMN", (0, 0), dxfattribs={"layer": "COL"})
        doc.modelspace().add_blockref("CURVED", (300, 0), dxfattribs={"layer": "COL", "xscale": 2})
        with pytest.raises(ValueError, match="閉じた輪郭を座標変換できません"):
            ImportService.parse_dxf(_doc_bytes(doc), project_id, floor_id)

    def test_array_limit_rejects_drawing_before_returning_partial_members(
        self, project_id, floor_id, monkeypatch,
    ):
        monkeypatch.setattr("src.services.import_service._MAX_BLOCK_EXPANSION", 5)
        doc = self._column_document()
        self._column_array(doc.modelspace()).dxf.layer = "COL"
        with pytest.raises(ValueError, match="図面を分割"):
            ImportService.parse_dxf(_doc_bytes(doc), project_id, floor_id)

    def test_open_polyline_returns_actionable_zero_geometry_reason(
        self, project_id, floor_id,
    ):
        doc = ezdxf.new("R2010", units=units.MM)
        doc.layers.add("WALL")
        doc.modelspace().add_lwpolyline(
            [(0, 0), (1000, 0), (1000, 200)],
            close=False,
            dxfattribs={"layer": "WALL"},
        )

        members, diagnostics = ImportService.parse_dxf_with_diagnostics(
            _doc_bytes(doc), project_id, floor_id,
        )
        assert members == []
        assert diagnostics["open_polylines"] == 1
        assert "閉じていない" in diagnostics["message"]
        assert "DXF保存" in diagnostics["message"]


class TestDxfApiDiagnostics:
    async def test_zero_geometry_response_explains_how_to_fix_file(
        self, client, async_db_session, test_user: User,
        test_organization: Organization, auth_cookies,
    ):
        project = Project(
            id=uuid4(), name="DXF診断", description="",
            organization_id=test_organization.id, created_by=test_user.id,
        )
        async_db_session.add(project)
        await async_db_session.commit()
        floor = Floor(
            id=uuid4(), project_id=project.id, name="1F", elevation=0.0,
        )
        async_db_session.add(floor)
        await async_db_session.commit()

        doc = ezdxf.new("R2010", units=units.MM)
        doc.layers.add("WALL")
        doc.modelspace().add_lwpolyline(
            [(0, 0), (1000, 0), (1000, 200)],
            close=False,
            dxfattribs={"layer": "WALL"},
        )
        client.cookies.update(auth_cookies)
        response = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/dxf",
            files={"file": ("open.dxf", _doc_bytes(doc), "application/dxf")},
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["count"] == 0
        assert body["warning"]["code"] == "W_DXF_NO_GEOMETRY"
        assert "閉じていない" in body["warning"]["message"]
        assert body["diagnostics"]["open_polylines"] == 1

    async def test_empty_file_is_rejected_before_parser(
        self, client, async_db_session, test_user: User,
        test_organization: Organization, auth_cookies,
    ):
        project = Project(
            id=uuid4(), name="空DXF", description="",
            organization_id=test_organization.id, created_by=test_user.id,
        )
        async_db_session.add(project)
        await async_db_session.commit()
        floor = Floor(
            id=uuid4(), project_id=project.id, name="1F", elevation=0.0,
        )
        async_db_session.add(floor)
        await async_db_session.commit()

        client.cookies.update(auth_cookies)
        response = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/dxf",
            files={"file": ("empty.dxf", b"", "application/dxf")},
        )

        assert response.status_code == 400
        body = response.json()
        message = body.get("detail") or body.get("error", {}).get("message", "")
        assert "空" in message
