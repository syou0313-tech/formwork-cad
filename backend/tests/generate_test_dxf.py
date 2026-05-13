"""テスト用DXFフィクスチャ生成スクリプト

backend/tests/fixtures/test_simple.dxf を生成する。
1スパン構成: 柱2本(COLレイヤー) + 壁1枚(WALLレイヤー) + 梁1本(BEAMレイヤー)
単位: mm（Jw_cad 標準）
"""
import ezdxf
import os

def generate_test_dxf():
    doc = ezdxf.new('R2010')
    msp = doc.modelspace()

    # レイヤー作成
    doc.layers.new('COL', dxfattribs={'color': 1})
    doc.layers.new('WALL', dxfattribs={'color': 3})
    doc.layers.new('BEAM', dxfattribs={'color': 5})
    doc.layers.new('SLB', dxfattribs={'color': 6})

    # 柱1: 600x600mm @ (0, 0)
    msp.add_lwpolyline(
        [(0, 0), (600, 0), (600, 600), (0, 600), (0, 0)],
        close=True,
        dxfattribs={'layer': 'COL'}
    )

    # 柱2: 600x600mm @ (7000, 0)
    msp.add_lwpolyline(
        [(7000, 0), (7600, 0), (7600, 600), (7000, 600), (7000, 0)],
        close=True,
        dxfattribs={'layer': 'COL'}
    )

    # 壁: 200mm厚 x 6400mm長 @ (600, 200) - (7000, 400)
    msp.add_lwpolyline(
        [(600, 200), (7000, 200), (7000, 400), (600, 400), (600, 200)],
        close=True,
        dxfattribs={'layer': 'WALL'}
    )

    # 梁: 350mm幅 x 7000mm長 @ (0, 0) - (7600, 350)
    msp.add_lwpolyline(
        [(0, 600), (7600, 600), (7600, 950), (0, 950), (0, 600)],
        close=True,
        dxfattribs={'layer': 'BEAM'}
    )

    # スラブ: 7000x4000mm
    msp.add_lwpolyline(
        [(0, 0), (7000, 0), (7000, 4000), (0, 4000), (0, 0)],
        close=True,
        dxfattribs={'layer': 'SLB'}
    )

    # テキスト（スキップ対象確認用）
    msp.add_text('C1', dxfattribs={'layer': 'TEXT', 'height': 200}).set_placement((300, 300))

    output_path = os.path.join(os.path.dirname(__file__), 'fixtures', 'test_simple.dxf')
    doc.saveas(output_path)
    print(f"Generated: {output_path}")
    return output_path


if __name__ == '__main__':
    generate_test_dxf()
