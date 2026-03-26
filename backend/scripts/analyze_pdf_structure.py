
import fitz  # PyMuPDF
import json
import re
import math
import numpy as np
import shapely.ops
from shapely.geometry import LineString, Polygon, Point, box
from pathlib import Path

# PDFパス (新栄1丁目 構造図)
PDF_PATH = "uploads/新栄1丁目　構造図.pdf"
OUTPUT_JSON = "detected_structure.json"

class GeometryEngine:
    """
    翔理論に基づく幾何構造解析エンジン
    Geometry-First Architecture with Text Interference Filter & Grid Snapping
    """
    def __init__(self, page, scale_mm_per_pixel):
        self.page = page
        self.scale = scale_mm_per_pixel
        self.vectors = []
        self.texts = []
        self.polygons = []
        self.classified_members = []
        self.x_grids = []
        self.y_grids = []
    
    def extract_vectors(self):
        """ベクターデータとテキストを抽出"""
        # 1. Text Extraction
        blocks = self.page.get_text("dict")["blocks"]
        for block in blocks:
            if "lines" not in block: continue
            for line in block["lines"]:
                for span in line["spans"]:
                    text = span["text"].strip()
                    bbox = fitz.Rect(span["bbox"])
                    center = ((bbox.x0+bbox.x1)/2, (bbox.y0+bbox.y1)/2)
                    self.texts.append({
                        "text": text, "bbox": bbox, "center": center
                    })
                    
                    # Store Grids for Snapping logic
                    if m := re.match(r"^([XY])(\d+)$", text):
                         g = {"label": text, "center": center}
                         if m.group(1) == "X": self.x_grids.append(g)
                         else: self.y_grids.append(g)

        # 2. Line Extraction
        paths = self.page.get_drawings()
        raw_vectors = []
        for p in paths:
            for item in p["items"]:
                if item[0] == "l": # line
                    raw_vectors.append(LineString([item[1], item[2]]))
                elif item[0] == "re": # rect -> 4 lines
                    r = item[1]
                    p1 = (r.x0, r.y0); p2 = (r.x1, r.y0)
                    p3 = (r.x1, r.y1); p4 = (r.x0, r.y1)
                    raw_vectors.append(LineString([p1, p2]))
                    raw_vectors.append(LineString([p2, p3]))
                    raw_vectors.append(LineString([p3, p4]))
                    raw_vectors.append(LineString([p4, p1]))
        
        # 3. Text Interference Filter (翔理論 Addition)
        self.vectors = self.filter_text_interference(raw_vectors)
        print(f"    - Extracted {len(raw_vectors)} lines. Post-Filter: {len(self.vectors)} lines.")

    def filter_text_interference(self, vectors):
        """テキスト領域と干渉するベクトルを除外する"""
        filtered = []
        text_boxes = [box(t["bbox"].x0, t["bbox"].y0, t["bbox"].x1, t["bbox"].y1).buffer(1.0) for t in self.texts]
        
        # Optimize with STRtree if needed, but linear scan okay for small N (<1000 texts)
        # Using shapely.strtree might be overkill but robust. Linear for now.
        
        for v in vectors:
            is_noise = False
            v_envelope = v.envelope
            
            # Simple bounding box check first
            for tb in text_boxes:
                if tb.intersects(v):
                    intersection = tb.intersection(v)
                    if intersection.length / v.length > 0.8: # 80% inside text
                        is_noise = True
                        break
            
            if not is_noise:
                filtered.append(v)
                
        return filtered

    def repair_topology(self, snap_tolerance=2.0): 
        """トポロジー修復: 端点スナップと重複削除"""
        if not self.vectors: return
        
        # 1. Merge Lines
        merged_lines = shapely.ops.unary_union(self.vectors)
        
        # 2. Extract constituent line strings
        if merged_lines.geom_type == 'MultiLineString':
            lines = list(merged_lines.geoms)
        else:
            lines = [merged_lines]
            
        self.vectors = lines
        print(f"    - Topology merged into {len(self.vectors)} segments.")

    def polygonize(self):
        """閉空間（ポリゴン）の抽出"""
        if not self.vectors: return
        
        self.polygons = list(shapely.ops.polygonize(self.vectors))
        print(f"    - Polygonized: Found {len(self.polygons)} closed regions.")
        
        # Min Area Filter (50px approx 0.05m2)
        self.polygons = [p for p in self.polygons if p.area > 50] 

    def snap_to_grid(self, point_coords):
        """指定された座標を最寄りの通り芯交点または芯線にスナップする (Deterministic Guardrail)"""
        x, y = point_coords
        
        # Constants for snapping (e.g. 15px radius approx 400mm)
        SNAP_RADIUS = 15.0
        
        best_x = x
        best_y = y
        min_dist_x = SNAP_RADIUS
        min_dist_y = SNAP_RADIUS
        
        # Snap X (Vertical Grids determine X coordinate)
        for g in self.x_grids:
            gx = g["center"][0]
            dist = abs(gx - x)
            if dist < min_dist_x:
                min_dist_x = dist
                best_x = gx
                
        # Snap Y (Horizontal Grids determine Y coordinate)
        for g in self.y_grids:
            gy = g["center"][1]
            dist = abs(gy - y)
            if dist < min_dist_y:
                min_dist_y = dist
                best_y = gy
        
        return [best_x, best_y]

    def map_attributes(self):
        """符号とポリゴンの紐付け（翔理論: 15エージェント対応）"""
        # 記号パターン → タイプ のマッピング
        patterns = [
            # 柱
            (re.compile(r"^C\d+[A-Z]?$"), "COLUMN"),
            # 大梁
            (re.compile(r"^G\d+.*$"), "GIRDER"),
            (re.compile(r"^Gx\d+.*$"), "GIRDER"),
            (re.compile(r"^Gy\d+.*$"), "GIRDER"),
            # 小梁
            (re.compile(r"^B\d+.*$"), "BEAM"),
            (re.compile(r"^b\d+.*$"), "BEAM"),
            # 壁
            (re.compile(r"^[E]?W\d+[A-Z]?$"), "WALL"),
            (re.compile(r"^CS\d+.*$"), "WALL"),  # Cross Section (壁端部)
            # スラブ
            (re.compile(r"^S\d+[A-Z]?$"), "SLAB"),
            (re.compile(r"^SL\d+.*$"), "SLAB"),
            # 基礎
            (re.compile(r"^F\d+[A-Z]?$"), "FOUNDATION"),
            # 地中梁
            (re.compile(r"^FG\d+.*$"), "FOUNDATION_BEAM"),
            (re.compile(r"^FGx\d+.*$"), "FOUNDATION_BEAM"),
            (re.compile(r"^FGy\d+.*$"), "FOUNDATION_BEAM"),
            # 階段
            (re.compile(r"^ST\d+.*$"), "STAIR"),
            (re.compile(r"^STR\d+.*$"), "STAIR"),
            # ピット
            (re.compile(r"^PIT\d+.*$"), "PIT"),
            # 土間
            (re.compile(r"^DOM\d+.*$"), "DOMA"),
            # パラペット
            (re.compile(r"^PAR\d+.*$"), "PARAPET"),
            # 手摺壁
            (re.compile(r"^HRW\d+.*$"), "HANDRAIL_WALL"),
            # 庇
            (re.compile(r"^EVE\d+.*$"), "EAVE"),
            # 壁開口
            (re.compile(r"^AW\d+.*$"), "WALL_OPENING"),
            (re.compile(r"^AD\d+.*$"), "WALL_OPENING"),
            (re.compile(r"^SD\d+.*$"), "WALL_OPENING"),
        ]

        for poly in self.polygons:
            # Determine Center (Snapped)
            raw_center = list(poly.centroid.coords)[0]
            snapped_center = self.snap_to_grid(raw_center)
            
            member = {
                "type": "UNKNOWN",
                "label": "Unknown",
                "geometry": list(poly.exterior.coords),
                "center": snapped_center,
                "area": poly.area
            }
            
            # Find contained text or closest text
            best_text = None
            min_dist = 1000
            
            for t in self.texts:
                p_text = Point(t["center"])
                if poly.contains(p_text):
                    best_text = t
                    break
            
            if not best_text:
                for t in self.texts:
                    dist = poly.distance(Point(t["center"]))
                    if dist < 20: 
                        if dist < min_dist:
                            min_dist = dist
                            best_text = t
            
            if best_text:
                label = best_text["text"]
                member["label"] = label
                # パターンマッチング
                matched = False
                for pattern, member_type in patterns:
                    if pattern.match(label):
                        member["type"] = member_type
                        matched = True
                        break
                if not matched:
                    member["type"] = "OTHER_LABELED"
            
            self.classified_members.append(member)



def detect_floor_name(page):
    text = page.get_text()
    match = re.search(r"(R|\d+)[階F](?:[床梁]?)伏図", text)
    if match: return f"{match.group(1)}F" if match.group(1).isdigit() or match.group(1)=="R" else match.group(1)

    match_sl = re.search(r"\b(R|\d+)SL[\+±\-]", text)
    if match_sl: return f"{match_sl.group(1)}F" if match_sl.group(1).isdigit() or match_sl.group(1)=="R" else match_sl.group(1)
    return None

def analyze_structure():
    doc = fitz.open(PDF_PATH)
    all_floors_data = {}
    
    print(f"📖 Analyzing PDF: {PDF_PATH} ({len(doc)} pages) - Sho Theory Mode + Text Filter")

    for page_num, page in enumerate(doc):
        floor_name = detect_floor_name(page)
        if not floor_name:
            continue
            
        print(f"🔍 Found Floor: {floor_name} (Page {page_num})")
        
        scale = 35.285 
        engine = GeometryEngine(page, scale)
        
        # Pipeline Execution
        engine.extract_vectors()
        engine.repair_topology()
        engine.polygonize()
        engine.map_attributes()
        
        # 翔理論: エージェントタイプごとにセクションを分ける
        # 各エージェントが拾った部材を正しいDBフォルダに分類
        type_sections = {
            "columns": [],      # COLUMN
            "girders": [],      # GIRDER
            "beams": [],        # BEAM
            "walls": [],        # WALL
            "slabs": [],        # SLAB
            "foundations": [],  # FOUNDATION
            "foundation_beams": [],  # FOUNDATION_BEAM
            "stairs": [],       # STAIR
            "pits": [],         # PIT
            "domas": [],        # DOMA
            "parapets": [],     # PARAPET
            "handrail_walls": [],  # HANDRAIL_WALL
            "eaves": [],        # EAVE
            "wall_openings": [],   # WALL_OPENING
            "slab_openings": [],   # SLAB_OPENING
            "others": [],       # UNKNOWN / OTHER_LABELED
        }
        
        # タイプからセクション名へのマッピング
        type_to_section = {
            "COLUMN": "columns",
            "GIRDER": "girders",
            "BEAM": "beams",
            "WALL": "walls",
            "SLAB": "slabs",
            "FOUNDATION": "foundations",
            "FOUNDATION_BEAM": "foundation_beams",
            "STAIR": "stairs",
            "PIT": "pits",
            "DOMA": "domas",
            "PARAPET": "parapets",
            "HANDRAIL_WALL": "handrail_walls",
            "EAVE": "eaves",
            "WALL_OPENING": "wall_openings",
            "SLAB_OPENING": "slab_openings",
        }
        
        for m in engine.classified_members:
            m_type = m.get("type", "UNKNOWN")
            section = type_to_section.get(m_type, "others")
            type_sections[section].append(m)
        
        # Export Grids
        grids = {"X": engine.x_grids, "Y": engine.y_grids}

        # フロアデータに全セクションを追加
        floor_data = {
            "grids": grids,
            "scale_mm_per_pixel": scale
        }
        floor_data.update(type_sections)
        
        all_floors_data[floor_name] = floor_data

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(all_floors_data, f, indent=4, ensure_ascii=False)
        
    print(f"✅ Analysis Complete. Saved to {OUTPUT_JSON}")
    for floor, data in all_floors_data.items():
        counts = []
        for section, items in data.items():
            if isinstance(items, list) and len(items) > 0:
                counts.append(f"{section}: {len(items)}")
        print(f"  - {floor}: {', '.join(counts)}")


if __name__ == "__main__":
    analyze_structure()
