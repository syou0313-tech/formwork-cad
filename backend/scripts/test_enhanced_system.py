#!/usr/bin/env python
# 翔理論: 記号非依存型構造解析システム検証スクリプト
# See-Think-Confirm ループの動作確認

import asyncio
import sys
import logging
from pathlib import Path

# パス設定
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.agents.enhanced_orchestrator import EnhancedOrchestrator
from src.services.image_preprocessor import ImagePreprocessor
from src.agents.grid_scout import GridScout
from src.agents.shape_hunter import ShapeHunter


def setup_logging():
    """ロギング設定"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )


async def test_full_pipeline(image_path: str):
    """
    完全パイプラインテスト
    """
    print("=" * 60)
    print("記号非依存型構造解析システム - 検証テスト")
    print("=" * 60)
    
    # オーケストレーター初期化
    orchestrator = EnhancedOrchestrator()
    
    # 解析実行
    print(f"\n解析対象: {image_path}")
    report = await orchestrator.analyze(image_path)
    
    # 結果表示
    print("\n" + "=" * 60)
    print("解析結果サマリー")
    print("=" * 60)
    
    print(f"\n処理時間: {report.processing_time_ms:.0f} ms")
    
    if report.grid_system:
        print(f"\nグリッド検出:")
        print(f"  X軸: {len(report.grid_system.x_lines)} 本")
        print(f"  Y軸: {len(report.grid_system.y_lines)} 本")
        print(f"  交点: {len(report.grid_system.intersections)} 箇所")
    
    print(f"\n部材検出:")
    print(f"  Auto-Accept (CCM > 0.85): {report.auto_accept_count}")
    print(f"  Review Required (0.50-0.85): {report.review_required_count}")
    print(f"  Rejected (CCM < 0.50): {report.rejected_count}")
    print(f"  合計: {len(report.detected_members)}")
    
    # 部材一覧
    print("\n" + "-" * 60)
    print("検出された部材:")
    print("-" * 60)
    
    for m in report.detected_members:
        tier_mark = "✓" if m.tier == "auto_accept" else "?" if m.tier == "review" else "✗"
        print(f"  [{tier_mark}] {m.member_type}: {m.label}")
        print(f"      位置: {m.grid_x}-{m.grid_y}, CCM: {m.ccm:.2f}, 方法: {m.detection_method}")
        if m.warnings:
            for w in m.warnings:
                print(f"      ⚠ {w}")
    
    # JSON出力
    output_path = Path(image_path).parent / "analysis_result.json"
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(orchestrator.to_json(report))
    print(f"\n結果を保存: {output_path}")
    
    return report


async def test_individual_components(image_path: str):
    """
    個別コンポーネントテスト
    """
    import cv2
    
    print("\n" + "=" * 60)
    print("個別コンポーネントテスト")
    print("=" * 60)
    
    image = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    
    # 1. 画像前処理
    print("\n1. ImagePreprocessor テスト")
    preprocessor = ImagePreprocessor()
    enhanced = preprocessor.enhance_for_detection(image)
    print(f"   入力サイズ: {image.shape}")
    print(f"   出力サイズ: {enhanced.shape}")
    
    # 2. グリッド検出
    print("\n2. GridScout テスト")
    scout = GridScout()
    grid = scout.build_grid_system(enhanced)
    print(f"   X軸: {[l.label for l in grid.x_lines]}")
    print(f"   Y軸: {[l.label for l in grid.y_lines]}")
    print(f"   交点数: {len(grid.intersections)}")
    
    # 3. 形状検出
    print("\n3. ShapeHunter テスト")
    hunter = ShapeHunter()
    result = hunter.hunt(enhanced)
    print(f"   矩形: {len(result['rectangles'])}")
    print(f"   平行線: {len(result['parallel_lines'])}")
    print(f"   柱候補: {len(result['classified']['columns'])}")
    print(f"   壁候補: {len(result['classified']['walls'])}")
    
    # 可視化
    vis_grid = scout.visualize_grid(image, grid)
    vis_shapes = hunter.visualize(image, result)
    
    output_dir = Path(image_path).parent
    cv2.imwrite(str(output_dir / "test_grid.png"), vis_grid)
    cv2.imwrite(str(output_dir / "test_shapes.png"), vis_shapes)
    
    print(f"\n可視化結果を保存:")
    print(f"   {output_dir / 'test_grid.png'}")
    print(f"   {output_dir / 'test_shapes.png'}")


def main():
    """メイン"""
    setup_logging()
    
    if len(sys.argv) < 2:
        # デフォルトの画像パスを使用
        default_path = "backend/uploads/新栄1丁目　構造図_page_10.png"
        if Path(default_path).exists():
            image_path = default_path
        else:
            print("Usage: python test_enhanced_system.py <image_path>")
            print("  または cd backend && python scripts/test_enhanced_system.py")
            sys.exit(1)
    else:
        image_path = sys.argv[1]
    
    if not Path(image_path).exists():
        print(f"エラー: ファイルが見つかりません: {image_path}")
        sys.exit(1)
    
    # コンポーネントテスト
    asyncio.run(test_individual_components(image_path))
    
    # フルパイプラインテスト
    asyncio.run(test_full_pipeline(image_path))
    
    print("\n" + "=" * 60)
    print("テスト完了!")
    print("=" * 60)


if __name__ == "__main__":
    main()
