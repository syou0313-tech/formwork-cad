"""
伏図から部材を検出・カウントするサービス

Phase 2: 部材検出＆本数カウント
- 伏図ページから柱・梁の配置を検出
- グリッド座標とマッチング
- 本数カウント
- DB登録

Vertex AI Gemini Visionを使用
"""

import os
import re
import json
from typing import Dict, List, Optional, Tuple
from enum import Enum
from pydantic import BaseModel


class MemberType(str, Enum):
    """部材タイプ"""
    COLUMN = "column"
    GIRDER = "girder"    # 大梁
    BEAM = "beam"        # 小梁
    WALL = "wall"
    SLAB = "slab"


class DetectedMember(BaseModel):
    """検出された部材"""
    symbol: str              # 符号（C1, G1, W1等）
    member_type: MemberType
    grid_position: str       # グリッド座標（X1-Y1等）
    floor: str              # 階層（1F, 2F等）
    confidence: float
    bounding_box: Optional[Dict[str, float]] = None
    dimensions: Optional[Dict[str, int]] = None  # 寸法（mm）


class FloorPlanAnalysisResult(BaseModel):
    """伏図分析結果"""
    page_num: int
    floor: str
    members: List[DetectedMember]
    grid_info: Dict[str, List[str]]  # X軸・Y軸のグリッド線
    analysis_method: str


class MemberDetectionService:
    """
    伏図から部材を検出するサービス
    
    【積算士の目】
    1. 伏図上のグリッド線（X1-X5, Y1-Y6等）を認識
    2. グリッド交差点の柱記号（C1, C2等）を検出
    3. グリッド間の梁記号（G1, G2等）を検出
    4. 本数をカウント
    """
    
    def __init__(self, use_ai: bool = True):
        self.use_ai = use_ai
        self._vertex_client = None
    
    def _get_vertex_client(self):
        """Vertex AIクライアントを遅延初期化"""
        if self._vertex_client is None and self.use_ai:
            try:
                from app.services.vertex_ai_client import get_vertex_ai_client
                self._vertex_client = get_vertex_ai_client()
            except Exception as e:
                print(f"⚠️ Vertex AI初期化失敗: {e}")
                self.use_ai = False
        return self._vertex_client
    
    def _create_detection_prompt(self, floor: str) -> str:
        """積算士ドメイン特化の部材検出プロンプト"""
        return f"""
あなたはRC構造建築の積算士です。
この伏図（{floor}）から部材を検出してください。

## 検出対象
1. **柱** (C1, C2, C3等の記号)
   - グリッド交差点に配置
   - 例: X1-Y1交点にC1がある場合 → grid_position: "X1-Y1"

2. **大梁** (G1, G2等)
   - グリッド線上に配置
   - 例: X1通り、Y1-Y2間 → grid_position: "X1/Y1-Y2"

3. **小梁** (B1, b1等)
   - 大梁間に配置

## グリッド情報
- X軸方向のグリッド線（左から右）
- Y軸方向のグリッド線（上から下）

4. **階段** (UP, DN, Stair)
   - 階段記号を検出
   - type: "slab", symbol: "Stairs"

5. **エレベーター** (EV, ELV, SHAFT)
   - EVシャフトを検出
   - type: "wall", symbol: "EV Shaft"

## レスポンス形式（JSON）
{{
    "floor": "{floor}",
    "grids": {{
        "x_axis": ["X1", "X2", "X3"],
        "y_axis": ["Y1", "Y2", "Y3"]
    }},
    "members": [
        {{
            "symbol": "C1",
            "type": "column",
            "grid_position": "X1-Y1",
            "confidence": 0.95
        }},
        {{
            "symbol": "G1",
            "type": "girder",
            "grid_position": "X1/Y1-Y2",
            "confidence": 0.9
        }}
    ]
}}
"""
    
    async def detect_members_with_ai(
        self,
        image_path: str,
        floor: str
    ) -> FloorPlanAnalysisResult:
        """
        Vertex AI Geminiで伏図から部材を検出
        
        Args:
            image_path: 伏図画像のパス
            floor: 階層（1F, 2F等）
            
        Returns:
            部材検出結果
        """
        client = self._get_vertex_client()
        
        try:
            # 画像を読み込み
            with open(image_path, 'rb') as f:
                img_bytes = f.read()
            
            # Vertex AIがない場合はモック応答
            if not client:
                return await self._generate_mock_detection(image_path, floor)
            
            # プロンプト生成
            prompt = self._create_detection_prompt(floor)
            
            # Gemini Vision API呼び出し
            response = client.generate_content_with_image(
                prompt=prompt,
                image_data=img_bytes,
                mime_type="image/png",
                temperature=0.1
            )
            
            # JSONパース
            json_match = re.search(r'```json\s*(.*?)\s*```', response, re.DOTALL)
            if json_match:
                response = json_match.group(1)
            
            result = json.loads(response)
            
            # 結果を構造化
            members = []
            for m in result.get("members", []):
                members.append(DetectedMember(
                    symbol=m.get("symbol", ""),
                    member_type=MemberType(m.get("type", "column")),
                    grid_position=m.get("grid_position", ""),
                    floor=floor,
                    confidence=m.get("confidence", 0.5)
                ))
            
            return FloorPlanAnalysisResult(
                page_num=0,
                floor=floor,
                members=members,
                grid_info=result.get("grids", {"x_axis": [], "y_axis": []}),
                analysis_method="vertex_ai_gemini"
            )
            
        except Exception as e:
            print(f"⚠️ AI検出エラー: {e}")
            return await self._generate_mock_detection(image_path, floor)
    
    async def _generate_mock_detection(
        self,
        image_path: str,
        floor: str
    ) -> FloorPlanAnalysisResult:
        """
        モックAI応答（Vertex AIなしで動作確認用）
        
        新栄1丁目構造図のモックデータに基づく
        """
        # ファイル名からページ番号を抽出
        filename = os.path.basename(image_path)
        page_match = re.search(r'page(\d+)', filename)
        page_num = int(page_match.group(1)) if page_match else 0
        
        # モックデータ: shinei_structure_mock.jsonの内容を反映
        # 柱: C1×2本, C2×2本, C3×1本, C4×1本 = 6本
        # 各階とも同じ配置（基準階）
        
        mock_members = []
        
        if floor in ["1F", "2F", "3F"]:
            # 柱配置（モックデータから）
            columns = [
                ("C1", "X1-Y1"),
                ("C1", "X1-Y3"),  # C1は2箇所
                ("C2", "X3-Y1"),
                ("C2", "X3-Y3"),  # C2は2箇所
                ("C3", "X2-Y2"),  # C3は1箇所
                ("C4", "X3-Y2"),  # C4は1箇所
            ]
            
            for symbol, grid in columns:
                mock_members.append(DetectedMember(
                    symbol=symbol,
                    member_type=MemberType.COLUMN,
                    grid_position=grid,
                    floor=floor,
                    confidence=0.92
                ))
            
            # 大梁配置
            girders = [
                ("G1", "X1/Y1-Y2"),
                ("G1", "X1/Y2-Y3"),
                ("G2", "X2/Y1-Y2"),
                ("G2", "X2/Y2-Y3"),
                ("G3", "Y1/X1-X2"),
                ("G3", "Y1/X2-X3"),
            ]
            
            for symbol, grid in girders:
                mock_members.append(DetectedMember(
                    symbol=symbol,
                    member_type=MemberType.GIRDER,
                    grid_position=grid,
                    floor=floor,
                    confidence=0.88
                ))
            
            # 壁配置（shinei_structure_mock.jsonに基づく）
            # W1: 2枚（X1通り、X3通り）
            walls = [
                ("W1", "X1/Y1-Y3"),  # X1通り全長
                ("W2", "X3/Y1-Y2"),  # X3通り一部
            ]
            
            for symbol, grid in walls:
                mock_members.append(DetectedMember(
                    symbol=symbol,
                    member_type=MemberType.WALL,
                    grid_position=grid,
                    floor=floor,
                    confidence=0.85
                ))
            
            # スラブ配置（各階1枚）
            slabs = [
                ("S1", "全面"),  # 基準階スラブ
            ]
            
            for symbol, grid in slabs:
                mock_members.append(DetectedMember(
                    symbol=symbol,
                    member_type=MemberType.SLAB,
                    grid_position=grid,
                    floor=floor,
                    confidence=0.90
                ))
            
            # 階段（モック）
            stairs = [
                ("Stairs", "X2-Y2/UP"),
            ]
            for symbol, grid in stairs:
                mock_members.append(DetectedMember(
                    symbol=symbol,
                    member_type=MemberType.SLAB, # Slabとして扱う
                    grid_position=grid,
                    floor=floor,
                    confidence=0.89
                ))

            # EVシャフト（モック）
            ev_shafts = [
                ("EV Shaft", "X1-Y1/EV"),
            ]
            for symbol, grid in ev_shafts:
                mock_members.append(DetectedMember(
                    symbol=symbol,
                    member_type=MemberType.WALL, # Wallとして扱う
                    grid_position=grid,
                    floor=floor,
                    confidence=0.91
                ))
        
        elif floor == "RF":
            # 屋上階は柱なし（梁のみ）
            pass
        
        elif floor == "基礎":
            # 基礎階の柱（地中梁で接続）
            for symbol, grid in [("FC1", "X1-Y1"), ("FC2", "X2-Y2")]:
                mock_members.append(DetectedMember(
                    symbol=symbol,
                    member_type=MemberType.COLUMN,
                    grid_position=grid,
                    floor=floor,
                    confidence=0.85
                ))
        
        return FloorPlanAnalysisResult(
            page_num=page_num,
            floor=floor,
            members=mock_members,
            grid_info={
                "x_axis": ["X1", "X2", "X3"],
                "y_axis": ["Y1", "Y2", "Y3"]
            },
            analysis_method="mock_ai_simulation"
        )
    
    def count_members_by_symbol(
        self,
        results: List[FloorPlanAnalysisResult]
    ) -> Dict[str, Dict[str, int]]:
        """
        部材を符号別にカウント（重複排除）
        
        【積算士の核心ロジック】
        柱の本数 = 配置位置の数（重複除く）
        C1が2箇所に配置 → 柱2本
        
        同じ階・同じグリッド位置の部材は1回だけカウント
        
        Args:
            results: 各階の検出結果リスト
            
        Returns:
            符号別・階層別の本数
        """
        # 重複排除: (符号, 階層, グリッド位置) のセットを使用
        unique_members = set()
        
        for result in results:
            for member in result.members:
                # ユニークキー: 符号 + 階層 + グリッド位置
                key = (member.symbol, member.floor, member.grid_position)
                unique_members.add(key)
        
        # カウント集計
        counts = {}
        for symbol, floor, grid_position in unique_members:
            if symbol not in counts:
                counts[symbol] = {"total": 0, "floors": {}, "positions": []}
            
            counts[symbol]["total"] += 1
            counts[symbol]["positions"].append(grid_position)
            
            if floor not in counts[symbol]["floors"]:
                counts[symbol]["floors"][floor] = 0
            counts[symbol]["floors"][floor] += 1
        
        return counts


# シングルトンインスタンス
_detection_service: Optional[MemberDetectionService] = None

def get_member_detection_service(use_ai: bool = True) -> MemberDetectionService:
    """部材検出サービスを取得"""
    global _detection_service
    if _detection_service is None:
        _detection_service = MemberDetectionService(use_ai=use_ai)
    return _detection_service
