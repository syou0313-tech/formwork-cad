"""
verified.json 生成サービス

Phase 1（部材仕様抽出）+ Phase 2（配置座標抽出）の結果を統合し、
verified.json を生成するサービス。

既存のshinei_verified.jsonと互換性のあるスキーマを出力する。
"""

import json
import os
from typing import Dict, List, Optional, Tuple, Set
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


@dataclass
class MemberSpec:
    """部材仕様（Phase 1出力）"""
    symbol: str
    member_type: str  # column, beam, wall, slab
    dimensions: Dict[str, int]  # width_mm, depth_mm, height_mm, thickness_mm
    rebar_spec: Optional[Dict[str, str]] = None
    concrete_fc: Optional[int] = None


@dataclass
class PlacementInfo:
    """配置情報（Phase 2出力）"""
    symbol: str
    member_type: str
    floor: str
    grid_x: Optional[str] = None
    grid_y: Optional[str] = None
    from_grid: Optional[str] = None  # 梁・壁用
    to_grid: Optional[str] = None    # 梁・壁用
    start_grid: Optional[str] = None # 壁用
    end_grid: Optional[str] = None   # 壁用
    note: Optional[str] = None


@dataclass
class UnifiedMember:
    """統合部材データ"""
    symbol: str
    member_type: str
    spec: Optional[MemberSpec] = None
    placements: List[PlacementInfo] = field(default_factory=list)


class VerifiedJsonGenerator:
    """
    Phase 1 + Phase 2 → verified.json を生成
    
    積算の鬼メソッド:
    1. 全ての符号が仕様と配置の両方を持つことを保証
    2. 欠損があれば警告を出力
    3. 既存スキーマ互換のJSONを生成
    """
    
    def __init__(self):
        self.unified_data: Dict[str, UnifiedMember] = {}
        self.grid_system: Dict = {}
        self.floor_heights: Dict = {}
        self.warnings: List[str] = []
        self.errors: List[str] = []
    
    def set_metadata(
        self,
        grid_system: Dict,
        floor_heights: Dict,
        building_name: str = "",
        source: str = ""
    ):
        """メタデータを設定"""
        self.grid_system = grid_system
        self.floor_heights = floor_heights
        self.building_name = building_name
        self.source = source
    
    def add_member_specs(self, specs: List[MemberSpec]):
        """Phase 1: 部材仕様を追加"""
        for spec in specs:
            key = f"{spec.member_type}:{spec.symbol}"
            if key not in self.unified_data:
                self.unified_data[key] = UnifiedMember(
                    symbol=spec.symbol,
                    member_type=spec.member_type
                )
            self.unified_data[key].spec = spec
    
    def add_placements(self, placements: List[PlacementInfo]):
        """Phase 2: 配置情報を追加"""
        for placement in placements:
            key = f"{placement.member_type}:{placement.symbol}"
            if key not in self.unified_data:
                self.unified_data[key] = UnifiedMember(
                    symbol=placement.symbol,
                    member_type=placement.member_type
                )
            self.unified_data[key].placements.append(placement)
    
    def validate(self) -> Tuple[bool, List[str], List[str]]:
        """
        統合データを検証
        
        Returns:
            (is_valid, errors, warnings)
        """
        self.errors = []
        self.warnings = []
        
        for key, member in self.unified_data.items():
            # 仕様なし
            if member.spec is None:
                self.warnings.append(
                    f"{member.symbol}: 仕様なし（配置のみ存在）"
                )
            
            # 配置なし
            if not member.placements:
                self.errors.append(
                    f"{member.symbol}: 配置なし（仕様のみ存在）"
                )
        
        is_valid = len(self.errors) == 0
        return is_valid, self.errors, self.warnings
    
    def generate(self) -> Dict:
        """
        verified.json形式のデータを生成
        
        既存のshinei_verified.jsonと互換性のあるスキーマ
        """
        # 検証
        is_valid, errors, warnings = self.validate()
        
        # メタデータ
        metadata = {
            "source": self.source,
            "extraction_method": "AI Pipeline v2.0 (Plan + List + Section)",
            "extraction_date": datetime.now().strftime("%Y-%m-%d"),
            "building_name": self.building_name,
            "validation_status": "passed" if is_valid else "failed",
            "warnings": warnings,
            "errors": errors,
            "floors": {
                "above_ground": len([f for f in self.floor_heights.keys() if f not in ["RF", "B1", "B2"]]),
                "basement": len([f for f in self.floor_heights.keys() if f.startswith("B")]),
                "penthouse": 0
            },
            "floor_heights": self.floor_heights,
            "grid_system": self.grid_system
        }
        
        # 部材データを構築
        columns = self._build_columns()
        beams = self._build_beams()
        walls = self._build_walls()
        slabs = self._build_slabs()
        
        return {
            "metadata": metadata,
            "columns": columns,
            "beams": beams,
            "walls": walls,
            "slabs": slabs
        }
    
    def _build_columns(self) -> List[Dict]:
        """柱データを構築"""
        columns = []
        
        for key, member in self.unified_data.items():
            if member.member_type != "column":
                continue
            
            # 配置をグリッド別にグループ化
            locations = self._group_placements_by_grid(member.placements)
            
            col_data = {
                "symbol": member.symbol,
            }
            
            # 仕様があれば追加
            if member.spec:
                col_data["dimensions"] = member.spec.dimensions
                if member.spec.rebar_spec:
                    col_data["rebar_spec"] = member.spec.rebar_spec
                if member.spec.concrete_fc:
                    col_data["concrete_fc"] = member.spec.concrete_fc
            
            col_data["locations"] = locations
            columns.append(col_data)
        
        return columns
    
    def _build_beams(self) -> Dict:
        """梁データを構築"""
        girders = []
        secondary_beams = []
        cantilevers = []
        foundation_beams = []
        
        for key, member in self.unified_data.items():
            if member.member_type != "beam":
                continue
            
            # 配置をスパン別にグループ化
            spans = self._group_beam_placements(member.placements)
            
            beam_data = {
                "symbol": member.symbol,
            }
            
            if member.spec:
                beam_data["dimensions"] = member.spec.dimensions
                if member.spec.rebar_spec:
                    beam_data["rebar_spec"] = member.spec.rebar_spec
                if member.spec.concrete_fc:
                    beam_data["concrete_fc"] = member.spec.concrete_fc
            
            beam_data["spans"] = spans
            
            # 符号で分類
            symbol = member.symbol
            if symbol.startswith("G"):
                girders.append(beam_data)
            elif symbol.startswith("B"):
                secondary_beams.append(beam_data)
            elif symbol.startswith("CG"):
                cantilevers.append(beam_data)
            elif symbol.startswith("FB"):
                foundation_beams.append(beam_data)
            else:
                girders.append(beam_data)  # デフォルト
        
        return {
            "girders": girders,
            "secondary_beams": secondary_beams,
            "cantilevers": cantilevers,
            "foundation_beams": foundation_beams
        }
    
    def _build_walls(self) -> List[Dict]:
        """壁データを構築"""
        walls = []
        
        for key, member in self.unified_data.items():
            if member.member_type != "wall":
                continue
            
            locations = self._group_wall_placements(member.placements)
            
            wall_data = {
                "symbol": member.symbol,
            }
            
            if member.spec:
                if "thickness_mm" in member.spec.dimensions:
                    wall_data["thickness_mm"] = member.spec.dimensions["thickness_mm"]
                if member.spec.rebar_spec:
                    wall_data["rebar_spec"] = member.spec.rebar_spec
                if member.spec.concrete_fc:
                    wall_data["concrete_fc"] = member.spec.concrete_fc
            
            # 壁タイプ推定
            symbol = member.symbol
            if symbol.startswith("EW"):
                wall_data["wall_type"] = "shear"
            elif symbol.startswith("KW"):
                wall_data["wall_type"] = "opening"
            elif symbol.startswith("W") and int(symbol[1:3] if len(symbol) > 2 and symbol[1:3].isdigit() else "0") <= 2:
                wall_data["wall_type"] = "exterior"
            else:
                wall_data["wall_type"] = "interior"
            
            wall_data["locations"] = locations
            walls.append(wall_data)
        
        return walls
    
    def _build_slabs(self) -> List[Dict]:
        """スラブデータを構築"""
        slabs = []
        
        for key, member in self.unified_data.items():
            if member.member_type != "slab":
                continue
            
            locations = self._group_slab_placements(member.placements)
            
            slab_data = {
                "symbol": member.symbol,
            }
            
            if member.spec:
                if "thickness_mm" in member.spec.dimensions:
                    slab_data["thickness_mm"] = member.spec.dimensions["thickness_mm"]
                if member.spec.concrete_fc:
                    slab_data["concrete_fc"] = member.spec.concrete_fc
            
            slab_data["locations"] = locations
            slabs.append(slab_data)
        
        return slabs
    
    def _group_placements_by_grid(self, placements: List[PlacementInfo]) -> List[Dict]:
        """配置をグリッド別にグループ化（柱用）"""
        grid_floors: Dict[Tuple[str, str], Set[str]] = {}
        
        for p in placements:
            key = (p.grid_x or "", p.grid_y or "")
            if key not in grid_floors:
                grid_floors[key] = set()
            grid_floors[key].add(p.floor)
        
        locations = []
        for (gx, gy), floors in grid_floors.items():
            locations.append({
                "grid_x": gx,
                "grid_y": gy,
                "floors": sorted(list(floors))
            })
        
        return locations
    
    def _group_beam_placements(self, placements: List[PlacementInfo]) -> List[Dict]:
        """配置をスパン別にグループ化（梁用）"""
        span_floors: Dict[Tuple[str, str], Set[str]] = {}
        
        for p in placements:
            key = (p.from_grid or "", p.to_grid or "")
            if key not in span_floors:
                span_floors[key] = set()
            span_floors[key].add(p.floor)
        
        spans = []
        for (from_g, to_g), floors in span_floors.items():
            spans.append({
                "from_grid": from_g,
                "to_grid": to_g,
                "floors": sorted(list(floors))
            })
        
        return spans
    
    def _group_wall_placements(self, placements: List[PlacementInfo]) -> List[Dict]:
        """配置をグリッド別にグループ化（壁用）"""
        grid_floors: Dict[Tuple[str, str], Set[str]] = {}
        
        for p in placements:
            key = (p.start_grid or p.from_grid or "", p.end_grid or p.to_grid or "")
            if key not in grid_floors:
                grid_floors[key] = set()
            grid_floors[key].add(p.floor)
        
        locations = []
        for (start_g, end_g), floors in grid_floors.items():
            locations.append({
                "start_grid": start_g,
                "end_grid": end_g,
                "floors": sorted(list(floors))
            })
        
        return locations
    
    def _group_slab_placements(self, placements: List[PlacementInfo]) -> List[Dict]:
        """配置をグループ化（スラブ用）"""
        # スラブはgrid_rangeを使用
        # 簡易実装：最初の配置からfloorsを収集
        floors = set()
        for p in placements:
            floors.add(p.floor)
        
        if not floors:
            return []
        
        # grid_rangeは別途計算が必要
        # 今回は簡易的に全グリッド範囲を使用
        x_axis = self.grid_system.get('x_axis', [])
        y_axis = self.grid_system.get('y_axis', [])
        
        return [{
            "grid_range": {
                "x": [x_axis[0], x_axis[-1]] if x_axis else [],
                "y": [y_axis[0], y_axis[-1]] if y_axis else []
            },
            "floors": sorted(list(floors))
        }]
    
    def save(self, output_path: str):
        """JSONファイルに保存"""
        data = self.generate()
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
        
        print(f"✅ verified.json を保存: {output_path}")
        
        # 検証サマリー
        if self.errors:
            print(f"⚠️ {len(self.errors)}件のエラーがあります:")
            for e in self.errors[:5]:
                print(f"   - {e}")
        if self.warnings:
            print(f"ℹ️ {len(self.warnings)}件の警告があります")


# ユーティリティ関数

def load_existing_verified_json(path: str) -> Tuple[List[MemberSpec], Dict, Dict]:
    """
    既存のverified.jsonを読み込み、MemberSpecリストに変換
    
    Returns:
        (specs, grid_system, floor_heights)
    """
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    metadata = data.get('metadata', {})
    grid_system = metadata.get('grid_system', {})
    floor_heights = metadata.get('floor_heights', {})
    
    specs = []
    
    # 柱
    for col in data.get('columns', []):
        specs.append(MemberSpec(
            symbol=col['symbol'],
            member_type='column',
            dimensions=col.get('dimensions', {}),
            rebar_spec=col.get('rebar_spec'),
            concrete_fc=col.get('concrete_fc')
        ))
    
    # 梁
    beams = data.get('beams', {})
    for beam_type in ['girders', 'secondary_beams', 'cantilevers', 'foundation_beams']:
        for beam in beams.get(beam_type, []):
            specs.append(MemberSpec(
                symbol=beam['symbol'],
                member_type='beam',
                dimensions=beam.get('dimensions', {}),
                rebar_spec=beam.get('rebar_spec'),
                concrete_fc=beam.get('concrete_fc')
            ))
    
    # 壁
    for wall in data.get('walls', []):
        dims = {}
        if 'thickness_mm' in wall:
            dims['thickness_mm'] = wall['thickness_mm']
        specs.append(MemberSpec(
            symbol=wall['symbol'],
            member_type='wall',
            dimensions=dims,
            rebar_spec=wall.get('rebar_spec'),
            concrete_fc=wall.get('concrete_fc')
        ))
    
    # スラブ
    for slab in data.get('slabs', []):
        dims = {}
        if 'thickness_mm' in slab:
            dims['thickness_mm'] = slab['thickness_mm']
        specs.append(MemberSpec(
            symbol=slab['symbol'],
            member_type='slab',
            dimensions=dims,
            concrete_fc=slab.get('concrete_fc')
        ))
    
    return specs, grid_system, floor_heights


def extract_placements_from_verified_json(path: str) -> List[PlacementInfo]:
    """
    既存のverified.jsonから配置情報を抽出
    """
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    placements = []
    
    # 柱
    for col in data.get('columns', []):
        for loc in col.get('locations', []):
            for floor in loc.get('floors', []):
                placements.append(PlacementInfo(
                    symbol=col['symbol'],
                    member_type='column',
                    floor=floor,
                    grid_x=loc.get('grid_x'),
                    grid_y=loc.get('grid_y')
                ))
    
    # 梁
    beams = data.get('beams', {})
    for beam_type in ['girders', 'secondary_beams', 'cantilevers', 'foundation_beams']:
        for beam in beams.get(beam_type, []):
            for span in beam.get('spans', []):
                for floor in span.get('floors', []):
                    placements.append(PlacementInfo(
                        symbol=beam['symbol'],
                        member_type='beam',
                        floor=floor,
                        from_grid=span.get('from_grid'),
                        to_grid=span.get('to_grid')
                    ))
    
    # 壁
    for wall in data.get('walls', []):
        for loc in wall.get('locations', []):
            for floor in loc.get('floors', []):
                placements.append(PlacementInfo(
                    symbol=wall['symbol'],
                    member_type='wall',
                    floor=floor,
                    start_grid=loc.get('start_grid'),
                    end_grid=loc.get('end_grid')
                ))
    
    # スラブ
    for slab in data.get('slabs', []):
        for loc in slab.get('locations', []):
            for floor in loc.get('floors', []):
                placements.append(PlacementInfo(
                    symbol=slab['symbol'],
                    member_type='slab',
                    floor=floor
                ))
    
    return placements


# テスト用メイン
if __name__ == "__main__":
    import sys
    
    # 既存のverified.jsonを読み込んで再生成テスト
    default_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "mock_detections", "shinei_verified.json"
    )
    
    json_path = sys.argv[1] if len(sys.argv) > 1 else default_path
    
    print(f"🔄 既存ファイル読み込み: {json_path}")
    
    # Phase 1: 仕様読み込み
    specs, grid_system, floor_heights = load_existing_verified_json(json_path)
    print(f"   仕様: {len(specs)}件")
    
    # Phase 2: 配置読み込み
    placements = extract_placements_from_verified_json(json_path)
    print(f"   配置: {len(placements)}件")
    
    # 生成
    generator = VerifiedJsonGenerator()
    generator.set_metadata(
        grid_system=grid_system,
        floor_heights=floor_heights,
        building_name="（仮称）名古屋市中区新栄1丁目Ⅱ　新築工事",
        source="新栄1丁目構造図.pdf / 意匠図.pdf"
    )
    generator.add_member_specs(specs)
    generator.add_placements(placements)
    
    # 検証
    is_valid, errors, warnings = generator.validate()
    print(f"\n🔍 検証結果: {'PASSED' if is_valid else 'FAILED'}")
    print(f"   エラー: {len(errors)}件")
    print(f"   警告: {len(warnings)}件")
    
    if errors:
        print("\n❌ エラー一覧:")
        for e in errors:
            print(f"   - {e}")
    
    # 再生成（テスト）
    output_path = json_path.replace(".json", "_regenerated.json")
    generator.save(output_path)
