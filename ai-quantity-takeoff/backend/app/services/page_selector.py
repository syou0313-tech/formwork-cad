"""
ページセレクター - スマートページ選択ロジック

100ページPDFから積算対象ページのみを自動抽出する機能
SemanticStructurePageClassifierを活用
"""

from typing import List, Dict, Optional
from enum import Enum
import fitz  # PyMuPDF

from app.services.semantic_structure_classifier import (
    get_semantic_page_classifier,
    StructurePageType
)


class PagePriority(Enum):
    """ページ優先度（積算作業での重要度）"""
    CRITICAL = 1      # 伏図（柱・梁配置）
    HIGH = 2          # 断面図（階高・開口）
    MEDIUM = 3        # 部材リスト（サイズ確認）
    LOW = 4           # 詳細図
    SKIP = 99         # 積算対象外


# ページタイプと優先度のマッピング
PAGE_TYPE_PRIORITY = {
    StructurePageType.PLAN_FLOOR: PagePriority.CRITICAL,
    StructurePageType.FOUNDATION: PagePriority.CRITICAL,
    StructurePageType.SECTION: PagePriority.HIGH,
    StructurePageType.MEMBER_LIST: PagePriority.MEDIUM,
    StructurePageType.DETAIL: PagePriority.LOW,
    StructurePageType.ELEVATION: PagePriority.LOW,
    StructurePageType.COVER: PagePriority.SKIP,
    StructurePageType.OTHER: PagePriority.SKIP,
}


class PageSelector:
    """
    スマートページセレクター
    
    PDFから積算に必要なページのみを抽出し、優先度付けを行う
    """
    
    def __init__(self, use_ai: bool = False):
        """
        Args:
            use_ai: TrueならVertex AI使用、Falseならルールベース（高速）
        """
        self.classifier = get_semantic_page_classifier(use_ai=use_ai)
    
    def get_pdf_page_count(self, pdf_path: str) -> int:
        """PDFの総ページ数を取得"""
        with fitz.open(pdf_path) as doc:
            return len(doc)
    
    def analyze_pdf(self, pdf_path: str, quick_scan: bool = True) -> Dict:
        """
        PDFを分析し、ページ構成を返す
        
        Args:
            pdf_path: PDFファイルパス
            quick_scan: Trueなら最初の数ページ + サンプリングで高速分析
            
        Returns:
            {
                "total_pages": 100,
                "estimation_pages": [...],
                "summary": {...}
            }
        """
        total_pages = self.get_pdf_page_count(pdf_path)
        
        if quick_scan and total_pages > 20:
            # 高速モード: 最初の10ページ + 10ページごとにサンプリング
            pages_to_scan = list(range(min(10, total_pages)))
            pages_to_scan.extend(range(10, total_pages, 10))
            pages_to_scan = sorted(set(pages_to_scan))
        else:
            # フルスキャン
            pages_to_scan = list(range(total_pages))
        
        results = []
        for page_num in pages_to_scan:
            try:
                classification = self.classifier.classify_page_rule_based(pdf_path, page_num)
                page_type = classification.get("page_type", StructurePageType.OTHER)
                floor = classification.get("floor")
                estimation_value = classification.get("estimation_value", "")
                
                # 優先度を決定
                if isinstance(page_type, StructurePageType):
                    priority = PAGE_TYPE_PRIORITY.get(page_type, PagePriority.SKIP)
                else:
                    priority = PagePriority.SKIP
                
                results.append({
                    "page_num": page_num,
                    "page_type": page_type.value if isinstance(page_type, StructurePageType) else str(page_type),
                    "floor": floor,
                    "estimation_value": estimation_value,
                    "priority": priority.value,
                    "priority_name": priority.name,
                    "is_estimation_target": priority != PagePriority.SKIP
                })
            except Exception as e:
                print(f"⚠️ Page {page_num} 分類エラー: {e}")
                results.append({
                    "page_num": page_num,
                    "page_type": "error",
                    "floor": None,
                    "estimation_value": None,
                    "priority": PagePriority.SKIP.value,
                    "priority_name": "SKIP",
                    "is_estimation_target": False
                })
        
        return {
            "total_pages": total_pages,
            "scanned_pages": len(results),
            "estimation_pages": [r for r in results if r["is_estimation_target"]],
            "all_pages": results,
            "summary": self._create_summary(results, total_pages)
        }
    
    def _create_summary(self, results: List[Dict], total_pages: int) -> Dict:
        """分析サマリーを作成"""
        type_counts = {}
        priority_counts = {p.name: 0 for p in PagePriority}
        
        for r in results:
            page_type = r["page_type"]
            type_counts[page_type] = type_counts.get(page_type, 0) + 1
            priority_counts[r["priority_name"]] = priority_counts.get(r["priority_name"], 0) + 1
        
        estimation_count = sum(1 for r in results if r["is_estimation_target"])
        
        return {
            "total_pages": total_pages,
            "scanned_pages": len(results),
            "estimation_target_count": estimation_count,
            "skip_count": len(results) - estimation_count,
            "by_type": type_counts,
            "by_priority": priority_counts
        }
    
    def select_pages_for_estimation(
        self, 
        pdf_path: str,
        include_types: Optional[List[str]] = None,
        exclude_pages: Optional[List[int]] = None,
        max_pages: Optional[int] = None
    ) -> List[Dict]:
        """
        積算に必要なページを選択
        
        Args:
            pdf_path: PDFファイルパス
            include_types: 含めるページタイプのリスト（省略時は自動判定）
            exclude_pages: 除外するページ番号のリスト
            max_pages: 最大ページ数
            
        Returns:
            [
                {"page_num": 5, "type": "plan_floor", "floor": "1F", "priority": 1},
                ...
            ]
        """
        analysis = self.analyze_pdf(pdf_path)
        estimation_pages = analysis["estimation_pages"]
        
        # フィルタリング
        if include_types:
            estimation_pages = [
                p for p in estimation_pages 
                if p["page_type"] in include_types
            ]
        
        if exclude_pages:
            estimation_pages = [
                p for p in estimation_pages 
                if p["page_num"] not in exclude_pages
            ]
        
        # 優先度順にソート
        estimation_pages.sort(key=lambda x: (x["priority"], x["page_num"]))
        
        # ページ数制限
        if max_pages:
            estimation_pages = estimation_pages[:max_pages]
        
        return estimation_pages


# シングルトンインスタンス
_page_selector_instance: Optional[PageSelector] = None


def get_page_selector(use_ai: bool = False) -> PageSelector:
    """ページセレクターを取得"""
    global _page_selector_instance
    if _page_selector_instance is None or _page_selector_instance.classifier.use_ai != use_ai:
        _page_selector_instance = PageSelector(use_ai=use_ai)
    return _page_selector_instance
