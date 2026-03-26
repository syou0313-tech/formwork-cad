"""
JACIC (日本建設情報総合センター) 標準フォーマット出力

このモジュールは、積算データをJACIC BCS.CSV形式で出力し、
既存の積算ソフト（Gaia、Cost-Navi、Tetra等）との連携を実現します。

JACIC BCS.CSV仕様:
- エンコーディング: Shift-JIS
- 区切り文字: カンマ
- 引用符: ダブルクォート
- ヘッダー行: あり
"""

import csv
import io
from typing import List
from app.db.models import EstimationItem


class JACICExporter:
    """JACIC BCS.CSV形式エクスポーター"""
    
    # JACIC標準カラム定義
    JACIC_COLUMNS = [
        "工種コード",
        "種別コード",
        "細別コード",
        "名称",
        "規格",
        "単位",
        "数量",
        "単価",
        "金額",
        "備考"
    ]
    
    # 工種コードマッピング（型枠工事関連）
    CONSTRUCTION_TYPE_MAP = {
        "formwork": "03",      # 型枠工事
        "concrete": "02",      # コンクリート工事
        "rebar": "04",         # 鉄筋工事
        "earthwork": "01",     # 土工事
        "foundation": "05",    # 基礎工事
        "other": "99"          # その他
    }
    
    # 型枠種別コードマッピング
    FORMWORK_TYPE_MAP = {
        "wall": "01",          # 壁型枠
        "slab": "02",          # スラブ型枠
        "beam": "03",          # 梁型枠
        "column": "04",        # 柱型枠
        "foundation": "05",    # 基礎型枠
        "other": "99"          # その他
    }
    
    def export_to_jacic_bcs(
        self, 
        items: List[EstimationItem],
        output_path: str = None
    ) -> str:
        """
        JACIC BCS.CSV形式で出力
        
        Args:
            items: 積算項目リスト
            output_path: 出力先パス（Noneの場合はメモリ上に生成）
        
        Returns:
            CSV文字列（Shift-JISエンコード済み）
        """
        # メモリ上にCSVを生成
        output = io.StringIO()
        writer = csv.writer(output, quoting=csv.QUOTE_ALL)
        
        # ヘッダー
        writer.writerow(self.JACIC_COLUMNS)
        
        # データ行
        for item in items:
            row = self._item_to_jacic_row(item)
            writer.writerow(row)
        
        # CSV文字列を取得
        csv_content = output.getvalue()
        output.close()
        
        # Shift-JISに変換
        csv_bytes = csv_content.encode('shift-jis', errors='replace')
        
        # ファイルに保存する場合
        if output_path:
            with open(output_path, 'wb') as f:
                f.write(csv_bytes)
        
        return csv_bytes
    
    def _item_to_jacic_row(self, item: EstimationItem) -> List[str]:
        """
        EstimationItemをJACIC行データに変換
        
        Args:
            item: 積算項目
        
        Returns:
            JACIC行データ
        """
        # 工種コードを取得
        construction_code = self._get_construction_code(item)
        
        # 種別コードを取得
        type_code = self._get_type_code(item)
        
        # 細別コードを取得
        detail_code = self._get_detail_code(item)
        
        # 金額を計算
        total_amount = item.quantity * item.unit_price if item.unit_price else 0.0
        
        # 規格（仕様）を取得
        specification = self._get_specification(item)
        
        # 備考を取得
        notes = self._get_notes(item)
        
        return [
            construction_code,
            type_code,
            detail_code,
            item.name,
            specification,
            item.unit,
            f"{item.quantity:.2f}",
            f"{item.unit_price:.0f}" if item.unit_price else "0",
            f"{total_amount:.0f}",
            notes
        ]
    
    def _get_construction_code(self, item: EstimationItem) -> str:
        """
        工種コードを取得
        
        Args:
            item: 積算項目
        
        Returns:
            工種コード（2桁）
        """
        # item.codeから推定（例: "03-01-01" → "03"）
        if item.code and "-" in item.code:
            parts = item.code.split("-")
            if len(parts) >= 1:
                return parts[0]
        
        # item.nameから推定
        name_lower = item.name.lower()
        if "型枠" in item.name or "formwork" in name_lower:
            return self.CONSTRUCTION_TYPE_MAP["formwork"]
        elif "コンクリート" in item.name or "concrete" in name_lower:
            return self.CONSTRUCTION_TYPE_MAP["concrete"]
        elif "鉄筋" in item.name or "rebar" in name_lower:
            return self.CONSTRUCTION_TYPE_MAP["rebar"]
        elif "土工" in item.name or "earthwork" in name_lower:
            return self.CONSTRUCTION_TYPE_MAP["earthwork"]
        else:
            return self.CONSTRUCTION_TYPE_MAP["other"]
    
    def _get_type_code(self, item: EstimationItem) -> str:
        """
        種別コードを取得
        
        Args:
            item: 積算項目
        
        Returns:
            種別コード（2桁）
        """
        # item.codeから推定（例: "03-01-01" → "01"）
        if item.code and "-" in item.code:
            parts = item.code.split("-")
            if len(parts) >= 2:
                return parts[1]
        
        # item.nameから推定（型枠の場合）
        name_lower = item.name.lower()
        if "壁" in item.name or "wall" in name_lower:
            return self.FORMWORK_TYPE_MAP["wall"]
        elif "スラブ" in item.name or "slab" in name_lower:
            return self.FORMWORK_TYPE_MAP["slab"]
        elif "梁" in item.name or "beam" in name_lower:
            return self.FORMWORK_TYPE_MAP["beam"]
        elif "柱" in item.name or "column" in name_lower:
            return self.FORMWORK_TYPE_MAP["column"]
        elif "基礎" in item.name or "foundation" in name_lower:
            return self.FORMWORK_TYPE_MAP["foundation"]
        else:
            return self.FORMWORK_TYPE_MAP["other"]
    
    def _get_detail_code(self, item: EstimationItem) -> str:
        """
        細別コードを取得
        
        Args:
            item: 積算項目
        
        Returns:
            細別コード（2桁）
        """
        # item.codeから推定（例: "03-01-01" → "01"）
        if item.code and "-" in item.code:
            parts = item.code.split("-")
            if len(parts) >= 3:
                return parts[2]
        
        # item.nameから推定
        if "打放し" in item.name or "exposed" in item.name.lower():
            return "01"
        elif "普通" in item.name or "normal" in item.name.lower():
            return "02"
        elif "化粧" in item.name or "decorative" in item.name.lower():
            return "03"
        else:
            return "99"
    
    def _get_specification(self, item: EstimationItem) -> str:
        """
        規格（仕様）を取得
        
        Args:
            item: 積算項目
        
        Returns:
            規格文字列
        """
        # 材料費、労務費、経費から規格を推定
        specs = []
        
        if item.material_cost > 0:
            specs.append(f"材料費:{item.material_cost:.0f}円")
        
        if item.labor_cost > 0:
            specs.append(f"労務費:{item.labor_cost:.0f}円")
        
        if item.expense_cost > 0:
            specs.append(f"経費:{item.expense_cost:.0f}円")
        
        return " ".join(specs) if specs else ""
    
    def _get_notes(self, item: EstimationItem) -> str:
        """
        備考を取得
        
        Args:
            item: 積算項目
        
        Returns:
            備考文字列
        """
        notes = []
        
        if item.is_compound:
            notes.append("複合項目")
        
        if item.is_locked:
            notes.append("ロック済み")
        
        if item.source_id:
            notes.append(f"ソースID:{item.source_id}")
        
        return " ".join(notes) if notes else ""
