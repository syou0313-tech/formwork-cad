"""
空間グラフモデル (Graph-Based Spatial Model)
パラメトリックBIMを実現するためのノード・エッジ・グラフ構造
"""

from sqlalchemy import Column, Integer, Float, ForeignKey, DateTime, String, Boolean, Enum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from geoalchemy2 import Geometry
from datetime import datetime
import enum

from app.db.database import Base

class EdgeType(str, enum.Enum):
    WALL = "wall"
    BEAM = "beam"
    BOUNDARY = "boundary" # スラブや部屋の境界線
    VIRTUAL = "virtual"   # 計算用の仮想線

class SpatialNode(Base):
    """
    空間ノード (Spatial Node)
    座標の唯一の正解（Single Source of Truth）
    全ての部材はこのノードを参照して形状を定義する。
    """
    __tablename__ = "spatial_nodes"

    id = Column(UUID(as_uuid=True), primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 座標 (メートル単位, World Coordinate System)
    # 検索高速化のために個別のカラムを持たせるが、Geometryが正
    x = Column(Float, nullable=False, index=True)
    y = Column(Float, nullable=False, default=0) # 高さ (Floor Level)
    z = Column(Float, nullable=False, index=True)
    
    # PostGIS Geometry (Point Z, SRID 4326 for consistency with existing system, or use 3857/Cartesian)
    # Using 4326 (Lat/Lon) for meters is bad practice but for compatibility with existing 'spatial.py' we might need to check.
    # Report said "Unified World Coordinate System" with Meters.
    # If we use Geometry(POINTZ), we should stick to a metric SRID or pure Cartesian if not using GIS features heavily.
    # However, existing spatial.py uses 4326. We will stick to Cartesian coordinates stored in columns, 
    # and maybe a simple Geometry for indexing if needed. 
    # Report REQ-GEO-001 says "World Coordinate System ... Meters ... Double Precision".
    # GeoAlchemy Geometry is good for indexing.
    geometry = Column(
        Geometry(geometry_type='POINTZ', srid=4326, spatial_index=True),
        nullable=True 
    )

    # 拘束条件
    is_fixed = Column(Boolean, default=False, comment="グリッド交点など、移動不可能なノード")
    
    # メタデータ
    floor = Column(String(50), nullable=True, index=True) # 階層
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # リレーション
    # edges_start = relationship("SpatialEdge", back_populates="start_node", foreign_keys="SpatialEdge.start_node_id")
    # edges_end = relationship("SpatialEdge", back_populates="end_node", foreign_keys="SpatialEdge.end_node_id")


class SpatialEdge(Base):
    """
    空間エッジ (Spatial Edge)
    2つのノードを結ぶ線分。壁や梁の実体。
    """
    __tablename__ = "spatial_edges"

    id = Column(UUID(as_uuid=True), primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)

    # トポロジー接続
    start_node_id = Column(UUID(as_uuid=True), ForeignKey("spatial_nodes.id"), nullable=False)
    end_node_id = Column(UUID(as_uuid=True), ForeignKey("spatial_nodes.id"), nullable=False)
    
    # 属性
    type = Column(String(50), nullable=False) # wall, beam, etc. (Enum value as string)
    
    # パラメータ (厚み、高さ、部材IDなど)
    # 既存の SpatialWall.thickness_mm などはここに格納される
    properties = Column(JSONB, nullable=True, default={})
    
    # Geometry (LineString Z)
    # ノード座標から自動生成されるキャッシュ。
    # 検索（「この領域に含まれる壁は？」）に使用。
    geometry = Column(
        Geometry(geometry_type='LINESTRINGZ', srid=4326, spatial_index=True),
        nullable=True
    )
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # リレーション
    start_node = relationship("SpatialNode", foreign_keys=[start_node_id])
    end_node = relationship("SpatialNode", foreign_keys=[end_node_id])
