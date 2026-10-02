"""特殊型枠計算サービス（S1-C）

溝/釜場/人通孔/床段差/ラス/打継止め/スラブ打継の7種を計算する。

type コード:
  MIZ: 溝型枠     - width=溝幅, height=溝深さ, depth=延長
  KMB: 釜場型枠   - width=W, depth=D, height=深さ
  JTK: 人通孔型枠 - width=直径, depth=長さ
  YDS: 床段差型枠 - height=段差高さ, depth=延長
  LAS: ラス型枠   - width=幅, height=高さ
  UCH: 打継止め型枠 - width=幅, height=高さ（×箇所数は数量で対応）
  SUC: スラブ打継型枠 - height=厚さ, depth=延長
"""
import math
import logging

from src.services.formwork_result import FormworkResult
from src.services.bottom_formwork import bottom_formwork
from src.utils.jis_round import jis_round

logger = logging.getLogger(__name__)

# 特殊型枠タイプ一覧
SPECIAL_TYPES = ('MIZ', 'KMB', 'JTK', 'YDS', 'LAS', 'UCH', 'SUC')

SPECIAL_LABELS = {
    'MIZ': '溝型枠',
    'KMB': '釜場型枠',
    'JTK': '人通孔型枠',
    'YDS': '床段差型枠',
    'LAS': 'ラス型枠',
    'UCH': '打継止め型枠',
    'SUC': 'スラブ打継型枠',
}


class SpecialFormworkService:
    """特殊型枠の計算"""

    @staticmethod
    def _calc_miz(m, w, h, d) -> FormworkResult:
        """溝型枠: (底面幅 + 側面高さ×2) × 延長"""
        try:
            gross = (w + h * 2) * d
            concrete_vol = w * h * d
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='MIZ',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol,
                bottom_formwork=bottom_formwork('formula_a', w * d, unavailable='DIMENSIONS_MISSING' if w <= 0 or d <= 0 else None),
                reasons=[f"溝型枠: ({w:.3f}+{h:.3f}×2)×{d:.3f} = {jis_round(gross, 2)} m²"],
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='MIZ',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_kmb(m, w, h, d) -> FormworkResult:
        """釜場型枠: (W×2 + D×2) × 深さ + 底面(W×D)"""
        try:
            sides = (w * 2 + d * 2) * h
            bottom = w * d
            gross = sides + bottom
            concrete_vol = w * d * h
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='KMB',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol,
                bottom_formwork=bottom_formwork('formula_a', bottom, unavailable='DIMENSIONS_MISSING' if w <= 0 or d <= 0 else None),
                reasons=[f"釜場型枠: 側面({w:.3f}×2+{d:.3f}×2)×{h:.3f} + 底面{w:.3f}×{d:.3f} = {jis_round(gross, 2)} m²"],
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='KMB',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_jtk(m, w, h, d) -> FormworkResult:
        """人通孔型枠: π × 直径 × 長さ"""
        try:
            gross = math.pi * w * d
            concrete_vol = math.pi * (w / 2) ** 2 * d
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='JTK',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol,
                reasons=[f"人通孔型枠: π×{w:.3f}×{d:.3f} = {jis_round(gross, 2)} m²"],
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='JTK',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_yds(m, w, h, d) -> FormworkResult:
        """床段差型枠: 段差高さ × 延長"""
        try:
            gross = h * d
            concrete_vol = h * d * (w if w > 0 else 0.1)  # 幅がない場合は簡易
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='YDS',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol,
                reasons=[f"床段差型枠: {h:.3f}×{d:.3f} = {jis_round(gross, 2)} m²"],
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='YDS',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_las(m, w, h, d) -> FormworkResult:
        """ラス型枠: 幅 × 高さ"""
        try:
            gross = w * h
            concrete_vol = 0  # ラス型枠は体積計算なし
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='LAS',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol,
                reasons=[f"ラス型枠: {w:.3f}×{h:.3f} = {jis_round(gross, 2)} m²"],
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='LAS',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_uch(m, w, h, d) -> FormworkResult:
        """打継止め型枠: 幅 × 高さ（1箇所あたり）"""
        try:
            gross = w * h
            concrete_vol = 0
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='UCH',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol,
                reasons=[f"打継止め型枠: {w:.3f}×{h:.3f} = {jis_round(gross, 2)} m²（1箇所）"],
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='UCH',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )

    @staticmethod
    def _calc_suc(m, w, h, d) -> FormworkResult:
        """スラブ打継型枠: 厚さ × 延長"""
        try:
            gross = h * d
            concrete_vol = 0
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='SUC',
                gross_area=gross, deduction=0, net_area=gross,
                concrete_volume=concrete_vol,
                reasons=[f"スラブ打継型枠: {h:.3f}×{d:.3f} = {jis_round(gross, 2)} m²"],
            )
        except Exception as e:
            return FormworkResult(
                member_id=str(m.id), member_name=m.name, member_type='SUC',
                gross_area=0, deduction=0, net_area=0, concrete_volume=0,
                reasons=[f"計算エラー: {str(e)}"], has_error=True,
            )
