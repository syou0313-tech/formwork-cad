"""
計算差異検出サービス

2種類の計算方式（Shapely/PostGIS）の結果を比較し、差異を検出する。
人間の最終判断を支援するためのダブルチェック機能。

方式A: geo_calc.py (Shapely/Python) - AI検出直後の速報値
方式B: spatial_calculator.py (PostGIS/SQL) - DB確定後の正式値
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from uuid import UUID
from datetime import datetime


@dataclass
class CalculationResult:
    """計算結果"""
    method: str  # 'shapely' or 'postgis'
    area_sqm: float
    perimeter_m: float
    volume_m3: Optional[float] = None
    formwork_area_sqm: Optional[float] = None


@dataclass
class DifferenceDetail:
    """差異の詳細"""
    member_id: str
    member_type: str
    member_name: Optional[str]
    
    # 方式Aの結果
    shapely_result: Optional[CalculationResult]
    
    # 方式Bの結果
    postgis_result: Optional[CalculationResult]
    
    # 差異
    area_diff_sqm: float = 0.0
    area_diff_percent: float = 0.0
    perimeter_diff_m: float = 0.0
    perimeter_diff_percent: float = 0.0
    formwork_diff_sqm: float = 0.0
    formwork_diff_percent: float = 0.0
    
    # 判定
    status: str = 'ok'  # 'ok', 'warning', 'error'
    message: Optional[str] = None


@dataclass
class DifferenceReport:
    """差異レポート"""
    project_id: str
    calculated_at: datetime
    
    # サマリー
    total_members: int = 0
    ok_count: int = 0
    warning_count: int = 0
    error_count: int = 0
    
    # 閾値設定
    warning_threshold_percent: float = 1.0  # 1%で警告
    error_threshold_percent: float = 5.0    # 5%でエラー
    
    # 詳細
    details: List[DifferenceDetail] = field(default_factory=list)
    
    # 合計差異
    total_area_diff_sqm: float = 0.0
    total_formwork_diff_sqm: float = 0.0


class CalculationDifferenceDetector:
    """
    計算差異検出器
    
    2方式の計算結果を比較し、差異があれば警告を出す。
    人間の最終判断（ダブルチェック）を支援する。
    """
    
    def __init__(
        self,
        warning_threshold_percent: float = 1.0,
        error_threshold_percent: float = 5.0
    ):
        """
        Args:
            warning_threshold_percent: 警告を出す差異率(%)
            error_threshold_percent: エラーを出す差異率(%)
        """
        self.warning_threshold = warning_threshold_percent
        self.error_threshold = error_threshold_percent
    
    def compare_results(
        self,
        shapely_results: List[Dict[str, Any]],
        postgis_results: List[Dict[str, Any]],
        project_id: str
    ) -> DifferenceReport:
        """
        2方式の計算結果を比較
        
        Args:
            shapely_results: geo_calc.pyの計算結果
            postgis_results: spatial_calculator.pyの計算結果
            project_id: プロジェクトID
        
        Returns:
            DifferenceReport: 差異レポート
        """
        report = DifferenceReport(
            project_id=project_id,
            calculated_at=datetime.utcnow(),
            warning_threshold_percent=self.warning_threshold,
            error_threshold_percent=self.error_threshold
        )
        
        # PostGIS結果をIDでインデックス化
        postgis_by_id = {str(r.get('id', r.get('member_id', ''))): r for r in postgis_results}
        
        # 各Shapely結果をPostGISと比較
        for shapely_item in shapely_results:
            item_id = str(shapely_item.get('id', shapely_item.get('member_id', '')))
            postgis_item = postgis_by_id.get(item_id)
            
            detail = self._compare_single_item(
                shapely_item,
                postgis_item,
                item_id
            )
            
            report.details.append(detail)
            report.total_members += 1
            
            if detail.status == 'ok':
                report.ok_count += 1
            elif detail.status == 'warning':
                report.warning_count += 1
            else:
                report.error_count += 1
            
            report.total_area_diff_sqm += abs(detail.area_diff_sqm)
            report.total_formwork_diff_sqm += abs(detail.formwork_diff_sqm)
        
        # PostGISにしか存在しない項目をチェック
        processed_ids = {str(r.get('id', r.get('member_id', ''))) for r in shapely_results}
        for postgis_id, postgis_item in postgis_by_id.items():
            if postgis_id not in processed_ids:
                detail = DifferenceDetail(
                    member_id=postgis_id,
                    member_type=postgis_item.get('type', 'unknown'),
                    member_name=postgis_item.get('name'),
                    shapely_result=None,
                    postgis_result=CalculationResult(
                        method='postgis',
                        area_sqm=postgis_item.get('area_sqm', 0),
                        perimeter_m=postgis_item.get('perimeter_m', 0),
                        formwork_area_sqm=postgis_item.get('formwork_area_sqm', 0)
                    ),
                    status='warning',
                    message='PostGISにのみ存在（AI検出なし）'
                )
                report.details.append(detail)
                report.total_members += 1
                report.warning_count += 1
        
        return report
    
    def _compare_single_item(
        self,
        shapely_item: Dict[str, Any],
        postgis_item: Optional[Dict[str, Any]],
        item_id: str
    ) -> DifferenceDetail:
        """単一項目の比較"""
        
        shapely_result = CalculationResult(
            method='shapely',
            area_sqm=shapely_item.get('area_m2', shapely_item.get('area_sqm', 0)),
            perimeter_m=shapely_item.get('perimeter_m', 0),
            formwork_area_sqm=shapely_item.get('wall_area_m2', shapely_item.get('formwork_area_sqm', 0))
        )
        
        if postgis_item is None:
            return DifferenceDetail(
                member_id=item_id,
                member_type=shapely_item.get('type', shapely_item.get('category', 'unknown')),
                member_name=shapely_item.get('name'),
                shapely_result=shapely_result,
                postgis_result=None,
                status='warning',
                message='Shapelyにのみ存在（DB未保存）'
            )
        
        postgis_result = CalculationResult(
            method='postgis',
            area_sqm=postgis_item.get('net_area_sqm', postgis_item.get('area_sqm', 0)),
            perimeter_m=postgis_item.get('perimeter_m', 0),
            volume_m3=postgis_item.get('net_volume_m3', 0),
            formwork_area_sqm=postgis_item.get('formwork_area_sqm', 0)
        )
        
        # 差異計算
        area_diff = shapely_result.area_sqm - postgis_result.area_sqm
        area_base = max(shapely_result.area_sqm, postgis_result.area_sqm, 0.001)
        area_diff_percent = abs(area_diff) / area_base * 100
        
        perimeter_diff = shapely_result.perimeter_m - postgis_result.perimeter_m
        perimeter_base = max(shapely_result.perimeter_m, postgis_result.perimeter_m, 0.001)
        perimeter_diff_percent = abs(perimeter_diff) / perimeter_base * 100
        
        formwork_diff = (shapely_result.formwork_area_sqm or 0) - (postgis_result.formwork_area_sqm or 0)
        formwork_base = max(shapely_result.formwork_area_sqm or 0, postgis_result.formwork_area_sqm or 0, 0.001)
        formwork_diff_percent = abs(formwork_diff) / formwork_base * 100
        
        # 判定
        max_diff_percent = max(area_diff_percent, perimeter_diff_percent, formwork_diff_percent)
        
        if max_diff_percent >= self.error_threshold:
            status = 'error'
            message = f'差異 {max_diff_percent:.1f}% - 要確認'
        elif max_diff_percent >= self.warning_threshold:
            status = 'warning'
            message = f'差異 {max_diff_percent:.1f}% - 許容範囲内だが確認推奨'
        else:
            status = 'ok'
            message = None
        
        return DifferenceDetail(
            member_id=item_id,
            member_type=shapely_item.get('type', shapely_item.get('category', 'unknown')),
            member_name=shapely_item.get('name'),
            shapely_result=shapely_result,
            postgis_result=postgis_result,
            area_diff_sqm=area_diff,
            area_diff_percent=area_diff_percent,
            perimeter_diff_m=perimeter_diff,
            perimeter_diff_percent=perimeter_diff_percent,
            formwork_diff_sqm=formwork_diff,
            formwork_diff_percent=formwork_diff_percent,
            status=status,
            message=message
        )
    
    def format_report(self, report: DifferenceReport) -> str:
        """レポートを人間可読形式でフォーマット"""
        lines = [
            "=" * 60,
            "計算差異検出レポート",
            "=" * 60,
            f"プロジェクトID: {report.project_id}",
            f"検出日時: {report.calculated_at.isoformat()}",
            "",
            "【サマリー】",
            f"  総部材数: {report.total_members}",
            f"  OK: {report.ok_count}",
            f"  警告: {report.warning_count}",
            f"  エラー: {report.error_count}",
            "",
            f"  面積差異合計: {report.total_area_diff_sqm:.2f} m²",
            f"  型枠差異合計: {report.total_formwork_diff_sqm:.2f} m²",
            "",
            "【閾値設定】",
            f"  警告閾値: {report.warning_threshold_percent}%",
            f"  エラー閾値: {report.error_threshold_percent}%",
            "",
        ]
        
        if report.warning_count > 0 or report.error_count > 0:
            lines.append("【差異詳細】")
            for detail in report.details:
                if detail.status in ('warning', 'error'):
                    icon = '⚠️' if detail.status == 'warning' else '❌'
                    lines.append(f"  {icon} {detail.member_type} {detail.member_id}")
                    if detail.message:
                        lines.append(f"     {detail.message}")
                    if detail.shapely_result and detail.postgis_result:
                        lines.append(f"     Shapely: {detail.shapely_result.area_sqm:.2f}m²")
                        lines.append(f"     PostGIS: {detail.postgis_result.area_sqm:.2f}m²")
                        lines.append(f"     差異: {detail.area_diff_sqm:.2f}m² ({detail.area_diff_percent:.1f}%)")
                    lines.append("")
        else:
            lines.append("✅ 全ての計算結果が一致しています")
        
        lines.append("=" * 60)
        
        return "\n".join(lines)
