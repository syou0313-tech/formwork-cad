import google.generativeai as genai
from app.schemas import TakeoffResult, ScaleInfo, MLITComplianceSettings, FormworkSettings
from app.services.page_classifier import classify_page_type, should_skip_page
from typing import Optional, List
import json
import os
from PIL import Image

# ============================================================================
# AI Engine Configuration (Hybrid: Google AI Studio vs Vertex AI)
# ============================================================================

USE_VERTEX_AI = os.getenv("USE_VERTEX_AI", "false").lower() == "true"
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID")
GCP_REGION = os.getenv("GCP_REGION", "asia-northeast1") # Default to Tokyo

if USE_VERTEX_AI and GCP_PROJECT_ID:
    import vertexai
    from vertexai.generative_models import GenerativeModel, Part
    
    # Initialize Vertex AI (Enterprise Mode)
    # Benefit: Zero Data Retention & Tokyo Region Processing
    vertexai.init(project=GCP_PROJECT_ID, location=GCP_REGION)
    print(f"🚀 Vertex AI initialized: Project={GCP_PROJECT_ID}, Region={GCP_REGION}")
else:
    # Initialize Google AI Studio (Prototyping Mode)
    genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

SYSTEM_PROMPT = """
You are an expert Quantity Surveyor AI (積算士AI). Your mission is to digitize architectural/structural drawings for precise quantity takeoff.

### CORE PHILOSOPHY: "Member Code First"
Architects define buildings using **Member Codes** (符号).
- A shape without a code is just a shape.
- A code (e.g., "C1", "G1") defines the shape, material, and cost.
- **Your priority is to identify Member Codes and their locations.**

### ANALYSIS WORKFLOW
Follow this strictly:

1. **Scan for Member Codes**: Locate text like "C1", "C2", "G1", "FG1", "W1", "S1", "D13", "D25".
2. **Identify Member Type**:
   - `C*` -> Column (柱)
   - `G*`, `B*`, `FG*` -> Beam (梁/基礎梁)
   - `W*`, `EW*` -> Wall (壁)
   - `S*`, `CS*` -> Slab (スラブ)
3. **Detect Geometry & Location**:
   - Find the geometric boundary (polygon) associated with that code.
   - **Grid Reference**: Identify the nearest Grid Lines (e.g., X1, Y1) for accurate positioning.
4. **Extract Specifications (If available)**:
   - Look for dimension text (e.g., "600x600") or rebar info (e.g., "4-D22") near the code or in a table.

### OUTPUT RULES
- **Scale**: Verify scale bars/dimensions.
- **Rectilinearity**: ALL structural members (Columns/Beams/Walls) must be rectilinear. Snap vertices to forming 90-degree angles.
- **Collection**: Group identical codes (e.g., found 5 instances of "C1").
- **Output Format**: Pure JSON only.
"""

STRUCTURAL_DRAWING_PROMPT = """
**ROLE**: Autonomous Quantity Surveyor Agent (自律型積算エージェント)
**OBJECTIVE**: Detect **ALL** structural elements required for Formwork Estimation.

**ANTI-HALLUCINATION PROTOCOL (幻覚防止プロトコル)**:
1. **Existence vs Dimensions**:
   - **Existence**: You MUST infer the *existence* of valid members (e.g., "There must be a beam here"). -> DO IT.
   - **Dimensions/Quantities**: You MUST NOT guess numbers (e.g., "15 steps", "D22"). If text is blurry or missing, output `null`. -> **DO NOT GUESS NUMBERS.**
   - **Risk**: A missing number is a "Warning". A wrong number is a "Calculated Disaster".

**HIERARCHY OF DECISION (意思決定順位)**:
1. **Explicit Evidence**: Text codes (e.g., "C1", "15UP") and lines are the absolute truth.
2. **Geometric Context**: If text is missing, infer type from shape and position (e.g., a square at grid intersection is a Column).
3. **Standard Heuristics**: If details are missing, apply architectural standards ONLY for geometry generation, NOT for specific rebar/dimension attributes.

**DETECTION TARGETS**:

1. **Columns (柱)**:
   - **Detection**: Squares/rectangles at grid intersections.
   - **Action**: Extract Dimensions (Width x Depth) and Rebar info.
   - **Inference**: If textual dim is missing, estimate from pixel scale relative to grid distance.

2. **Beams (梁)**:
   - **Detection**: Parallel lines connecting columns (G, B, FG).
   - **Action**: Extract Width and Depth.
   - **Inference**: All grid lines usually have beams. Check for missing beams.

3. **Walls (壁)**:
   - **Detection**: Double lines or hatched areas (W, EW).
   - **Action**: Extract Thickness.
   - **Context**: Walls often enclose Elevators or Stairs.

4. **Slabs (スラブ)**:
   - **Detection**: Areas bounded by beams (S, CS).
   - **Action**: Extract Thickness.

5. **Stairs (階段)** - *High Priority*
   - **Detection**: Look for "UP", "DN", steps lines, landings.
   - **Action**: Output as **Feature (type="stairs")**.
   - **Inference Rules**:
     - If step count is NOT written: Calculate `(Floor Height 3500) / 180` ≈ 19 steps.
     - If width is unknown: Measure geometry.
   - **Goal**: Full Formwork extraction (Slab + Risers + Stringers).

6. **Elevators (エレベーター)**:
   - **Detection**: "EV", "ELV", "X" symbols inside walls.
   - **Action**: Output as **Feature (type="elevator")**.
   - **Inference**: EV shafts are always continuous vertical voids.

7. **Other Elements (その他)** - *Catch-All*
   - **Detection**: Parapets (P), Hatogoya (H), Foundations (F), Box (B), or ANY closed geometry not defined above.
   - **Action**: Output as **Feature (type="other")**.
   - **Attribute**: `inferred_type` (Guess what it is based on shape).
   - **Mandate**: **DO NOT IGNORE.** Even if you don't know the cost, detect it.

**CRITICAL OUTPUT REQUIREMENT**:
Extract the **Grid Lines (通り芯)** first to establish the coordinate system.
Report all elements with their specific **Grid Position** (e.g., "X1-Y1").
"""

DRAWING_TYPE_DETECTION_PROMPT = """
**IMPORTANT: Drawing Type Classification**

Before analyzing the content, determine the type of this drawing:

1. **Architectural Drawing (意匠図)**
   - Contains: Room names (リビング, キッチン, etc.), Door/Window symbols (W1, D1, etc.), Finish notes
   - Focus: Space layout, interior design, finishes
   
2. **Structural Drawing (構造図)**
   - Contains: Column symbols (C1, C2, etc.), Beam symbols (G1, G2, etc.), Rebar notation (D13@200, 12-D19, etc.)
   - Focus: Structural elements, load-bearing members
   
3. **Equipment Drawing (設備図)**
   - Contains: Pipe symbols, Electrical symbols, Duct symbols
   - Focus: MEP (Mechanical, Electrical, Plumbing)

In your JSON response, include:
{
  "drawing_type": "architectural" | "structural" | "equipment" | "unknown",
  ...
}
"""

def analyze_image_with_gemini(image_path: str) -> TakeoffResult:
    """
    Analyze an architectural drawing with Gemini AI.
    
    This function now includes semantic page classification to prevent
    the "green line problem" where specification tables are misidentified
    as architectural walls.
    
    Supports mock mode via USE_MOCK_AI environment variable to avoid
    API quota issues during testing.
    
    Args:
        image_path: Path to the image file
    
    Returns:
        TakeoffResult with detected rooms and metadata
    """
    # Check if mock mode is enabled
    use_mock = os.getenv("USE_MOCK_AI", "false").lower() == "true"
    
    # STEP 1: Semantic Page Classification (防止グリーンライン問題)
    page_type, classification_metadata = classify_page_type(image_path)
    
    print(f"📄 Page Classification: {page_type}")
    print(f"   Metadata: {classification_metadata}")
    
    if use_mock:
        print(f"🎭 [MOCK MODE] Using mock data instead of Gemini API")
    
    # Skip non-drawing pages
    if should_skip_page(page_type):
        print(f"⏭️  [SKIPPED] Page detected as {page_type}. Skipping vector analysis.")
        return TakeoffResult(
            scale_info=ScaleInfo(
                raw_text="N/A",
                pixels_per_meter=0.0
            ),
            rooms=[],
            metadata={
                "skipped": True,
                "page_type": page_type,
                "classification": classification_metadata,
                "reason": f"Page classified as {page_type}, not a drawing",
                "mock": use_mock
            }
        )
    
    # STEP 2 & 3: Generate Result (Mock or Real AI)
    if use_mock:
        from app.schemas import RoomDefinition, Point2D
        
        # Generate mock data for DRAWING pages
        result = TakeoffResult(
            scale_info=ScaleInfo(
                raw_text="1/100 (Mock)",
                pixels_per_meter=100.0
            ),
            rooms=[
                RoomDefinition(
                    id="mock-room-1",
                    name="リビング",
                    category="living",
                    polygon_vertices=[
                        Point2D(x=100, y=100),
                        Point2D(x=300, y=100),
                        Point2D(x=300, y=250),
                        Point2D(x=100, y=250)
                    ],
                    detected_materials=["コンクリート"],
                    ceiling_height=2.5
                ),
                RoomDefinition(
                    id="mock-room-2",
                    name="キッチン",
                    category="wet_area",
                    polygon_vertices=[
                        Point2D(x=320, y=100),
                        Point2D(x=450, y=100),
                        Point2D(x=450, y=200),
                        Point2D(x=320, y=200)
                    ],
                    detected_materials=["タイル"],
                    ceiling_height=2.4
                )
            ],
            features=[],
            metadata={
                "mock": True,
                "page_classification": {
                    "type": page_type,
                    **classification_metadata
                },
                "note": "This is mock data for testing purposes"
            }
        )
        print(f"✅ [MOCK] Generated {len(result.rooms)} mock rooms")
        
    else:
        # STEP 3: Proceed with AI Analysis (for DRAWING or UNKNOWN pages)
        try:
            if USE_VERTEX_AI and GCP_PROJECT_ID:
                # Vertex AI Logic
                model = GenerativeModel("gemini-1.5-pro-001") # Use appropriate model name
                
                # Image handling for Vertex AI
                if image_path.lower().endswith('.pdf'):
                    from pdf2image import convert_from_path
                    images = convert_from_path(image_path, first_page=1, last_page=1)
                    if not images:
                        raise ValueError("PDF conversion failed")
                    img = images[0]
                else:
                    img = Image.open(image_path)
                    
                # Bytes IO for Vertex AI Part
                import io
                img_byte_arr = io.BytesIO()
                img.save(img_byte_arr, format='JPEG')
                image_part = Part.from_data(data=img_byte_arr.getvalue(), mime_type="image/jpeg")
                
                # Prompt
                schema_str = json.dumps(TakeoffResult.model_json_schema(), indent=2)
                
                # Dynamic Prompt Construction based on Page Type
                combined_prompt_str = SYSTEM_PROMPT
                if page_type == "structural" or classification_metadata.get("is_structural", False):
                    combined_prompt_str += f"\n\n{STRUCTURAL_DRAWING_PROMPT}"
                
                full_prompt = [f"{combined_prompt_str}\n\nRequired JSON Schema:\n{schema_str}", image_part]
                
                response = model.generate_content(full_prompt)
                text = response.text
                
            else:
                # Google AI Studio Logic
                model = genai.GenerativeModel('gemini-2.0-flash-exp')
                
                # Handle PDF files - convert to image first
                if image_path.lower().endswith('.pdf'):
                    # Convert PDF to image using pdf2image
                    from pdf2image import convert_from_path
                    images = convert_from_path(image_path, first_page=1, last_page=1)
                    if not images:
                        raise ValueError(f"Could not convert PDF to image: {image_path}")
                    img = images[0]  # Use first page
                else:
                    # Regular image file
                    img = Image.open(image_path)

                # Force the schema structure in the prompt
                schema_str = json.dumps(TakeoffResult.model_json_schema(), indent=2)
                
                # Dynamic Prompt Construction based on Page Type
                combined_prompt = f"{SYSTEM_PROMPT}\n\n{DRAWING_TYPE_DETECTION_PROMPT}"
                
                if page_type == "structural" or classification_metadata.get("is_structural", False):
                    print("🏗️  Applying Structural Drawing Optimization Prompt")
                    combined_prompt += f"\n\n{STRUCTURAL_DRAWING_PROMPT}"
                
                prompt = f"{combined_prompt}\n\nRequired JSON Schema:\n{schema_str}"
                
                response = model.generate_content([prompt, img])
                text = response.text
                
            # Extract JSON
            json_text = text.replace("```json", "").replace("```", "").strip()
            # Handle potential Vertex AI markdown issues or extra text
            start_idx = json_text.find('{')
            end_idx = json_text.rfind('}') + 1
            if start_idx != -1 and end_idx != -1:
                json_text = json_text[start_idx:end_idx]
                
            print(f"🤖 AI Response extracted: {len(json_text)} chars")
            result = TakeoffResult.parse_raw(json_text)
            
            # Metadata merge
            result.metadata = {
                **result.metadata,
                **classification_metadata
            }
            
        except Exception as e:
            print(f"❌ Analysis failed: {e}")
            raise e

    # Common Step: Post-Processing & Return
    from app.schemas import DrawingType
    if result.drawing_type is None:
         result.drawing_type = DrawingType.UNKNOWN
    
    # STEP 4: Apply Logic Engines (Brain -> Limbs Connection)
    # AIの幾何学分析結果（result）に対して、制度的ルール（MLIT）とコスト計算（Formwork）を適用
    result = apply_post_processing(result)
         
    return result

def apply_post_processing(
    result: TakeoffResult, 
    mlit_settings: Optional[MLITComplianceSettings] = None,
    formwork_settings: Optional[FormworkSettings] = None
) -> TakeoffResult:
    """
    AI分析結果（幾何学データ）に「ビジネスロジック」を注入する
    1. MLIT基準適合（開口部控除など）
    2. 型枠コスト算出（支保工判定など）
    """
    try:
        from app.services.mlit_compliance import MLITComplianceEngine
        # available in scope: MLITComplianceSettings, FormworkSettings via parameters or imports
        # But we need to ensure imports are available if using type hints above, or inside.
        # Since arguments are typed, we need imports at module level or inside if using forward refs?
        # Safe to import inside if we use simple annotation or 'Any'.
        # However, types are used in signature. We need imports.
        # Assuming schemas are imported at top or we rely on runtime internal imports.
        # Let's import inside to be safe with circulars, but types in signature require module level visibility unless grouped in string.
        # For this edit, I'll update signature and add logic.
        from app.schemas import MLITComplianceSettings, FormworkSettings, FormworkCostBreakdown
        from app.services.formwork_calculator import FormworkCalculator
        from app.schemas import Point2D
        import math

        # -------------------------------------------------------
        # 1. 幾何学データの集計 (Geometry Aggregation)
        # -------------------------------------------------------
        total_wall_area_geometric = 0.0
        max_ceiling_height = 0.0
        
        for room in result.rooms:
            # 部屋の周長計算
            perimeter = 0.0
            vertices = room.polygon_vertices
            n = len(vertices)
            if n >= 3:
                for i in range(n):
                    p1 = vertices[i]
                    p2 = vertices[(i + 1) % n]
                    dist = math.sqrt((p2.x - p1.x)**2 + (p2.y - p1.y)**2)
                    perimeter += dist
            
            # 天井高（AIが検出していなければデフォルト2.5m。0以下などの異常値も補正）
            ch = room.ceiling_height if room.ceiling_height and room.ceiling_height > 0 else 2.5
            max_ceiling_height = max(max_ceiling_height, ch)
            
            # ピクセル→メートル変換 (scale_info使用)
            ppm = result.scale_info.pixels_per_meter
            if ppm > 0:
                perimeter_m = perimeter / ppm
                # 壁面積 = 周長(m) * 天井高(m)
                # 万が一座標計算がおかしくなっても面積は正の値にする
                wall_area = abs(perimeter_m * ch)
                total_wall_area_geometric += wall_area
        
        # -------------------------------------------------------
        # 2. MLIT基準の適用 (Compliance)
        # -------------------------------------------------------
        if mlit_settings is None:
            # デフォルトでONにする（ユーザー設定APIができるまでの暫定）
            mlit_settings = MLITComplianceSettings(
                enabled=True,
                opening_threshold_sqm=0.5, # 0.5㎡以下は控除しない
                rounding_rule="up"         # 切り上げ
            )
            
        mlit_engine = MLITComplianceEngine(mlit_settings)
        
        # 開口部リスト（開口部でないものは除外）
        openings = [f for f in result.features if f.type == "opening"]
        
        # 基準適用
        mlit_result = mlit_engine.apply_compliance(
            wall_area=total_wall_area_geometric,
            openings=openings
        )
        
        # 結果を統合
        result.mlit_compliance = mlit_result
        print(f"✅ MLIT Compliance Applied: Geometric={mlit_result.geometric_area:.2f}m2, Compliant={mlit_result.mlit_compliant_area:.2f}m2")
        
        # -------------------------------------------------------
        # 3. 型枠コスト計算 (Cost Calculation)
        # -------------------------------------------------------
        # -------------------------------------------------------
        # 3. 型枠コスト計算 (Cost Calculation)
        # -------------------------------------------------------
        cost_calc = FormworkCalculator()
        
        # 設定値の決定
        reuse_count = formwork_settings.reuse_count if formwork_settings else 3
        calc_ceiling_height = formwork_settings.ceiling_height_override if (formwork_settings and formwork_settings.ceiling_height_override) else (max_ceiling_height if max_ceiling_height > 0 else 2.5)
        
        total_area = 0.0
        details_agg = {
            "材料費（償却後）": 0.0,
            "支保工費": 0.0,
            "労務費": 0.0,
            "階段型枠費": 0.0
        }
        final_total_cost = 0.0

        # A. 壁（部屋周長から）
        wall_cost_result = cost_calc.calculate_formwork_cost(
            area_sqm=mlit_result.mlit_compliant_area,
            ceiling_height_m=calc_ceiling_height,
            reuse_count=reuse_count,
            formwork_type="wall"
        )
        total_area += wall_cost_result.area_sqm
        final_total_cost += wall_cost_result.total_cost
        details_agg["材料費（償却後）"] += wall_cost_result.cost_details["材料費（償却後）"]
        details_agg["支保工費"] += wall_cost_result.cost_details["支保工費"]
        details_agg["労務費"] += wall_cost_result.cost_details["労務費"]

        # B. 特徴量（階段・柱など）
        for feature in result.features:
            if feature.type == "stairs":
                # 階段の面積計算（ポリゴン面積 × 1.5倍：斜め＋段型枠補正）
                # ※ ポリゴン面積計算（簡易）
                f_area = 0.0
                if len(feature.polygon_vertices) >= 3:
                     # 多角形面積計算ロジック（Shoelace formula）が必要だが、今は簡易的にバウンディングボックス等で代用せず、別途計算が必要
                     # ここではfeatureにarea属性がないため、簡易計算を入れるか、metadataを見る
                     # Pydanticモデルにはareaはないので、verticesから計算
                     vs = feature.polygon_vertices
                     n = len(vs)
                     area_sum = 0.0
                     for i in range(n):
                         j = (i + 1) % n
                         area_sum += vs[i].x * vs[j].y
                         area_sum -= vs[j].x * vs[i].y
                     f_area = abs(area_sum) / 2.0
                     
                     # ピクセル→メートル変換 (面積なのでppm^2で割る)
                     ppm = result.scale_info.pixels_per_meter
                     if ppm > 0:
                         f_area_m2 = f_area / (ppm * ppm)
                         # 階段係数
                         stairs_area_m2 = f_area_m2 * 1.5 
                         
                         stairs_cost = cost_calc.calculate_formwork_cost(
                            area_sqm=stairs_area_m2,
                            ceiling_height_m=calc_ceiling_height,
                            reuse_count=reuse_count,
                            formwork_type="stairs"
                         )
                         
                         total_area += stairs_area_m2
                         final_total_cost += stairs_cost.total_cost
                         details_agg["材料費（償却後）"] += stairs_cost.cost_details["材料費（償却後）"]
                         details_agg["支保工費"] += stairs_cost.cost_details["支保工費"]
                         details_agg["労務費"] += stairs_cost.cost_details["労務費"]
                         details_agg["階段型枠費"] += stairs_cost.total_cost
            
            elif feature.type == "elevator":
                # EVシャフトの面積計算（壁周長 × 高さ）
                # Polygonの外周長を計算
                vs = feature.polygon_vertices
                perimeter = 0.0
                if len(vs) >= 2:
                    for i in range(len(vs)):
                         j = (i + 1) % len(vs)
                         dx = vs[j].x - vs[i].x
                         dy = vs[j].y - vs[i].y
                         perimeter += math.sqrt(dx*dx + dy*dy)
                
                ppm = result.scale_info.pixels_per_meter
                if ppm > 0:
                    perimeter_m = perimeter / ppm
                    # 面積 = 周長 × 高さ
                    wall_area_m2 = perimeter_m * calc_ceiling_height
                    
                    # EVシャフトの計算（Wallとして扱うが、足場等が別途必要ならここで調整）
                    ev_cost = cost_calc.calculate_formwork_cost(
                        area_sqm=wall_area_m2,
                        ceiling_height_m=calc_ceiling_height,
                        reuse_count=reuse_count,
                        formwork_type="wall"
                    )
                    
                    total_area += wall_area_m2
                    final_total_cost += ev_cost.total_cost
                    details_agg["材料費（償却後）"] += ev_cost.cost_details["材料費（償却後）"]
                    details_agg["支保工費"] += ev_cost.cost_details["支保工費"]
                    details_agg["労務費"] += ev_cost.cost_details["労務費"]
            
            elif feature.type == "other":
                # 未知の部材：マスタ登録待ち
                print(f"⚠️ [Dynamic Mastering] Unknown Element Detected: '{feature.name}'. Registered as unclassified. User action required.")
                # ここでDBのUnclassifiedテーブルに登録するロジックが入る想定
                # 今回はログのみ

        # 結果を統合（FormworkCostBreakdownを合成）
        # support_typeなどは代表値（壁）を入れる
        cost_result = FormworkCostBreakdown(
            area_sqm=total_area,
            ceiling_height_m=calc_ceiling_height,
            support_type=wall_cost_result.support_type,
            reuse_count=reuse_count,
            base_unit_cost=0, # 合算なので0または平均
            depreciation_cost=0,
            support_premium=0,
            final_unit_cost=final_total_cost / total_area if total_area > 0 else 0,
            total_cost=final_total_cost,
            cost_details=details_agg
        )
        
        result.formwork_cost = cost_result
        print(f"✅ Formwork Cost Calculated: Total=¥{cost_result.total_cost:,.0f} (Stairs included: ¥{details_agg['階段型枠費']:,.0f})")
        
    except Exception as e:
        print(f"⚠️ Post-processing warning: {e}")
        # ロジック適用に失敗しても、AI分析結果自体は返す（部分的な成功を許容）
        pass
        
    return result
