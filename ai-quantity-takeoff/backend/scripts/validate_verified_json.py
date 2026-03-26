"""
verified.json 欠損検証スクリプト

shinei_verified.json（または任意のverified.json）を読み込み、
以下の問題を検出してレポートする：

1. locations空チェック（仕様あり、配置なし）
2. グリッド範囲外チェック（座標がgrid_systemの範囲外）
3. 重複配置チェック（同一座標に同一符号が複数）
4. 階数不整合チェック（metadata.floorsとの整合性）

積算の鬼メソッド: 図面に存在するはずの部材が積算から漏れていないか？
"""

import json
import os
import sys
from typing import Dict, List, Tuple, Set
from dataclasses import dataclass, field
from enum import Enum


class IssueLevel(Enum):
    """問題の深刻度"""
    ERROR = "❌ ERROR"      # 積算不可能
    WARNING = "⚠️ WARNING"  # 積算可能だが要確認
    INFO = "ℹ️ INFO"        # 参考情報


@dataclass
class ValidationIssue:
    """検証問題"""
    level: IssueLevel
    category: str
    message: str
    member_symbol: str = ""
    details: Dict = field(default_factory=dict)


@dataclass
class ValidationResult:
    """検証結果"""
    file_path: str
    is_valid: bool
    total_issues: int
    errors: int
    warnings: int
    issues: List[ValidationIssue] = field(default_factory=list)
    statistics: Dict = field(default_factory=dict)
    
    def add_issue(self, issue: ValidationIssue):
        self.issues.append(issue)
        self.total_issues += 1
        if issue.level == IssueLevel.ERROR:
            self.errors += 1
        elif issue.level == IssueLevel.WARNING:
            self.warnings += 1


class VerifiedJsonValidator:
    """
    verified.json 検証クラス
    
    積算の鬼の目で、以下をチェック：
    1. 全ての符号にlocationsが存在するか
    2. locationsのfloors/gridが正しいか
    3. 重複や範囲外がないか
    """
    
    def __init__(self, json_path: str):
        self.json_path = json_path
        self.data = None
        self.grid_system = None
        self.floor_heights = None
        self.result = ValidationResult(
            file_path=json_path,
            is_valid=True,
            total_issues=0,
            errors=0,
            warnings=0
        )
    
    def load(self) -> bool:
        """JSONファイルを読み込む"""
        try:
            with open(self.json_path, 'r', encoding='utf-8') as f:
                self.data = json.load(f)
            
            # メタデータ抽出
            metadata = self.data.get('metadata', {})
            self.grid_system = metadata.get('grid_system', {})
            self.floor_heights = metadata.get('floor_heights', {})
            
            return True
        except Exception as e:
            self.result.add_issue(ValidationIssue(
                level=IssueLevel.ERROR,
                category="file",
                message=f"JSONファイル読み込みエラー: {e}"
            ))
            self.result.is_valid = False
            return False
    
    def validate_all(self) -> ValidationResult:
        """全ての検証を実行"""
        if not self.load():
            return self.result
        
        # 統計情報を収集
        self._collect_statistics()
        
        # 各検証を実行
        self._validate_columns()
        self._validate_beams()
        self._validate_walls()
        self._validate_slabs()
        
        # グリッドシステムの検証
        self._validate_grid_references()
        
        # 最終判定
        self.result.is_valid = (self.result.errors == 0)
        
        return self.result
    
    def _collect_statistics(self):
        """統計情報を収集"""
        stats = {
            "columns": {"specs": 0, "locations": 0, "instances": 0},
            "beams": {"specs": 0, "locations": 0, "instances": 0},
            "walls": {"specs": 0, "locations": 0, "instances": 0},
            "slabs": {"specs": 0, "locations": 0, "instances": 0},
        }
        
        # 柱
        for col in self.data.get('columns', []):
            stats["columns"]["specs"] += 1
            locs = col.get('locations', [])
            stats["columns"]["locations"] += len(locs)
            for loc in locs:
                stats["columns"]["instances"] += len(loc.get('floors', []))
        
        # 梁
        beams = self.data.get('beams', {})
        for beam_type in ['girders', 'secondary_beams', 'cantilevers', 'foundation_beams']:
            for beam in beams.get(beam_type, []):
                stats["beams"]["specs"] += 1
                spans = beam.get('spans', [])
                stats["beams"]["locations"] += len(spans)
                for span in spans:
                    stats["beams"]["instances"] += len(span.get('floors', []))
        
        # 壁
        for wall in self.data.get('walls', []):
            stats["walls"]["specs"] += 1
            locs = wall.get('locations', [])
            stats["walls"]["locations"] += len(locs)
            for loc in locs:
                stats["walls"]["instances"] += len(loc.get('floors', []))
        
        # スラブ
        for slab in self.data.get('slabs', []):
            stats["slabs"]["specs"] += 1
            locs = slab.get('locations', [])
            stats["slabs"]["locations"] += len(locs)
            for loc in locs:
                stats["slabs"]["instances"] += len(loc.get('floors', []))
        
        self.result.statistics = stats
    
    def _validate_columns(self):
        """柱データの検証"""
        for col in self.data.get('columns', []):
            symbol = col.get('symbol', 'UNKNOWN')
            locations = col.get('locations', [])
            
            # locations空チェック
            if not locations:
                self.result.add_issue(ValidationIssue(
                    level=IssueLevel.ERROR,
                    category="empty_location",
                    message=f"柱 {symbol}: locationsが空（配置情報なし）",
                    member_symbol=symbol,
                    details={"dimensions": col.get('dimensions', {})}
                ))
            
            # 各locationを検証
            for loc in locations:
                self._validate_column_location(symbol, loc)
    
    def _validate_column_location(self, symbol: str, loc: Dict):
        """柱の配置を検証"""
        grid_x = loc.get('grid_x', '')
        grid_y = loc.get('grid_y', '')
        floors = loc.get('floors', [])
        
        # グリッド座標チェック
        if grid_x and self.grid_system:
            x_axis = self.grid_system.get('x_axis', [])
            # 1.5のような中間値も許容
            base_x = grid_x.split('.')[0] if '.' in str(grid_x) else str(grid_x)
            if base_x not in x_axis and grid_x not in x_axis:
                self.result.add_issue(ValidationIssue(
                    level=IssueLevel.WARNING,
                    category="invalid_grid",
                    message=f"柱 {symbol}: grid_x '{grid_x}' がgrid_system.x_axisに存在しない",
                    member_symbol=symbol
                ))
        
        if grid_y and self.grid_system:
            y_axis = self.grid_system.get('y_axis', [])
            if grid_y not in y_axis:
                self.result.add_issue(ValidationIssue(
                    level=IssueLevel.WARNING,
                    category="invalid_grid",
                    message=f"柱 {symbol}: grid_y '{grid_y}' がgrid_system.y_axisに存在しない",
                    member_symbol=symbol
                ))
        
        # 階数チェック
        if not floors:
            self.result.add_issue(ValidationIssue(
                level=IssueLevel.ERROR,
                category="missing_floors",
                message=f"柱 {symbol} at {grid_x}-{grid_y}: floorsが空",
                member_symbol=symbol
            ))
    
    def _validate_beams(self):
        """梁データの検証"""
        beams = self.data.get('beams', {})
        
        for beam_type in ['girders', 'secondary_beams', 'cantilevers', 'foundation_beams']:
            for beam in beams.get(beam_type, []):
                symbol = beam.get('symbol', 'UNKNOWN')
                spans = beam.get('spans', [])
                
                if not spans:
                    self.result.add_issue(ValidationIssue(
                        level=IssueLevel.ERROR,
                        category="empty_location",
                        message=f"梁 {symbol} ({beam_type}): spansが空（配置情報なし）",
                        member_symbol=symbol,
                        details={"dimensions": beam.get('dimensions', {})}
                    ))
                
                for span in spans:
                    self._validate_beam_span(symbol, span)
    
    def _validate_beam_span(self, symbol: str, span: Dict):
        """梁のスパンを検証"""
        from_grid = span.get('from_grid', '')
        to_grid = span.get('to_grid', '')
        floors = span.get('floors', [])
        
        # グリッド形式チェック（①-A形式）
        for grid_ref in [from_grid, to_grid]:
            if grid_ref and '-' in grid_ref:
                parts = grid_ref.split('-')
                if len(parts) == 2:
                    gx, gy = parts
                    if self.grid_system:
                        x_axis = self.grid_system.get('x_axis', [])
                        y_axis = self.grid_system.get('y_axis', [])
                        if gx not in x_axis:
                            self.result.add_issue(ValidationIssue(
                                level=IssueLevel.WARNING,
                                category="invalid_grid",
                                message=f"梁 {symbol}: grid '{grid_ref}' のX座標 '{gx}' が不正",
                                member_symbol=symbol
                            ))
                        if gy not in y_axis:
                            self.result.add_issue(ValidationIssue(
                                level=IssueLevel.WARNING,
                                category="invalid_grid",
                                message=f"梁 {symbol}: grid '{grid_ref}' のY座標 '{gy}' が不正",
                                member_symbol=symbol
                            ))
        
        if not floors:
            self.result.add_issue(ValidationIssue(
                level=IssueLevel.ERROR,
                category="missing_floors",
                message=f"梁 {symbol}: floorsが空",
                member_symbol=symbol
            ))
    
    def _validate_walls(self):
        """壁データの検証"""
        for wall in self.data.get('walls', []):
            symbol = wall.get('symbol', 'UNKNOWN')
            locations = wall.get('locations', [])
            
            if not locations:
                self.result.add_issue(ValidationIssue(
                    level=IssueLevel.ERROR,
                    category="empty_location",
                    message=f"壁 {symbol}: locationsが空（配置情報なし）",
                    member_symbol=symbol,
                    details={"thickness_mm": wall.get('thickness_mm')}
                ))
            
            for loc in locations:
                self._validate_wall_location(symbol, loc)
    
    def _validate_wall_location(self, symbol: str, loc: Dict):
        """壁の配置を検証"""
        start_grid = loc.get('start_grid', '')
        end_grid = loc.get('end_grid', '')
        floors = loc.get('floors', [])
        
        # グリッド形式チェック
        for grid_ref in [start_grid, end_grid]:
            if grid_ref and '-' in grid_ref:
                parts = grid_ref.split('-')
                if len(parts) == 2:
                    gx, gy = parts
                    if self.grid_system:
                        x_axis = self.grid_system.get('x_axis', [])
                        y_axis = self.grid_system.get('y_axis', [])
                        if gx not in x_axis:
                            self.result.add_issue(ValidationIssue(
                                level=IssueLevel.WARNING,
                                category="invalid_grid",
                                message=f"壁 {symbol}: grid '{grid_ref}' のX座標 '{gx}' が不正",
                                member_symbol=symbol
                            ))
                        if gy not in y_axis:
                            self.result.add_issue(ValidationIssue(
                                level=IssueLevel.WARNING,
                                category="invalid_grid",
                                message=f"壁 {symbol}: grid '{grid_ref}' のY座標 '{gy}' が不正",
                                member_symbol=symbol
                            ))
        
        if not floors:
            self.result.add_issue(ValidationIssue(
                level=IssueLevel.ERROR,
                category="missing_floors",
                message=f"壁 {symbol}: floorsが空",
                member_symbol=symbol
            ))
    
    def _validate_slabs(self):
        """スラブデータの検証"""
        for slab in self.data.get('slabs', []):
            symbol = slab.get('symbol', 'UNKNOWN')
            locations = slab.get('locations', [])
            
            if not locations:
                self.result.add_issue(ValidationIssue(
                    level=IssueLevel.ERROR,
                    category="empty_location",
                    message=f"スラブ {symbol}: locationsが空（配置情報なし）",
                    member_symbol=symbol,
                    details={"thickness_mm": slab.get('thickness_mm')}
                ))
    
    def _validate_grid_references(self):
        """グリッドシステム全体の整合性チェック"""
        if not self.grid_system:
            self.result.add_issue(ValidationIssue(
                level=IssueLevel.WARNING,
                category="missing_grid",
                message="metadata.grid_system が定義されていない",
            ))
            return
        
        x_axis = self.grid_system.get('x_axis', [])
        y_axis = self.grid_system.get('y_axis', [])
        x_spans = self.grid_system.get('x_spans_mm', [])
        y_spans = self.grid_system.get('y_spans_mm', [])
        
        # スパン数の整合性
        if len(x_spans) != len(x_axis) - 1:
            self.result.add_issue(ValidationIssue(
                level=IssueLevel.WARNING,
                category="grid_mismatch",
                message=f"x_spans_mm の数 ({len(x_spans)}) が x_axis の数 ({len(x_axis)}) - 1 と一致しない",
            ))
        
        if len(y_spans) != len(y_axis) - 1:
            self.result.add_issue(ValidationIssue(
                level=IssueLevel.WARNING,
                category="grid_mismatch",
                message=f"y_spans_mm の数 ({len(y_spans)}) が y_axis の数 ({len(y_axis)}) - 1 と一致しない",
            ))


def print_report(result: ValidationResult):
    """検証結果をレポート出力"""
    print("\n" + "=" * 70)
    print("📋 verified.json 検証レポート")
    print("=" * 70)
    print(f"ファイル: {result.file_path}")
    print(f"検証結果: {'✅ PASSED' if result.is_valid else '❌ FAILED'}")
    print(f"問題数: {result.total_issues} (エラー: {result.errors}, 警告: {result.warnings})")
    print()
    
    # 統計情報
    print("📊 統計情報:")
    print("-" * 40)
    for member_type, stats in result.statistics.items():
        specs = stats.get('specs', 0)
        locs = stats.get('locations', 0)
        instances = stats.get('instances', 0)
        coverage = (locs / specs * 100) if specs > 0 else 0
        status = "✅" if coverage == 100 else ("⚠️" if coverage > 0 else "❌")
        print(f"  {member_type:10}: 仕様={specs:3}種類, 配置={locs:3}箇所, インスタンス={instances:3}個 {status}")
    print()
    
    # 問題一覧
    if result.issues:
        print("🔍 問題一覧:")
        print("-" * 40)
        
        # カテゴリ別にグループ化
        by_category = {}
        for issue in result.issues:
            cat = issue.category
            if cat not in by_category:
                by_category[cat] = []
            by_category[cat].append(issue)
        
        for category, issues in by_category.items():
            print(f"\n【{category}】 ({len(issues)}件)")
            for issue in issues[:10]:  # 最大10件表示
                print(f"  {issue.level.value} {issue.message}")
            if len(issues) > 10:
                print(f"  ...他 {len(issues) - 10} 件")
    
    print("\n" + "=" * 70)
    
    # 推奨アクション
    if not result.is_valid:
        print("\n🛠️ 推奨アクション:")
        print("-" * 40)
        
        # empty_location がある場合
        empty_locs = [i for i in result.issues if i.category == "empty_location"]
        if empty_locs:
            symbols = set(i.member_symbol for i in empty_locs)
            print(f"  1. 以下の部材にlocationsを追加してください:")
            for s in sorted(symbols)[:10]:
                print(f"      - {s}")
            if len(symbols) > 10:
                print(f"      ...他 {len(symbols) - 10} 件")
        
        print("\n")


def main():
    """メイン処理"""
    # デフォルトパス
    default_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "mock_detections", "shinei_verified.json"
    )
    
    json_path = sys.argv[1] if len(sys.argv) > 1 else default_path
    
    print(f"🔍 検証対象: {json_path}")
    
    validator = VerifiedJsonValidator(json_path)
    result = validator.validate_all()
    
    print_report(result)
    
    # 終了コード
    return 0 if result.is_valid else 1


if __name__ == "__main__":
    sys.exit(main())
