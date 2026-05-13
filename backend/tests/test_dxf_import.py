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
import os
import pytest
from uuid import uuid4

from src.services.import_service import ImportService


FIXTURE_PATH = os.path.join(os.path.dirname(__file__), 'fixtures', 'test_simple.dxf')


@pytest.fixture
def dxf_content():
    """テスト用DXFファイルのバイナリ"""
    with open(FIXTURE_PATH, 'rb') as f:
        return f.read()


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
        """COL レイヤー → COLUMN タイプ"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        columns = [m for m in result if m['type'] == 'COLUMN']
        assert len(columns) == 2

    def test_wall_type_mapping(self, dxf_content, project_id, floor_id):
        """WALL レイヤー → WALL タイプ"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        walls = [m for m in result if m['type'] == 'WALL']
        assert len(walls) == 1

    def test_beam_type_mapping(self, dxf_content, project_id, floor_id):
        """BEAM レイヤー → BEAM タイプ"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        beams = [m for m in result if m['type'] == 'BEAM']
        assert len(beams) == 1

    def test_slab_type_mapping(self, dxf_content, project_id, floor_id):
        """SLB レイヤー → SLAB タイプ"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        slabs = [m for m in result if m['type'] == 'SLAB']
        assert len(slabs) == 1


class TestDxfDimensions:
    """パース結果の寸法照合（mm → m 変換）"""

    def test_column_dimensions(self, dxf_content, project_id, floor_id):
        """柱: 600mm → 0.6m"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        col = [m for m in result if m['type'] == 'COLUMN'][0]
        assert abs(col['width'] - 0.6) < 0.01
        assert abs(col['depth'] - 0.6) < 0.01

    def test_wall_dimensions(self, dxf_content, project_id, floor_id):
        """壁: 幅6400mm=6.4m, 厚200mm=0.2m"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        wall = [m for m in result if m['type'] == 'WALL'][0]
        assert abs(wall['width'] - 6.4) < 0.01
        assert abs(wall['depth'] - 0.2) < 0.01

    def test_slab_dimensions(self, dxf_content, project_id, floor_id):
        """スラブ: 7000x4000mm → 7.0x4.0m"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        slab = [m for m in result if m['type'] == 'SLAB'][0]
        assert abs(slab['width'] - 7.0) < 0.01
        assert abs(slab['depth'] - 4.0) < 0.01

    def test_default_height(self, dxf_content, project_id, floor_id):
        """高さはDXFに情報がないのでデフォルト3.0m"""
        result = ImportService.parse_dxf(dxf_content, project_id, floor_id)
        for m in result:
            assert m['height'] == 3.0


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
        with pytest.raises(ValueError, match="Failed to load DXF"):
            ImportService.parse_dxf(b"not a dxf file", project_id, floor_id)

    def test_empty_dxf(self, project_id, floor_id):
        """空のDXF（エンティティなし）→ 空リスト"""
        import ezdxf
        import io
        doc = ezdxf.new('R2010')
        stream = io.StringIO()
        doc.write(stream)
        content = stream.getvalue().encode('utf-8')
        result = ImportService.parse_dxf(content, project_id, floor_id)
        assert result == []
