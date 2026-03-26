"""
Drawing Integration Service

意匠図と構造図を統合するサービス
"""

from app.schemas import TakeoffResult, DrawingType
from typing import List, Optional


class DrawingIntegrator:
    """意匠図と構造図を統合するサービス"""
    
    def integrate(self, results: List[TakeoffResult]) -> Optional[TakeoffResult]:
        """
        複数の図面結果を統合
        
        統合ルール:
        - 部屋（rooms）: 意匠図から取得
        - 構造要素（features）: 構造図から取得
        - スケール: 意匠図優先
        - メタデータ: 統合情報を追加
        
        Args:
            results: 分析済みの図面結果リスト
            
        Returns:
            統合されたTakeoffResult、または結果がない場合はNone
        """
        if not results:
            return None
        
        arch_result = None
        struct_result = None
        
        # 意匠図と構造図を分離
        for result in results:
            if result.drawing_type == DrawingType.ARCHITECTURAL:
                arch_result = result
            elif result.drawing_type == DrawingType.STRUCTURAL:
                struct_result = result
        
        # 統合: 意匠図と構造図の両方がある場合
        if arch_result and struct_result:
            integrated = TakeoffResult(
                scale_info=arch_result.scale_info,  # 意匠図のスケール優先
                rooms=arch_result.rooms,            # 意匠図の部屋
                features=struct_result.features,    # 構造図の要素
                metadata={
                    "integrated": True,
                    "source_drawings": {
                        "architectural": arch_result.metadata,
                        "structural": struct_result.metadata
                    },
                    "integration_method": "simple_merge"
                },
                drawing_type=DrawingType.ARCHITECTURAL  # 統合後は意匠図扱い
            )
            
            print(f"✅ [INTEGRATION] 意匠図と構造図を統合しました")
            print(f"   部屋数: {len(integrated.rooms)}")
            print(f"   構造要素数: {len(integrated.features)}")
            
            return integrated
        
        # 意匠図のみ
        if arch_result:
            print(f"ℹ️  [INTEGRATION] 意匠図のみ（構造図なし）")
            return arch_result
        
        # 構造図のみ
        if struct_result:
            print(f"ℹ️  [INTEGRATION] 構造図のみ（意匠図なし）")
            return struct_result
        
        # どちらもない場合は最初の結果を返す
        print(f"ℹ️  [INTEGRATION] 図面タイプ不明、最初の結果を返します")
        return results[0]
