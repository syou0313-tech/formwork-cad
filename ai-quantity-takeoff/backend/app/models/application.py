"""
アプリケーションデータモデル
プロジェクト、図面、アノテーション、積算項目のSQLAlchemyモデル
"""

from sqlalchemy import Column, String, Float, Boolean, DateTime, ForeignKey, Text, func
from sqlalchemy.dialects.postgresql import UUID, JSONB, TIMESTAMP
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

from app.db.database import Base


class Project(Base):
    """プロジェクトモデル"""
    __tablename__ = "projects"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    status = Column(Text, default='draft')
    settings = Column(JSONB, nullable=True, comment='Project settings (MLIT compliance, etc.)')
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    drawings = relationship("Drawing", back_populates="project", cascade="all, delete-orphan")
    estimation_items = relationship("EstimationItem", back_populates="project", cascade="all, delete-orphan")


class Drawing(Base):
    """図面モデル"""
    __tablename__ = "drawings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(UUID(as_uuid=True), ForeignKey('projects.id', ondelete='CASCADE'), nullable=False, index=True)
    filename = Column(Text, nullable=False)
    storage_path = Column(Text, nullable=False)
    scale = Column(Float, default=1.0)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    project = relationship("Project", back_populates="drawings")
    annotations = relationship("Annotation", back_populates="drawing", cascade="all, delete-orphan")


class Annotation(Base):
    """アノテーションモデル"""
    __tablename__ = "annotations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    drawing_id = Column(UUID(as_uuid=True), ForeignKey('drawings.id', ondelete='CASCADE'), nullable=False, index=True)
    type = Column(Text, nullable=True)
    data = Column(JSONB, nullable=False)
    layer_name = Column(Text, default='default')
    confidence = Column(Float, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)

    # Relationships
    drawing = relationship("Drawing", back_populates="annotations")


class EstimationItem(Base):
    """積算項目モデル（階層構造対応）"""
    __tablename__ = "estimation_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id = Column(UUID(as_uuid=True), ForeignKey('projects.id', ondelete='CASCADE'), nullable=False, index=True)
    parent_id = Column(UUID(as_uuid=True), ForeignKey('estimation_items.id', ondelete='CASCADE'), nullable=True, index=True)
    
    # 積算項目の基本情報
    code = Column(Text, nullable=True)
    name = Column(Text, nullable=False)
    unit = Column(Text, nullable=False)
    quantity = Column(Float, default=0.0)
    unit_price = Column(Float, default=0.0)
    material_cost = Column(Float, default=0.0)
    labor_cost = Column(Float, default=0.0)
    expense_cost = Column(Float, default=0.0)
    
    # メタデータ
    is_compound = Column(Boolean, default=False)
    source_id = Column(UUID(as_uuid=True), nullable=True)
    is_locked = Column(Boolean, default=False)
    
    # 図形データ（CADエディタとの連携用）
    shape_type = Column(Text, nullable=True, comment='Type of shape: rectangle or polygon')
    shape_data = Column(JSONB, nullable=True, comment='JSON data containing shape coordinates')
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    project = relationship("Project", back_populates="estimation_items")
    parent = relationship("EstimationItem", remote_side=[id], backref="children")
