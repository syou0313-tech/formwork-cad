import io
from typing import Any, Dict, List
from uuid import UUID, uuid4

import ezdxf
from shapely.geometry import Polygon


import logging
logger = logging.getLogger(__name__)

class ImportService:
    @staticmethod
    def parse_dxf(
        file_content: bytes,
        project_id: UUID,
        floor_id: UUID
    ) -> List[Dict[str, Any]]:
        """
        DXFファイル(bytes)をパースし、Memberモデルの作成用辞書リストを返す。
        
        Args:
            file_content: DXFファイルのバイナリデータ
            project_id: プロジェクトID
            floor_id: 階ID
            
        Returns:
            List[Dict]: Memberモデル作成用の辞書リスト
        """
        # Load DXF
        # ezdxf handles string/bytes automatically if we use correct loader,
        # but load_from_stream needs text stream for DXF usually, or use loading from bytes if supported.
        # ezdxf.load() takes a filename. ezdxf.read() takes a stream.
        # For bytes, we might need to decode or use BytesIO.
        # DXF is typically text-based (ASCII).

        try:
            # Try loading as text string (assuming UTF-8 or CP932/Shift-JIS for JWW)
            try:
                text_content = file_content.decode('utf-8')
            except UnicodeDecodeError:
                text_content = file_content.decode('cp932')  # Common for Jw_cad

            doc = ezdxf.read(io.StringIO(text_content))
            msp = doc.modelspace()
        except Exception as e:
            raise ValueError(f"Failed to load DXF: {str(e)}")

        members_data = []

        # Jw_cad default layers or standard ones
        # We look for: WALL, COLUMN, BEAM, SLAB, or any layer.
        # Map Layer -> Type

        for entity in msp:
            dxftype = entity.dxftype()
            layer = entity.dxf.layer.upper()

            # Determine Member Type
            # 正典の短形式部材型コード（COL/GIR/WAL/SLB）で書き込む。
            # 旧実装の長形式（'COLUMN'等）は積算エンジンの分岐に一致せず、
            # 全部材が汎用式（周長×高さ）で誤計算されていた（2026-06-11 監査で是正）
            member_type = "WAL"  # Default
            if "COLUMN" in layer or "COL" in layer or layer == "C":
                member_type = "COL"
            elif "BEAM" in layer or "GIR" in layer or layer == "G":
                member_type = "GIR"
            elif "SLAB" in layer or "SLB" in layer or layer == "S":
                member_type = "SLB"
            elif "WALL" in layer or "WAL" in layer or layer == "W":
                member_type = "WAL"
            else:
                # Skip unknown layers? Or import as WALL?
                # For now, import everything that looks like a shape as WALL if unsure,
                # but maybe skip 'TEXT', 'DIM', etc.
                if layer in ['TEXT', 'DIM', 'DIMS', 'Defpoints', '0']:
                    continue

            points = []
            if dxftype in ('LWPOLYLINE', 'POLYLINE'):
                # Extract points
                # .get_points() returns list of (x, y, [start_width, [end_width, [bulge]]])
                # We just need x, y.
                # For POLYLINE (old), need to iterate vertices.
                if dxftype == 'LWPOLYLINE':
                    with entity.points("xy") as p:
                        points = list(p)
                else:
                    # POLYLINE (2D or 3D)
                    points = [v.dxf.location[:2] for v in entity.vertices]

            # Check closed?
            if dxftype == 'LWPOLYLINE':
                is_closed = entity.closed
            elif dxftype == 'POLYLINE':
                is_closed = entity.is_closed
            else:
                is_closed = False

            # If not closed, but first==last, treat as closed
            if points and points[0] != points[-1] and is_closed:
                points.append(points[0])
            elif points and points[0] == points[-1]:
                is_closed = True

            if is_closed and len(points) >= 3:
                # Convert mm -> m
                poly_points_m = [(p[0] / 1000.0, p[1] / 1000.0) for p in points]

                try:
                    shapely_poly = Polygon(poly_points_m)
                    if not shapely_poly.is_valid:
                        shapely_poly = shapely_poly.buffer(0) # Fix self-intersection etc

                    wkt = shapely_poly.wkt
                    bounds = shapely_poly.bounds # (minx, miny, maxx, maxy)

                    width = bounds[2] - bounds[0]
                    depth = bounds[3] - bounds[1]
                    # pos_x/pos_y/pos_z は部材「中心」（全アプリ共通規約）。
                    # 旧実装は最小角を入れており、ジオメトリ再生成時に部材が w/2,d/2 ずれた
                    pos_x = (bounds[0] + bounds[2]) / 2.0
                    pos_y = (bounds[1] + bounds[3]) / 2.0

                    members_data.append({
                        "id": uuid4(),
                        "project_id": project_id, # Actually Member doesn't have project_id, only floor_id
                        "floor_id": floor_id,
                        "type": member_type,
                        "name": f"Imp-{layer}-{len(members_data)+1}",
                        "width": width,
                        "height": 3.0, # Default height
                        "depth": depth,
                        "pos_x": pos_x,
                        "pos_y": pos_y,
                        # pos_z=中心: 底面を FL(0) に置く → 高さの半分
                        "pos_z": 1.5,
                        "geometry": wkt,
                        "is_confirmed": False,
                        "is_locked": False
                    })
                except Exception:
                    continue # Skip invalid polygons

        return members_data
