
"""
Graph Service
空間グラフの操作ロジック（ノード作成、スナップ、エッジ生成）
"""

from typing import List, Optional, Tuple
from uuid import UUID
import uuid
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from geoalchemy2.shape import to_shape
from shapely.geometry import Point, LineString
from geoalchemy2.elements import WKTElement

from app.models.spatial_graph import SpatialNode, SpatialEdge, EdgeType

class GraphService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_or_snap_node(self, project_id: UUID, x: float, y: float, z: float, tolerance_mm: float = 10.0) -> SpatialNode:
        """
        指定された座標にノードを作成する。
        既存のノードが許容誤差(tolerance)内にあれば、そのノードを返す（スナップ）。
        """
        # 1. 許容誤差内のノードを検索 (簡易的にBounding Boxで検索し、Python側で距離判定)
        # tolerance_mm はメートル単位に変換
        tol_m = tolerance_mm / 1000.0
        
        # SQLでの範囲検索 (Index活用)
        stmt = select(SpatialNode).where(
            SpatialNode.project_id == project_id,
            SpatialNode.x.between(x - tol_m, x + tol_m),
            SpatialNode.y.between(y - tol_m, y + tol_m), # 高さも考慮
            SpatialNode.z.between(z - tol_m, z + tol_m)
        )
        result = await self.db.execute(stmt)
        candidates = result.scalars().all()
        
        best_node = None
        min_dist_sq = (tol_m ** 2) + 1.0 # 許容範囲外で初期化

        for node in candidates:
            dist_sq = (node.x - x)**2 + (node.y - y)**2 + (node.z - z)**2
            if dist_sq < min_dist_sq and dist_sq <= tol_m**2:
                min_dist_sq = dist_sq
                best_node = node
        
        if best_node:
            return best_node

        # 2. 見つからなければ新規作成
        new_node = SpatialNode(
            id=uuid.uuid4(),
            project_id=project_id,
            x=x,
            y=y,
            z=z,
            # GeometryはTriggerまたはアプリ側で設定。今回は明示的にPoint Zを入れる
            geometry=WKTElement(f"POINTZ({x} {y} {z})", srid=4326) 
        )
        self.db.add(new_node)
        await self.db.flush() # ID確定のため
        return new_node

    async def create_edge(self, project_id: UUID, start_node: SpatialNode, end_node: SpatialNode, 
                          edge_type: str, properties: dict = {}) -> SpatialEdge:
        """
        2つのノード間にエッジを作成する。
        """
        # 既存エッジのチェック（多重定義防止）は必要？一旦スキップ
        
        # Geometry生成 (LineString Z)
        line_wkt = WKTElement(f"LINESTRINGZ({start_node.x} {start_node.y} {start_node.z}, {end_node.x} {end_node.y} {end_node.z})", srid=4326)

        new_edge = SpatialEdge(
            id=uuid.uuid4(),
            project_id=project_id,
            start_node_id=start_node.id,
            end_node_id=end_node.id,
            type=edge_type,
            properties=properties,
            geometry=line_wkt
        )
        self.db.add(new_edge)
        return new_edge

    async def move_node(self, node_id: UUID, new_x: float, new_y: float, new_z: float):
        """
        ノードを移動し、接続する全てのエッジのGeometryを更新する
        """
        node = await self.db.get(SpatialNode, node_id)
        if not node:
            raise ValueError(f"Node {node_id} not found")
        
        if node.is_fixed:
            raise ValueError(f"Node {node_id} is fixed and cannot be moved")

        # 座標更新
        node.x = new_x
        node.y = new_y
        node.z = new_z
        node.geometry = WKTElement(f"POINTZ({new_x} {new_y} {new_z})", srid=4326)
        
        # 接続エッジの更新
        # Start Nodeとして参照しているエッジ
        stmt_start = select(SpatialEdge).where(SpatialEdge.start_node_id == node.id)
        result_start = await self.db.execute(stmt_start)
        edges_start = result_start.scalars().all()
        
        for edge in edges_start:
            # End Nodeを取得する必要がある (lazy loading or explicit query)
            # ここでは簡単のため、edge.end_node が load されているか、あるいはqueryする
            # relationshipがasyncでうまく効くか未確認、念のためIDから再取得推奨だが、
            # Session内なのでawait self.db.get(SpatialNode, edge.end_node_id) する
            end_n = await self.db.get(SpatialNode, edge.end_node_id)
            edge.geometry = WKTElement(f"LINESTRINGZ({new_x} {new_y} {new_z}, {end_n.x} {end_n.y} {end_n.z})", srid=4326)
            
        # End Nodeとして参照しているエッジ
        stmt_end = select(SpatialEdge).where(SpatialEdge.end_node_id == node.id)
        result_end = await self.db.execute(stmt_end)
        edges_end = result_end.scalars().all()
        
        for edge in edges_end:
            start_n = await self.db.get(SpatialNode, edge.start_node_id)
            edge.geometry = WKTElement(f"LINESTRINGZ({start_n.x} {start_n.y} {start_n.z}, {new_x} {new_y} {new_z})", srid=4326)
            
        await self.db.flush()

    async def get_project_graph(self, project_id: UUID) -> Tuple[List[SpatialNode], List[SpatialEdge]]:
        """
        指定されたプロジェクトの全ノードとエッジを取得する
        """
        stmt_nodes = select(SpatialNode).where(SpatialNode.project_id == project_id)
        result_nodes = await self.db.execute(stmt_nodes)
        nodes = result_nodes.scalars().all()

        stmt_edges = select(SpatialEdge).where(SpatialEdge.project_id == project_id)
        result_edges = await self.db.execute(stmt_edges)
        edges = result_edges.scalars().all()

        return nodes, edges
