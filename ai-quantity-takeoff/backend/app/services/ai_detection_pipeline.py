"""
AI検出パイプライン統合サービス

PDF/画像 → ページ分類 → 部材検出 → 寸法抽出 → DB登録

このサービスが全体のオーケストレーションを担う
"""

import os
from typing import Dict, List, Optional, Tuple
from pydantic import BaseModel
from datetime import datetime
from shapely.geometry import Polygon


class PipelineResult(BaseModel):
    """パイプライン実行結果"""
    project_id: str
    drawing_id: str
    status: str  # success, partial, failed
    pages_analyzed: int
    members_detected: Dict[str, int]  # タイプ別検出数
    dimensions_extracted: int
    db_records_created: int
    execution_time_ms: int
    errors: List[str] = []
    # Phase 5: 型枠計算結果
    formwork_estimation: Optional[Dict] = None


class AIDetectionPipeline:
    """
    AI検出パイプライン
    
    PDF/画像ファイルから自動的に部材を検出し、DBに登録する
    """
    
    def __init__(self, use_ai: bool = True):
        self.use_ai = use_ai
        
        # 各サービスを遅延初期化
        self._classifier = None
        self._detector = None
        self._extractor = None
    
    def _get_classifier(self):
        if self._classifier is None:
            from app.services.semantic_structure_classifier import SemanticStructurePageClassifier
            self._classifier = SemanticStructurePageClassifier(use_ai=self.use_ai)
        return self._classifier
    
    def _get_detector(self):
        if self._detector is None:
            from app.services.member_detection_service import MemberDetectionService
            self._detector = MemberDetectionService(use_ai=self.use_ai)
        return self._detector
    
    def _get_extractor(self):
        if self._extractor is None:
            from app.services.dimension_extractor_service import DimensionExtractorService
            self._extractor = DimensionExtractorService(use_ai=self.use_ai)
        return self._extractor
    
    def _get_placement_extractor(self):
        if not hasattr(self, '_placement_extractor') or self._placement_extractor is None:
            from app.services.placement_extractor_service import PlacementExtractorService
            self._placement_extractor = PlacementExtractorService(use_ai=self.use_ai)
        return self._placement_extractor

    
    async def run_pipeline(
        self,
        project_id: str,
        drawing_id: str,
        image_dir: str
    ) -> PipelineResult:
        """
        パイプラインを実行
        
        Args:
            project_id: プロジェクトID
            drawing_id: 図面ID
            image_dir: 画像ファイルのディレクトリ
            
        Returns:
            パイプライン実行結果
        """
        import time
        start_time = time.time()
        
        errors = []
        
        try:
            # 画像ファイルを取得
            png_files = sorted([
                f for f in os.listdir(image_dir)
                if f.endswith('.png')
            ], key=lambda x: self._extract_page_num(x))
            
            if not png_files:
                return PipelineResult(
                    project_id=project_id,
                    drawing_id=drawing_id,
                    status="failed",
                    pages_analyzed=0,
                    members_detected={},
                    dimensions_extracted=0,
                    db_records_created=0,
                    execution_time_ms=int((time.time() - start_time) * 1000),
                    errors=["No PNG files found in directory"]
                )
            
            # Phase 1: ページ分類
            print(f"[INFO] Phase 1: Page Classification ({len(png_files)} pages)")
            # Phase 1: ページ分類 (Gemini未使用、簡易ロジックまたは全ページ対象)
            # AI APIコスト削減のため、今回は全てのPNGを「伏図」とみなして処理する（テスト用）
            print(f"[INFO] Phase 1: Page Classification ({len(png_files)} pages)")
            
            classification_results = []
            for i, filename in enumerate(png_files):
                filepath = os.path.join(image_dir, filename)
                # 仮の分類結果
                result = {
                    "page_num": i + 1,
                    "page_type": "plan_floor", # 強制的に伏図扱い
                    "floor": "2F", # 仮の階
                    "confidence": 1.0,
                    "filename": filename,
                    "filepath": filepath
                }
                classification_results.append(result)
            
            # estimation_pages 構造を手動作成
            estimation_pages = {
                "plan_floor": list(range(len(png_files))),
                "member_list": [] 
            }
            # classifier = self._get_classifier() # 一旦未使用
            print(f"[DEBUG] Estimation Pages: {estimation_pages}")
            
            # Phase 2 & 3: 部材検出・寸法抽出 (統合プロセス)
            # Gemini Vision APIで一括解析する
            print(f"[INFO] Phase 2&3: AI Analysis with Gemini ({len(estimation_pages['plan_floor'])} pages)")
            
            detection_results = []
            dimension_results = []
            merged_data = {} # 最終的な統合データ

            from app.services.gemini_service import get_gemini_service
            gemini = get_gemini_service()

            # プロンプト定義 (部材検出・寸法抽出用)
            # JSON形式での出力を厳密に指示
            DETECTION_PROMPT = """
            あなたは建築積算の専門家です。この構造図（伏図）から、以下の部材情報を抽出してください。
            1. 柱 (C, P)
            2. 梁 (G, B, RG, RB, FG, FB)
            3. 壁 (W, EW)
            4. スラブ (S, FS, CS)

            応答は以下の例に従い、厳密なJSON形式のみで出力してください。Markdownコードブロックは不要です。
            
            {
              "C1": {
                "type": "column",
                "count": 4,
                "dimensions": { "width_mm": 600, "depth_mm": 600 },
                "locations": ["X1-Y1", "X2-Y2"] 
              },
              "G1": {
                "type": "girder",
                "count": 2,
                "dimensions": { "width_mm": 400, "depth_mm": 800 }
              },
              "W1": {
                "type": "wall",
                "count": 1,
                "dimensions": { "thickness_mm": 200 }
              }
            }

            画像内の文字を読み取り、符号（symbol）、個数（count）、可能な限りの寸法（dimensions）、およびグリッド位置（locations）を抽出してください。
            寸法が読み取れない場合は省略可です。
            """

            for page_idx in estimation_pages["plan_floor"]:
                if page_idx < len(classification_results):
                    page_info = classification_results[page_idx]
                    filepath = page_info.get("filepath")
                    
                    if filepath:
                        print(f"[INFO] Analyzing {page_info.get('filename')} with Gemini...")
                        
                        # Gemini API呼び出し
                        analysis_result = gemini.analyze_image(filepath, DETECTION_PROMPT)
                        
                        if "error" in analysis_result:
                            # エラー時はログに出してスキップ（あるいはリトライロジック）
                            print(f"[WARN] Analysis failed for {page_info.get('filename')}: {analysis_result['error']}")
                            errors.append(f"Analysis failed for {page_info.get('filename')}")
                        else:
                            # 結果をマージ
                            current_floor = page_info.get("floor") or "1F"
                            
                            for symbol, data in analysis_result.items():
                                if symbol not in merged_data:
                                    merged_data[symbol] = {
                                        "total": 0,
                                        "floors": {},
                                        "dimensions": {},
                                        "positions": [],
                                        "type": data.get("type", "unknown")
                                    }
                                
                                # カウント加算
                                count = data.get("count", 1)
                                merged_data[symbol]["total"] += count
                                merged_data[symbol]["floors"][current_floor] = merged_data[symbol]["floors"].get(current_floor, 0) + count
                                
                                # 寸法情報の更新（情報が多い方を優先するなど、改良余地あり）
                                if data.get("dimensions"):
                                    merged_data[symbol]["dimensions"].update(data["dimensions"])
                                
                                # 位置情報の追記
                                if data.get("locations"):
                                    merged_data[symbol]["positions"].extend(data["locations"])

            print(f"[INFO] AI Analysis Completed. Detected Symbols: {list(merged_data.keys())}")
            
            # Phase 4: DB登録
            print("[INFO] Phase 4: DB Registration")
            db_records = await self._register_to_db(project_id, merged_data)
            
            # Phase 5: 型枠計算
            print("[INFO] Phase 5: Formwork Calculation")
            formwork_result = await self._calculate_formwork(project_id, merged_data)
            
            # 統計
            members_detected = {
                "columns": sum(1 for s in merged_data.keys() if s.startswith("C")),
                "girders": sum(1 for s in merged_data.keys() if s.startswith("G")),
                "beams": sum(1 for s in merged_data.keys() if s.startswith("B")),
                "walls": sum(1 for s in merged_data.keys() if s.startswith("W")),
                "slabs": sum(1 for s in merged_data.keys() if s.startswith("S")),
            }
            
            dimensions_extracted = sum(len(r.members) for r in dimension_results)
            
            return PipelineResult(
                project_id=project_id,
                drawing_id=drawing_id,
                status="success",
                pages_analyzed=len(png_files),
                members_detected=members_detected,
                dimensions_extracted=dimensions_extracted,
                db_records_created=db_records,
                execution_time_ms=int((time.time() - start_time) * 1000),
                errors=errors,
                formwork_estimation=formwork_result
            )
            
        except Exception as e:
            import traceback
            traceback.print_exc()
            errors.append(str(e))
            
            return PipelineResult(
                project_id=project_id,
                drawing_id=drawing_id,
                status="failed",
                pages_analyzed=0,
                members_detected={},
                dimensions_extracted=0,
                db_records_created=0,
                execution_time_ms=int((time.time() - start_time) * 1000),
                errors=errors
            )
    
    def _extract_page_num(self, filename: str) -> int:
        """ファイル名からページ番号を抽出"""
        import re
        match = re.search(r'page(\d+)', filename)
        return int(match.group(1)) if match else 0
    
    async def _register_to_db(
        self,
        project_id: str,
        merged_data: Dict[str, Dict]
    ) -> int:
        """
        検出結果をDBに登録
        
        AIが見たままのデータを全て記録する。
        フィルタリングせず、ありのままを 'ai_suggestion' ステータスで保存。
        """
        from app.db.database import async_session_maker
        from app.models.spatial import SpatialColumn, SpatialBeam, SpatialWall, SpatialSlab
        # MemberMasterはspatial.pyではなく、正体不明の場所からロードされているが、
        # ここでは MemberMaster という名前で参照できているのでそのままにする。
        # ただし、NoReferencedTableError回避のため SpatialNode をロードする
        from app.models.spatial_graph import SpatialNode
        from app.models.spatial import MemberMaster
        from app.services.dimension_collector_service import get_dimension_collector_service
        from sqlalchemy import select
        from geoalchemy2.shape import from_shape
        from shapely.geometry import Polygon
        from uuid import UUID

        records = 0
        created_count = 0 # 初期化（スコープ確保）
        collector = get_dimension_collector_service()
        
        async with async_session_maker() as db:
            try:
                project_uuid = UUID(project_id)
                
                for symbol, data in merged_data.items():
                    total_count = data.get("total", 0)
                    dims = data.get("dimensions", {})
                    floors_map = data.get("floors", {}) # {"1F": 2, "2F": 1}
                    positions = data.get("positions", [])
                    
                    if total_count == 0:
                        continue

                    # 1. 部材タイプ判定
                    member_type = dims.get("type")
                    if not member_type:
                        if symbol.startswith("C"):
                            member_type = "column"
                        elif symbol.startswith("G"):
                            member_type = "girder" 
                        elif symbol.startswith("B"):
                            member_type = "beam"
                        elif symbol.startswith("W"):
                            member_type = "wall"
                        elif symbol.startswith("S"):
                            member_type = "slab"
                        else:
                            member_type = "other"

                    # 2. MemberMaster 確認・作成
                    # AIが検出した新しい符号があればマスターに仮登録する
                    stmt = select(MemberMaster).where(
                        MemberMaster.project_id == project_uuid,
                        MemberMaster.member_code == symbol
                    )
                    result = await db.execute(stmt)
                    master = result.scalar_one_or_none()
                    
                    if not master:
                        master = MemberMaster(
                            project_id=project_uuid,
                            member_code=symbol,
                            member_type=str(data.get("type", "unknown")),
                            # member_name=..., # 必要に応じて追加
                            verified_by_user=False,
                            detected_by_ai=True,
                            ai_confidence=0.8 # 仮
                        )
                        # 寸法情報をマスターに反映
                        if dims.get("width_mm"): master.width_mm = float(dims["width_mm"])
                        if dims.get("depth_mm"): master.depth_mm = float(dims["depth_mm"])
                        if dims.get("height_mm"): master.height_mm = float(dims["height_mm"])
                        if dims.get("thickness_mm"): master.thickness_mm = float(dims["thickness_mm"])
                        
                        db.add(master)
                        await db.flush() # ID生成のためflush
                        print(f"  [NEW] MemberMaster created: {symbol}")

                    # 3. Spatialレコード作成 (Raw & Refine)
                    # -------------------------------------------------------------
                    
                    created_count = 0 # 初期化
                    
                    # 階ごとに処理
                    for floor_name, count_in_floor in floors_map.items():
                        # TODO: DimensionCollectorServiceにget_floor_level_mmを追加する
                        # floor_level = collector.get_floor_level_mm(floor_name)
                        floor_level = 0.0  # 仮置き
                        height_mm = collector.get_floor_height(floor_name) * 1000
                        
                        for i in range(count_in_floor):
                            # グリッド位置の割り当て（あれば使う、なけれはダミー）
                            grid_pos = {}
                            if positions:
                                raw_pos = positions.pop(0) # リストから取り出す
                                if isinstance(raw_pos, dict):
                                    grid_pos = raw_pos
                                elif isinstance(raw_pos, str):
                                    # 文字列の場合の簡易パース (例: "X1-Y1")
                                    parts = raw_pos.split("-")
                                    if len(parts) >= 2:
                                        grid_pos = {"x_label": parts[0], "y_label": parts[1]}
                                    else:
                                        # 解析不能ならダミー
                                        grid_pos = {"x_label": raw_pos, "y_label": ""}
                            
                            # 座標計算（XY）
                            x, y = self._calculate_coordinates(grid_pos, i)
                            
                            # ジオメトリ生成 (Polygon)
                            geometry = from_shape(self._create_geometry(member_type, x, y, dims), srid=4326)
                            
                            if member_type == "column":
                                # 柱
                                spatial_record = SpatialColumn(
                                    project_id=project_uuid,
                                    member_master_id=master.id,
                                    width_mm=float(dims.get("width_mm", 500)),
                                    depth_mm=float(dims.get("depth_mm", 500)),
                                    height_mm=height_mm,
                                    column_type_name=str(data.get("type", "unknown")),
                                    
                                    # 必須フィールド
                                    layer="L1_AI",
                                    status="ai_suggestion",
                                    confidence=float(data.get("confidence", 0.8)),
                                    edited_by_user=False,
                                    original_ai_data=data,  # Raw Data
                                    
                                    # 幾何学
                                    geometry=geometry,
                                    
                                    # 階層
                                    floor=floor_name,
                                    floor_level_mm=floor_level,
                                    z_offset_mm=0,
                                    
                                    # 配置
                                    grid_x=grid_pos.get("x_label"),
                                    grid_y=grid_pos.get("y_label"),
                                    offset_x_mm=0,
                                    offset_y_mm=0,
                                    member_name=symbol,
                                    
                                    # 出典
                                    source_page=1  # 仮
                                )
                                db.add(spatial_record)
                                
                            elif member_type == "beam" or member_type == "girder":
                                # 梁
                                spatial_record = SpatialBeam(
                                    project_id=project_uuid,
                                    member_master_id=master.id,
                                    width_mm=float(dims.get("width_mm", 400)),
                                    height_mm=float(dims.get("depth_mm", 600)), # 梁せいはdepth_mmに入っていることが多い
                                    length_mm=6000.0, # 仮
                                    beam_type_name=str(data.get("type", "unknown")),
                                    
                                    layer="L1_AI",
                                    status="ai_suggestion",
                                    confidence=float(data.get("confidence", 0.8)),
                                    edited_by_user=False,
                                    original_ai_data=data,
                                    
                                    geometry=geometry,
                                    
                                    floor=floor_name,
                                    floor_level_mm=floor_level,
                                    z_offset_mm=0,
                                    
                                    member_name=symbol,
                                    source_page=1
                                )
                                db.add(spatial_record)
                            
                            elif member_type == "wall":
                                # 壁
                                spatial_record = SpatialWall(
                                    project_id=project_uuid,
                                    member_master_id=master.id,
                                    thickness_mm=float(dims.get("thickness_mm", 200)),
                                    height_mm=height_mm,
                                    wall_type_name=str(data.get("type", "unknown")),
                                    
                                    layer="L1_AI",
                                    status="ai_suggestion",
                                    confidence=float(data.get("confidence", 0.8)),
                                    edited_by_user=False,
                                    original_ai_data=data,
                                    
                                    geometry=geometry,
                                    
                                    floor=floor_name,
                                    floor_level_mm=floor_level,
                                    z_offset_mm=0,
                                    
                                    member_name=symbol,
                                    source_page=1
                                )
                                db.add(spatial_record)
                                
                            elif member_type == "slab":
                                # スラブ
                                spatial_record = SpatialSlab(
                                    project_id=project_uuid,
                                    member_master_id=master.id,
                                    thickness_mm=float(dims.get("thickness_mm", 200)),
                                    slab_type_name=str(data.get("type", "unknown")),
                                    
                                    layer="L1_AI",
                                    status="ai_suggestion",
                                    confidence=float(data.get("confidence", 0.8)),
                                    edited_by_user=False,
                                    original_ai_data=data,
                                    
                                    geometry=geometry,
                                    
                                    floor=floor_name,
                                    floor_level_mm=floor_level,
                                    z_offset_mm=0,
                                    
                                    member_name=symbol,
                                    source_page=1
                                )
                                db.add(spatial_record)
                            
                            created_count += 1
                
                await db.commit()
                print(f"[INFO] DB Registration Completed. Created {created_count} records.")
                
            except Exception as e:
                await db.rollback()
                import traceback
                traceback.print_exc()
                print(f"[ERROR] DB Registration Failed: {e}")
                raise e
                
        return created_count

    def _calculate_coordinates(self, grid_pos: str, index: int = 0) -> Tuple[float, float]:
        """
        グリッド位置文字列から座標(meter)を計算
        
        簡易実装:
        - "X1-Y1" -> (0, 0)
        - スパンは6mと仮定
        - グリッドがない場合は、indexに基づいて少しずらして配置
        """
        span = 6.0
        x = 0.0
        y = 0.0
        
        if not grid_pos:
            return (index * 2.0, 0.0) # ダミー配置: 横に並べる
            
        try:
            # Xn-Ym 形式を簡易パース
            # 数値を取り出して座標化
            import re
            x_match = re.search(r'X(\d+)', grid_pos)
            y_match = re.search(r'Y(\d+)', grid_pos)
            
            if x_match:
                x = (int(x_match.group(1)) - 1) * span
            if y_match:
                y = (int(y_match.group(1)) - 1) * span
                
            # スラッシュ区切り（梁など） X1/Y1-Y2
            # この場合は始点を採用
            return x, y
            
        except Exception:
            return (index * 2.0, 0.0)

    def _create_geometry(self, member_type: str, x: float, y: float, dims: Dict) -> Polygon:
        """部材形状のPolygonを作成"""
        from shapely.geometry import box
        
        # 寸法（メートル換算）
        w = (dims.get("width_mm") or 500) / 1000.0
        d = (dims.get("depth_mm") or dims.get("thickness_mm") or 500) / 1000.0
        
        # 中心座標からBoxを作成
        if member_type == "column":
            return box(x - w/2, y - d/2, x + w/2, y + d/2)
        elif member_type in ["girder", "beam"]:
            # 梁はX方向に伸びると仮定（簡易）
            length = 6.0
            width = w
            return box(x, y - width/2, x + length, y + width/2)
        elif member_type == "wall":
            # 壁はY方向に伸びると仮定（簡易）
            length = 6.0
            thickness = d
            return box(x - thickness/2, y, x + thickness/2, y + length)
        elif member_type == "slab":
            # スラブはグリッド1区画分と仮定
            return box(x, y, x + 6.0, y + 6.0)
            
        # デフォルト
        return box(x, y, x + 1.0, y + 1.0)
    
    async def _calculate_formwork(
        self,
        project_id: str,
        merged_data: Dict[str, Dict]
    ) -> Dict:
        """
        型枠面積・コストを計算
        
        Args:
            project_id: プロジェクトID
            merged_data: 統合された検出データ
            
        Returns:
            型枠計算結果
        """
        from app.services.formwork_integration_service import get_formwork_integration_service
        
        service = get_formwork_integration_service()
        result = service.process_detection_result(
            project_id=project_id,
            merged_data=merged_data,
            floor_height_m=2.8,
            beam_span_m=6.0
        )
        
        # サマリーを出力
        print(f"  Formwork Area: {result.total_formwork_area_sqm} m2")
        print(f"  Formwork Cost: Yen {result.total_cost:,.0f}")
        for member_type, area in result.summary.items():
            if area > 0:
                print(f"    {member_type}: {area} m2")
        
        return result.model_dump()


# シングルトンインスタンス
_pipeline_instance: Optional[AIDetectionPipeline] = None

def get_ai_detection_pipeline(use_ai: bool = True) -> AIDetectionPipeline:
    """AI検出パイプラインを取得"""
    global _pipeline_instance
    if _pipeline_instance is None:
        _pipeline_instance = AIDetectionPipeline(use_ai=use_ai)
    return _pipeline_instance
