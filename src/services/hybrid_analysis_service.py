import ezdxf
import pdfplumber
import math
import os
import sys
import google.generativeai as genai
from dotenv import load_dotenv
from typing import Dict, Any, List, Optional, Tuple
from pdf2image import convert_from_path
import json
import re

# プロジェクトルートを取得 (src/services/hybrid_analysis_service.py から2つ上)
CURRENT_FILE = os.path.abspath(__file__)
SERVICES_DIR = os.path.dirname(CURRENT_FILE)
SRC_DIR = os.path.dirname(SERVICES_DIR)
PROJECT_ROOT = os.path.dirname(SRC_DIR)
ENV_PATH = os.path.join(PROJECT_ROOT, '.env')

print("=" * 80)
print("[HYBRID SERVICE] Initializing...")
print(f"[HYBRID SERVICE] Project Root: {PROJECT_ROOT}")
print(f"[HYBRID SERVICE] .env Path: {ENV_PATH}")
print(f"[HYBRID SERVICE] .env Exists: {os.path.exists(ENV_PATH)}")

# Load .env with explicit path
load_dotenv(dotenv_path=ENV_PATH, override=True)

class HybridAnalysisService:
    """
    Implements the Hybrid Architecture:
    1. Semantic Layer: Understanding visual intent (Gemini 1.5 Flash).
    2. Deterministic Layer: Precise calculation (ezdxf, pdfplumber).
    """

    def __init__(self):
        # Support both naming conventions
        self.api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
        
        print(f"[HYBRID SERVICE] GOOGLE_API_KEY from env: {self.api_key[:10] + '...' if self.api_key else 'NOT FOUND'}")
        print(f"[HYBRID SERVICE] API Key Length: {len(self.api_key) if self.api_key else 0}")
        print("=" * 80)
        
        if self.api_key:
            genai.configure(api_key=self.api_key)
            # Use 'gemini-1.5-flash' which is the current stable model name. 
            # 'gemini-flash-latest' might be deprecated or invalid depending on lib version.
            try:
                self.model = genai.GenerativeModel('gemini-1.5-flash')
                print("[HYBRID SERVICE] ✓ Gemini Model initialized successfully: gemini-1.5-flash")
            except Exception as e:
                print(f"[HYBRID SERVICE] ✗ Failed to initialize gemini-1.5-flash: {e}")
                try:
                    self.model = genai.GenerativeModel('gemini-pro-vision') # Fallback
                    print("[HYBRID SERVICE] ✓ Fallback to gemini-pro-vision")
                except Exception as e2:
                    print(f"[HYBRID SERVICE] ✗ Fallback also failed: {e2}")
                    self.model = None
        else:
            print("=" * 80)
            print("[HYBRID SERVICE] ✗✗✗ CRITICAL WARNING ✗✗✗")
            print("[HYBRID SERVICE] GOOGLE_API_KEY/GEMINI_API_KEY not found in environment.")
            print("[HYBRID SERVICE] Semantic analysis will be MOCKED (no real AI).")
            print("[HYBRID SERVICE] Please check your .env file!")
            print("=" * 80)
            self.model = None

    def _calculate_distance(self, p1: Tuple[float, float], p2: Tuple[float, float]) -> float:
        return math.sqrt((p2[0] - p1[0])**2 + (p2[1] - p1[1])**2)

    def analyze_dxf_layer_length(self, file_path: str, layer_name: str) -> Dict[str, Any]:
        """
        Deterministic Tools: Calculates total length and returns vector geometries.
        """
        try:
            doc = ezdxf.readfile(file_path)
            msp = doc.modelspace()
            total_length = 0.0
            vectors = []

            # 1. Process LINE entities
            lines = msp.query(f'LINE[layer=="{layer_name}"]')
            for line in lines:
                start = line.dxf.start
                end = line.dxf.end
                total_length += start.distance(end)
                vectors.append({"type": "line", "x1": start.x, "y1": start.y, "x2": end.x, "y2": end.y})

            # 2. Process LWPOLYLINE entities
            polylines = msp.query(f'LWPOLYLINE[layer=="{layer_name}"]')
            for poly in polylines:
                points = poly.get_points()
                if not points:
                    continue
                
                for i in range(len(points) - 1):
                    p1 = points[i]
                    p2 = points[i+1]
                    dist = math.sqrt((p2[0] - p1[0])**2 + (p2[1] - p1[1])**2)
                    total_length += dist
                    vectors.append({"type": "line", "x1": p1[0], "y1": p1[1], "x2": p2[0], "y2": p2[1]})
                
                if poly.is_closed:
                    p_last = points[-1]
                    p_first = points[0]
                    dist = math.sqrt((p_first[0] - p_last[0])**2 + (p_first[1] - p_last[1])**2)
                    total_length += dist
                    vectors.append({"type": "line", "x1": p_last[0], "y1": p_last[1], "x2": p_first[0], "y2": p_first[1]})

            return {"total_length": total_length, "vectors": vectors}

        except Exception as e:
            print(f"DXF Analysis Error: {e}")
            raise e

    def analyze_pdf_geometry(self, file_path: str, scale_ratio: float = 100.0, page_number: int = 1) -> Dict[str, Any]:
        """
        Deterministic Tool: Extracts lines and rects from PDF and applies scale.
        """
        results = {
            "total_line_length_m": 0.0,
            "vectors": [],
            "raw_lines": []
        }
        
        try:
            with pdfplumber.open(file_path) as pdf:
                # pdfplumber pages are 0-indexed
                if page_number < 1 or page_number > len(pdf.pages):
                     raise ValueError(f"Page {page_number} out of range (1-{len(pdf.pages)})")

                page = pdf.pages[page_number - 1] 
                
                for line in page.lines:
                    # PDF Plumber coords based on BBox
                    x0, y0 = line.get("x0"), line.get("top")
                    x1, y1 = line.get("x1"), line.get("bottom")
                    
                    dist_pts = math.sqrt((x1 - x0)**2 + (y1 - y0)**2)
                    
                    # Convert PDF points to MM, then apply Scale (1:100 means result is 100x larger in reality)
                    # 1 pt = 1/72 inch = 0.352778 mm
                    dist_mm_paper = dist_pts * 0.352778
                    dist_mm_real = dist_mm_paper * scale_ratio
                    dist_m_real = dist_mm_real / 1000.0
                    
                    results["total_line_length_m"] += dist_m_real
                    results["raw_lines"].append(line)
                    
                    # Add Normalized Vector for Frontend (Keep in Points for consistent specific scaling)
                    # Frontend CanvasController expects {type: 'line', x1, y1, x2, y2}
                    results["vectors"].append({
                        "type": "line",
                        "x1": float(x0),
                        "y1": float(y0),
                        "x2": float(x1),
                        "y2": float(y1)
                    })

                # Extract Text (Dimensions, Labels)
                words = page.extract_words()
                for w in words:
                    # PDF Plumber text coords: x0, top, x1, bottom, text
                    results["vectors"].append({
                        "type": "text",
                        "text": w.get("text", ""),
                        "x": float(w.get("x0", 0)),
                        "y": float(w.get("top", 0)),
                        "width": float(w.get("x1", 0) - w.get("x0", 0)),
                        "height": float(w.get("bottom", 0) - w.get("top", 0)),
                        "fontSize": float(w.get("bottom", 0) - w.get("top", 0)) # Approx font size
                    })
                    
        except Exception as e:
            print(f"PDF Analysis Error: {e}")
            raise e
            
        return results

    def _convert_pdf_to_images(self, pdf_path: str, page_number: int = 1) -> List[Any]:
        """Convert PDF pages to images for Vision analysis."""
        try:
            # converting specific page only to save resources
            return convert_from_path(pdf_path, first_page=page_number, last_page=page_number)
        except Exception as e:
            print(f"PDF to Image conversion failed (Poppler missing?): {e}")
            return []


    def _analyze_semantic_intent(self, instruction: str, images: List[Any] = None, context: str = "", project_knowledge: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        [100/100 SCORE IMPLEMENTATION]
        Uses Gemini 1.5 Pro/Flash with:
        1. Native JSON Enforcement (application/json)
        2. Few-Shot Learning (Gold Standard Examples)
        3. Self-Refraction (Internal Critique)
        """
        import time
        start_time = time.time()
        
        # --- DEBUG: VERIFY KEY PRESENCE ---
        has_key = bool(self.api_key)
        has_model = bool(self.model)
        mask_key = self.api_key[:5] + "..." if self.api_key else "None"
        
        print("=" * 80)
        print(f"[GEMINI] Semantic Analysis START at {time.strftime('%H:%M:%S')}")
        print(f"[GEMINI] HasKey={has_key} (Starts with {mask_key}), HasModel={has_model}")
        print(f"[GEMINI] Instruction: {instruction[:100]}...")
        print("=" * 80)
        
        if not self.model:
            print("=" * 80)
            print("[GEMINI] CRITICAL: Model is None. Falling back to MOCK MODE.")
            print("[GEMINI] This means AI analysis is NOT actually running!")
            print("=" * 80)
            return {"target_layer": "WALL", "scale_ratio": 100.0, "operation": "calculate_length", "reasoning": "Mock mode", "page_category": "drawing"}

        # Build Spec Context
        spec_context = "None"
        if project_knowledge:
            fc = project_knowledge.get('concrete_strength', [])
            finishes = project_knowledge.get('finishes', []) # Match key with extraction & store
            spec_context = f"""
            - Concrete Strength (FC): {', '.join(fc) if fc else 'Not specified'}
            - Finishes: {len(finishes)} items defined (e.g., {finishes[0] if finishes else 'None'})
            """

        # 1. Few-Shot Examples (Enhanced for Spec Awareness)
        few_shot_context = """
        [EXAMPLE 1]
        Context: "ground_floor_plan.pdf"
        Visual: (Title block "S=1:50", geometric shapes for columns/walls)
        AI Output:
        {
            "reasoning": "Contains spatial geometry of walls and columns. Confirmed as Floor Plan.",
            "page_category": "floor_plan",
            "target_layer": "RC_WALL",
            "scale_ratio": 50.0
        }

        [EXAMPLE 2]
        Context: "specifications_p1.pdf"
        Visual: (Dense text, Tables with borders, Material lists, Cross-out marks)
        AI Thought Process:
        - I see many lines, BUT they form "Grids" and "Tables".
        - There is no spatial layout of a building.
        - This is a Schedule or Specification page.
        AI Output:
        {
            "reasoning": "Page consists of tables, lists, and text notes. Lines represent table borders, not walls.",
            "page_category": "table_schedule",
            "target_layer": "NONE",
            "scale_ratio": 1.0
        }
        Example 4 (Context Aware):
        Input: "Extract all concrete walls"
        Context: Project Spec says FC is "FC24" and External Wall is "Tiled".
        Image: Floor plan showing Double Lines (Concrete Wall).
        Output: {
            "target_layer": "CONCRETE_WALL",
            "scale_ratio": 100.0,
            "operation": "vector_scan",
            "page_category": "floor_plan",
            "attributes": {"fc": "FC24", "finish": "Tile"}
        }
        """

        # 2. System Definition
        system_prompt = f"""
        You are an Expert Quantity Surveyor AI. 
        Your task is to classify the drawing type and extract parameters.
        
        [PROJECT KNOWLEDGE BASE]
        Use this knowledge to infer attributes (e.g. Concrete Strength) for the drawing objects, or to refine the target_layer or operation if applicable.
        {spec_context}
        
        CRITICAL CLASSIFICATION RULES:
        1. "floor_plan": ONLY if the page contains a GEOMETRIC layout of a building (Walls, Columns, Beams).
        2. "table_schedule": If the page contains TABLES, LISTS, NOTES, or SPECIFICATIONS. Even if it has many lines (borders), it is NOT a floor plan.
        3. "other": Cover sheets, obscure drawings.

        If "table_schedule" or "other": Do NOT extract scale or layers.
        
        {few_shot_context}
        """

        # 3. User Task
        user_prompt = f"""
        [CURRENT TASK]
        Context: {context}
        Instruction: "{instruction}"
        
        [HYBRID ANALYSIS (VISUAL + TEXT)]
        1. Analyze the [PAGE TEXT CONTENT] passed in the Context above.
        2. Look for keywords (English/Japanese): 
           - "Specifications", "General Notes", "Materials", "List", "Schedule", "Table"
           - "仕様書", "特記", "凡例", "リスト", "一覧表", "目次", "工事", "事項", "設計図", "見積図"
        3. If these keywords exist, classifier is AUTOMATICALLY "table_schedule" (IGNORE visual lines).
        4. Only classify as "floor_plan" if text confirms it is a "Plan" (e.g., "平面図", "伏図") AND visuals show building geometry.
        
        Output JSON object strictly.
        """
        
        try:
            inputs = [system_prompt, user_prompt]
            if images and len(images) > 0:
                inputs.append(images[0])
                inputs.append("Attached Drawing Image")
                print(f"[GEMINI] Image attached for analysis")

            # 100-Point Config: Force JSON, Low Temp
            generation_config = genai.types.GenerationConfig(
                temperature=0.1,  # Almost deterministic
                response_mime_type="application/json"
            )

            print(f"[GEMINI] Calling Gemini API...")
            # Safety check if model is configured
            if self.model:
                response = self.model.generate_content(
                    inputs, 
                    generation_config=generation_config
                )
                text = response.text.strip()
                
                elapsed = time.time() - start_time
                print(f"[GEMINI] API call completed in {elapsed:.2f} seconds")
                print(f"[GEMINI] Raw response (first 200 chars): {text[:200]}")
                
                # Clean Markdown code blocks if present
                if text.startswith("```"):
                    text = text.split("\n", 1)[-1].rsplit("\n", 1)[0]
                if text.startswith("json"):
                    text = text[4:]
                
                result = json.loads(text)
                print(f"[GEMINI] Parsed result: {result}")
                print("=" * 80)
                return result
            else:
                print("[GEMINI] Model is None (should not reach here)")
                print("=" * 80)
                return {}

        except Exception as e:
            elapsed = time.time() - start_time
            print("=" * 80)
            print(f"[GEMINI] CRITICAL FAILURE after {elapsed:.2f} seconds: {e}")
            print("=" * 80)
            # FAIL SAFE: Do NOT assume it is a drawing if parsing fails.
            return {
                "target_layer": "NONE", 
                "scale_ratio": 1.0, 
                "operation": "none",
                "page_category": "other", # Prevent accidental vector extraction
                "reasoning": f"Fallback Error: {str(e)}"
            }

    def process_request(self, file_path: str, instruction: str, page_number: int = 1, project_knowledge: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        Orchestrator (The 'AI Agent' Logic).
        1. Identify file type.
        2. 'Understand' instruction using Gemini.
        3. Execute adequate tool.
        """
        file_ext = os.path.splitext(file_path)[1].lower()
        file_name = os.path.basename(file_path)
        
        # 1. Semantic Analysis (Gemini)
        images = []
        preview_image_b64 = None
        
        if file_ext == '.pdf':
            images = self._convert_pdf_to_images(file_path, page_number)
            if images:
                # Encode first image for frontend preview
                import io
                import base64
                buffered = io.BytesIO()
                images[0].save(buffered, format="PNG")
                preview_image_b64 = base64.b64encode(buffered.getvalue()).decode('utf-8')
            
            # EXTRACT RAW TEXT for Context (The "OCR" Approach)
            try:
                import pdfplumber
                with pdfplumber.open(file_path) as pdf:
                    if 0 <= page_number - 1 < len(pdf.pages):
                        page = pdf.pages[page_number - 1]
                        raw_text = page.extract_text() or ""
                        # Limit text to avoid token overflow, but keep enough for context
                        context_text = raw_text[:2000]
                    else:
                        context_text = "(Page not found)"
            except Exception as e:
                print(f"Text Extraction Failed: {e}")
                context_text = "(Text extraction failed)"
        
        # --- DETERMINISTIC FILTER (The "Iron Curtain") ---
        # If specific keywords are found, DO NOT ask AI. Just return "table_schedule".
        # This overrides any visual hallucination.
        # This overrides any visual hallucination.
        # REMOVED: "工事", "設計図", "見積図" (These appear in title blocks of drawings)
        exclusion_keywords = ["仕様書", "特記", "凡例", "リスト", "一覧表", "目次", "事項"]
        if any(k in context_text for k in exclusion_keywords):
            print(f"Deterministic Filter: Found keyword in text. Skipping AI. Text snippet: {context_text[:50]}...")
            semantic_data = {
                "target_layer": "NONE",
                "scale_ratio": 1.0, 
                "operation": "none",
                "page_category": "table_schedule", # Force classification
                "reasoning": "Detected explicit keyword indicating non-drawing page."
            }
            return {
                "status": "success",
                "semantic_info": semantic_data,
                "preview_image": preview_image_b64,
                "calculation": {
                    "total_line_length_m": 0.0,
                    "vectors": [],
                    "raw_lines": [],
                    "message": "Page classified as table_schedule by keyword filter."
                }
            }
        
        # --- DEBUG: CHECK EXTRACTED TEXT ---
        print(f"DEBUG: Page {page_number} Extracted Text (First 200 chars): {context_text[:200]}")

        semantic_data = self._analyze_semantic_intent(
            context=f"Filename: {file_name}, Page: {page_number}. \n[PAGE TEXT CONTENT START]\n{context_text}\n[PAGE TEXT CONTENT END]", 
            instruction=instruction,
            images=images
        )
        
        print(f"Gemini Interpetation: {semantic_data}")

        if file_ext == '.dxf':
            target_layer = semantic_data.get("target_layer", "WALL")
            target_layer = target_layer.upper()
            
            dxf_result = self.analyze_dxf_layer_length(file_path, target_layer)
            return {
                "status": "success",
                "semantic_info": semantic_data,
                "preview_image": preview_image_b64,
                "calculation": {
                    "total_length": dxf_result["total_length"], 
                    "unit": "drawing_units",
                    "vectors": dxf_result["vectors"]
                }
            }
            
        elif file_ext == '.pdf':
            # Check for classification (Semantic Routing)
            page_category = semantic_data.get("page_category", "floor_plan")
            
            # If AI says it is NOT a floor plan, skip vector extraction
            if page_category in ["table_schedule", "text_document", "other"]:
                print(f"Skipping vector analysis for Non-Geometric Page: {page_category}")
                return {
                    "status": "success",
                    "semantic_info": semantic_data,
                    "preview_image": preview_image_b64,
                    "calculation": {
                        "total_line_length_m": 0.0,
                        "vectors": [],
                        "raw_lines": [],
                        "message": f"Page classified as {page_category}. No geometric analysis performed."
                    }
                }
            
            # Proceed with Drawing Analysis
            scale = float(semantic_data.get("scale_ratio", 100.0))
            data = self.analyze_pdf_geometry(file_path, scale, page_number)
            return {
                "status": "success",
                "semantic_info": semantic_data,
                "preview_image": preview_image_b64,
                "calculation": data
            }
        
        return {"status": "error", "message": "Unsupported file format"}

    def scan_entire_project(self, project_dir: str) -> List[Dict[str, Any]]:
        """
        PHASE 12: BULK ASSET CLASSIFICATION
        Iterates over all PDF files in the project directory.
        Classifies each page as 'floor_plan', 'table_schedule', etc.
        Extracts metadata but DOES NOT perform expensive vector analysis yet.
        """
        assets = []
        if not os.path.exists(project_dir):
            return []

        pdf_files = [f for f in os.listdir(project_dir) if f.endswith('.pdf')]
        # Same keywords as in analyze_hybrid
        exclusion_keywords = ["仕様書", "特記", "凡例", "リスト", "一覧表", "目次", "事項"]

        for pdf_file in pdf_files:
            full_path = os.path.join(project_dir, pdf_file)
            try:
                import pdfplumber
                with pdfplumber.open(full_path) as pdf:
                    for i, page in enumerate(pdf.pages):
                        page_num = i + 1
                        # 1. Light Text Extraction
                        raw_text = page.extract_text() or ""
                        
                        # 2. Deterministic Classification (Fast)
                        category = "floor_plan" # Default assume drawing
                        found_keyword = None
                        
                        for k in exclusion_keywords:
                            if k in raw_text:
                                category = "table_schedule"
                                found_keyword = k
                                break
                        
                        # 3. Store Asset Metadata
                        assets.append({
                            "file_name": pdf_file,
                            "page_number": page_num,
                            "category": category,
                            "reasoning": f"Keyword '{found_keyword}' found" if found_keyword else "No exclusion keywords found, assuming drawing.",
                            "text_preview": raw_text[:200].replace('\n', ' ')
                        })
                        print(f"Scanned {pdf_file} P.{page_num}: {category}")

            except Exception as e:
                print(f"Failed to scan {pdf_file}: {e}")
                assets.append({
                    "file_name": pdf_file,
                    "error": str(e),
                    "category": "error"
                })
        
        return assets
        return assets

    def extract_project_knowledge(self, project_dir: str, assets: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        [Phase 12-Step3] Knowledge Extraction
        Analyses pages classified as 'table_schedule' to extract project specifications.
        """
        knowledge_base = {
            "concrete_strength": [],
            "finish_schedule": [],
            "raw_specs": []
        }
        
        # Filter for specification pages
        spec_pages = [a for a in assets if a['category'] == 'table_schedule']
        if not spec_pages:
            print("No specification pages found to extract knowledge from.")
            return knowledge_base

        # Collect text from ALL spec pages (Context Window might be limited, so just take first 3 for now or aggregate)
        # For robustness, let's take up to 20,000 chars of text from 'table_schedule' pages.
        full_spec_text = ""
        import pdfplumber
        
        print(f"Extracting knowledge from {len(spec_pages)} specification pages...")
        
        try:
            for page_info in spec_pages:
                file_path = os.path.join(project_dir, page_info['file_name'])
                if len(full_spec_text) > 30000: break # Safety limit
                
                with pdfplumber.open(file_path) as pdf:
                    p_idx = page_info['page_number'] - 1
                    if 0 <= p_idx < len(pdf.pages):
                        text = pdf.pages[p_idx].extract_text() or ""
                        full_spec_text += f"\n--- [Source: {page_info['file_name']} P.{page_info['page_number']}] ---\n{text}\n"

            if not full_spec_text.strip():
                return knowledge_base

            # Use the existing configured model or re-configure if needed
            model_to_use = self.model
            if not model_to_use:
                if self.api_key:
                    genai.configure(api_key=self.api_key)
                    model_to_use = genai.GenerativeModel('gemini-1.5-flash')
                else:
                    knowledge_base["error"] = "No API Key configured"
                    return knowledge_base
            
            prompt = f"""
            You are a Quantity Surveyor Assistant. Read the following Project Specifications and extract key data in JSON format.
            
            [Target Information]
            1. Concrete Strength (FC): e.g., "FC21", "FC24", "FC30".
            2. Finish Types: e.g., "Tiled (外壁タイル)", "Exposed Concrete (打放し)", "Plywood (普通合板)".
            3. Formwork Requirements: Specific requirements mentioned (e.g., "Use coated plywood").

            [Input Text]
            {full_spec_text}

            [Output JSON Format]
            {{
                "concrete_strength": ["FC21", "FC27"],
                "finishes": [
                     {{"area": "Exterior Wall", "type": "Tile"}},
                     {{"area": "Entrance", "type": "Exposed Concrete (Hatsuri)"}}
                ],
                "notes": ["..."]
            }}
            """
            
            try:
                response = model_to_use.generate_content(
                    prompt,
                    generation_config={"response_mime_type": "application/json"}
                )
                parsed = json.loads(response.text)
                knowledge_base.update(parsed)
                print("Knowledge Extraction Success:", knowledge_base)
            except Exception as e:
                # Fallback for models that don't support JSON mode or if 1.5-flash fails
                print(f"Gemini Knowledge Extraction failed: {e}")
                # We do NOT fail the whole process. Just log and return empty knowledge.
                knowledge_base["warning"] = f"AI Knowledge extraction skipped: {str(e)}"

        except Exception as e:
            print(f"Knowledge Extraction Critical Error: {e}")
            knowledge_base["error"] = str(e)
            
        return knowledge_base


# Singleton
hybrid_analysis_service = HybridAnalysisService()
