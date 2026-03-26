"""
空間データモデル
GeoAlchemy2を使用したPostGIS空間型のORMマッピング
"""

from sqlalchemy import Column, Integer, Float, ForeignKey, DateTime, String, Boolean
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from geoalchemy2 import Geometry
from datetime import datetime

from app.db.database import Base






class SpatialColumn(Base):
    """
    柱の空間データモデル
    優先順位: 最高（他の全ての部材から控除される）
    """
    __tablename__ = "spatial_columns"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 部材マスター参照（符号→仕様のマッピング）
    member_master_id = Column(Integer, ForeignKey("member_master.id"), nullable=True, index=True)
    
    # 幾何学データ（SRID 4326 = WGS84、spatial_index=Trueで空間インデックス作成）
    geometry = Column(
        Geometry(geometry_type='POLYGON', srid=4326, spatial_index=True),
        nullable=False
    )
    
    # 属性データ
    width_mm = Column(Float, nullable=False)
    depth_mm = Column(Float, nullable=False)
    height_mm = Column(Float, nullable=False)
    column_type_name = Column(String, nullable=True)
    
    # レイヤー管理フィールド
    layer = Column(String, nullable=False, default='L2_CONFIRMED', index=True, comment="L1_AI or L2_CONFIRMED")
    status = Column(String, nullable=False, default='confirmed', index=True, comment="ai_suggestion, confirmed, manual")
    confidence = Column(Float, nullable=True, comment="AI confidence score (0.0-1.0)")
    edited_by_user = Column(Boolean, nullable=False, default=False, comment="User has edited this element")
    original_ai_data = Column(JSONB, nullable=True, comment="Original AI output for history")
    
    # 計算結果（キャッシュ）
    net_geometry = Column(
        Geometry(geometry_type='MULTIPOLYGON', srid=4326, spatial_index=True),
        nullable=True,
        comment="減算後のジオメトリ（建築的ブール演算の結果）"
    )
    gross_volume_m3 = Column(Float, nullable=True)
    net_volume_m3 = Column(Float, nullable=True)
    formwork_area_sqm = Column(Float, nullable=True)
    
    # ============================================================
    # 階層・配置情報（3D表示用）
    # ============================================================
    # Topology: Center Node ID
    center_node_id = Column(UUID(as_uuid=True), ForeignKey("spatial_nodes.id"), nullable=True, index=True, comment="Topology Node ID")

    floor = Column(String(50), nullable=True, index=True, comment="階層（1F, 2F等）")
    floor_level_mm = Column(Float, nullable=True, comment="この部材のFL（床レベル）mm")
    z_offset_mm = Column(Float, nullable=True, default=0, comment="FLからのZ方向オフセット")
    
    # 通り芯基準配置
    grid_x = Column(String(50), nullable=True, comment="X方向通り芯名（X1, X2等）")
    grid_y = Column(String(50), nullable=True, comment="Y方向通り芯名（Y1, Y2等）")
    offset_x_mm = Column(Float, nullable=True, default=0, comment="通り芯からのX方向オフセット")
    offset_y_mm = Column(Float, nullable=True, default=0, comment="通り芯からのY方向オフセット")
    
    # 部材識別
    member_name = Column(String(100), nullable=True, comment="部材名（C1, C2等）")
    
    # ============================================================
    # 図面参照情報（2D表示用ページフィルタ）
    # ============================================================
    source_drawing_id = Column(UUID(as_uuid=True), nullable=True, index=True, comment="参照元の図面ID")
    source_page = Column(Integer, nullable=True, comment="参照元のページ番号")
    source_drawing_type = Column(String(50), nullable=True, comment="structural, design, section, plan")
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # リレーション
    # project = relationship("Project", back_populates="spatial_columns")
    member_master = relationship("MemberMaster")


class SpatialBeam(Base):
    """
    梁の空間データモデル
    優先順位: 2番目（壁・スラブから控除される）
    """
    __tablename__ = "spatial_beams"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 部材マスター参照（符号→仕様のマッピング）
    member_master_id = Column(Integer, ForeignKey("member_master.id"), nullable=True, index=True)
    
    # 幾何学データ（線形から拡張した矩形ポリゴン）
    geometry = Column(
        Geometry(geometry_type='POLYGON', srid=4326, spatial_index=True),
        nullable=False
    )
    
    # 属性データ
    width_mm = Column(Float, nullable=False)
    height_mm = Column(Float, nullable=False)
    length_mm = Column(Float, nullable=False)
    beam_type_name = Column(String, nullable=True)
    
    # レイヤー管理フィールド
    layer = Column(String, nullable=False, default='L2_CONFIRMED', index=True, comment="L1_AI or L2_CONFIRMED")
    status = Column(String, nullable=False, default='confirmed', index=True, comment="ai_suggestion, confirmed, manual")
    confidence = Column(Float, nullable=True, comment="AI confidence score (0.0-1.0)")
    edited_by_user = Column(Boolean, nullable=False, default=False, comment="User has edited this element")
    original_ai_data = Column(JSONB, nullable=True, comment="Original AI output for history")
    
    # 計算結果
    net_geometry = Column(
        Geometry(geometry_type='MULTIPOLYGON', srid=4326, spatial_index=True),
        nullable=True,
        comment="減算後のジオメトリ（建築的ブール演算の結果）"
    )
    gross_volume_m3 = Column(Float, nullable=True)
    net_volume_m3 = Column(Float, nullable=True)
    formwork_area_sqm = Column(Float, nullable=True)
    
    # ============================================================
    # 階層・配置情報（3D表示用）
    # ============================================================
    # Topology: Start/End Node IDs
    start_node_id = Column(UUID(as_uuid=True), ForeignKey("spatial_nodes.id"), nullable=True, index=True)
    end_node_id = Column(UUID(as_uuid=True), ForeignKey("spatial_nodes.id"), nullable=True, index=True)

    floor = Column(String(50), nullable=True, index=True, comment="階層（1F, 2F等）")
    floor_level_mm = Column(Float, nullable=True, comment="この部材のFL（床レベル）mm")
    z_offset_mm = Column(Float, nullable=True, default=0, comment="FLからのZ方向オフセット")
    
    # 通り芯基準配置（梁は始点・終点）
    start_grid_x = Column(String(50), nullable=True, comment="始点X方向通り芯名")
    start_grid_y = Column(String(50), nullable=True, comment="始点Y方向通り芯名")
    end_grid_x = Column(String(50), nullable=True, comment="終点X方向通り芯名")
    end_grid_y = Column(String(50), nullable=True, comment="終点Y方向通り芯名")
    
    # 部材識別
    member_name = Column(String(100), nullable=True, comment="部材名（G1, B1等）")
    
    # ============================================================
    # 図面参照情報（2D表示用ページフィルタ）
    # ============================================================
    source_drawing_id = Column(UUID(as_uuid=True), nullable=True, index=True, comment="参照元の図面ID")
    source_page = Column(Integer, nullable=True, comment="参照元のページ番号")
    source_drawing_type = Column(String(50), nullable=True, comment="structural, design, section, plan")
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # リレーション
    # project = relationship("Project", back_populates="spatial_beams")
    member_master = relationship("MemberMaster")


class SpatialWall(Base):
    """
    壁の空間データモデル
    優先順位: 3番目（スラブから控除される、柱・梁に控除される）
    """
    __tablename__ = "spatial_walls"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 部材マスター参照（符号→仕様のマッピング）
    member_master_id = Column(Integer, ForeignKey("member_master.id"), nullable=True, index=True)
    
    # 幾何学データ
    geometry = Column(
        Geometry(geometry_type='POLYGON', srid=4326, spatial_index=True),
        nullable=False
    )
    
    # 属性データ
    thickness_mm = Column(Float, nullable=False)
    height_mm = Column(Float, nullable=False)
    wall_type_name = Column(String, nullable=True)
    
    # レイヤー管理フィールド
    layer = Column(String, nullable=False, default='L2_CONFIRMED', index=True, comment="L1_AI or L2_CONFIRMED")
    status = Column(String, nullable=False, default='confirmed', index=True, comment="ai_suggestion, confirmed, manual")
    confidence = Column(Float, nullable=True, comment="AI confidence score (0.0-1.0)")
    edited_by_user = Column(Boolean, nullable=False, default=False, comment="User has edited this element")
    original_ai_data = Column(JSONB, nullable=True, comment="Original AI output for history")
    
    # 計算結果
    net_geometry = Column(
        Geometry(geometry_type='MULTIPOLYGON', srid=4326, spatial_index=True),
        nullable=True,
        comment="減算後のジオメトリ（建築的ブール演算の結果）"
    )
    gross_area_sqm = Column(Float, nullable=True)
    deduction_area_sqm = Column(Float, nullable=True)  # 柱・梁による控除
    net_area_sqm = Column(Float, nullable=True)
    gross_volume_m3 = Column(Float, nullable=True)
    net_volume_m3 = Column(Float, nullable=True)
    formwork_area_sqm = Column(Float, nullable=True)
    
    # ============================================================
    # 階層・配置情報（3D表示用）
    # ============================================================
    # Topology: Start/End Node IDs
    start_node_id = Column(UUID(as_uuid=True), ForeignKey("spatial_nodes.id"), nullable=True, index=True)
    end_node_id = Column(UUID(as_uuid=True), ForeignKey("spatial_nodes.id"), nullable=True, index=True)

    floor = Column(String(50), nullable=True, index=True, comment="階層（1F, 2F等）")
    floor_level_mm = Column(Float, nullable=True, comment="この部材のFL（床レベル）mm")
    z_offset_mm = Column(Float, nullable=True, default=0, comment="FLからのZ方向オフセット")
    
    # 通り芯基準配置（壁は始点・終点）
    start_grid_x = Column(String(50), nullable=True, comment="始点X方向通り芯名")
    start_grid_y = Column(String(50), nullable=True, comment="始点Y方向通り芯名")
    end_grid_x = Column(String(50), nullable=True, comment="終点X方向通り芯名")
    end_grid_y = Column(String(50), nullable=True, comment="終点Y方向通り芯名")
    
    # 部材識別
    member_name = Column(String(100), nullable=True, comment="部材名（W1, W2等）")
    
    # ============================================================
    # 図面参照情報（2D表示用ページフィルタ）
    # ============================================================
    source_drawing_id = Column(UUID(as_uuid=True), nullable=True, index=True, comment="参照元の図面ID")
    source_page = Column(Integer, nullable=True, comment="参照元のページ番号")
    source_drawing_type = Column(String(50), nullable=True, comment="structural, design, section, plan")
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # リレーション
    # project = relationship("Project", back_populates="spatial_walls")
    member_master = relationship("MemberMaster")



class SpatialSlab(Base):
    """
    スラブ（床）の空間データモデル
    優先順位: 最低（全ての部材に控除される）
    """
    __tablename__ = "spatial_slabs"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 部材マスター参照（符号→仕様のマッピング）
    member_master_id = Column(Integer, ForeignKey("member_master.id"), nullable=True, index=True)
    
    # 幾何学データ
    geometry = Column(
        Geometry(geometry_type='POLYGON', srid=4326, spatial_index=True),
        nullable=False
    )
    
    # 属性データ
    thickness_mm = Column(Float, nullable=False)
    slab_type_name = Column(String, nullable=True)
    
    # レイヤー管理フィールド
    layer = Column(String, nullable=False, default='L2_CONFIRMED', index=True, comment="L1_AI or L2_CONFIRMED")
    status = Column(String, nullable=False, default='confirmed', index=True, comment="ai_suggestion, confirmed, manual")
    confidence = Column(Float, nullable=True, comment="AI confidence score (0.0-1.0)")
    edited_by_user = Column(Boolean, nullable=False, default=False, comment="User has edited this element")
    original_ai_data = Column(JSONB, nullable=True, comment="Original AI output for history")
    
    # 計算結果
    net_geometry = Column(
        Geometry(geometry_type='MULTIPOLYGON', srid=4326, spatial_index=True),
        nullable=True,
        comment="減算後のジオメトリ（建築的ブール演算の結果）"
    )
    gross_area_sqm = Column(Float, nullable=True)
    deduction_area_sqm = Column(Float, nullable=True)  # 柱・梁・壁による控除
    net_area_sqm = Column(Float, nullable=True)
    gross_volume_m3 = Column(Float, nullable=True)
    net_volume_m3 = Column(Float, nullable=True)
    formwork_area_sqm = Column(Float, nullable=True)  # 底面のみ
    
    # ============================================================
    # 階層・配置情報（3D表示用）
    # ============================================================
    floor = Column(String(50), nullable=True, index=True, comment="階層（1F, 2F等）")
    floor_level_mm = Column(Float, nullable=True, comment="この部材のFL（床レベル）mm")
    z_offset_mm = Column(Float, nullable=True, default=0, comment="FLからのZ方向オフセット")
    
    # スラブの範囲（通り芯で定義）
    grid_x_from = Column(String(50), nullable=True, comment="X方向開始通り芯名")
    grid_x_to = Column(String(50), nullable=True, comment="X方向終了通り芯名")
    grid_y_from = Column(String(50), nullable=True, comment="Y方向開始通り芯名")
    grid_y_to = Column(String(50), nullable=True, comment="Y方向終了通り芯名")
    
    # 部材識別
    member_name = Column(String(100), nullable=True, comment="部材名（S1, S2等）")
    
    # ============================================================
    # 図面参照情報（2D表示用ページフィルタ）
    # ============================================================
    source_drawing_id = Column(UUID(as_uuid=True), nullable=True, index=True, comment="参照元の図面ID")
    source_page = Column(Integer, nullable=True, comment="参照元のページ番号")
    source_drawing_type = Column(String(50), nullable=True, comment="structural, design, section, plan")
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # リレーション
    # project = relationship("Project", back_populates="spatial_slabs")
    member_master = relationship("MemberMaster")



# ============================================================
# 図面マスタテーブル
# ============================================================

class DrawingGridMaster(Base):
    """
    通り芯マスタ
    図面上のグリッドライン（X1, X2, Y1, Y2...）を管理
    """
    __tablename__ = "drawing_grid_master"

    id = Column(Integer, primary_key=True, index=True)
    drawing_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 通り芯情報
    grid_name = Column(String(50), nullable=False, comment="通り芯名（X1, Y2等）")
    direction = Column(String(20), nullable=False, comment="'horizontal' or 'vertical'")
    position_mm = Column(Float, nullable=False, comment="基準点からの距離(mm)")
    pixel_position = Column(Float, nullable=True, comment="図面上のピクセル位置")
    
    # AI検出情報
    detected_by_ai = Column(Boolean, nullable=False, default=False)
    ai_confidence = Column(Float, nullable=True, comment="AI検出の信頼度")
    verified_by_user = Column(Boolean, nullable=False, default=False)
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DrawingScaleMaster(Base):
    """
    縮尺マスタ
    図面ごとの縮尺・DPIを管理
    """
    __tablename__ = "drawing_scale_master"

    id = Column(Integer, primary_key=True, index=True)
    drawing_id = Column(UUID(as_uuid=True), nullable=False, index=True, unique=True)
    
    # 縮尺情報
    scale_ratio = Column(Integer, nullable=False, default=100, comment="縮尺 (100 = 1:100)")
    dpi = Column(Integer, nullable=False, default=150, comment="図面DPI")
    mm_per_pixel = Column(Float, nullable=False, comment="1ピクセルあたりmm")
    pixel_per_meter = Column(Float, nullable=False, comment="1メートルあたりピクセル数")
    
    # キャリブレーション情報
    calibration_point1_pixel = Column(JSONB, nullable=True, comment="[x, y]")
    calibration_point1_real_mm = Column(JSONB, nullable=True, comment="[x, y]")
    calibration_point2_pixel = Column(JSONB, nullable=True, comment="[x, y]")
    calibration_point2_real_mm = Column(JSONB, nullable=True, comment="[x, y]")
    
    # 検証情報
    verified_by_user = Column(Boolean, nullable=False, default=False)
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class MemberPlacementMaster(Base):
    """
    部材配置マスタ
    部材を通り芯基準で配置する情報を管理
    """
    __tablename__ = "member_placement_master"

    id = Column(Integer, primary_key=True, index=True)
    drawing_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 部材識別
    member_id = Column(String(100), nullable=False, comment="部材固有ID（C1, B1等）")
    member_type = Column(String(50), nullable=False, comment="column, beam, wall, slab")
    member_name = Column(String(200), nullable=True, comment="部材名称")
    
    # 通り芯基準の配置
    grid_x = Column(String(50), nullable=True, comment="X方向通り芯名")
    grid_y = Column(String(50), nullable=True, comment="Y方向通り芯名")
    offset_x_mm = Column(Float, nullable=False, default=0, comment="通り芯からのX方向オフセット")
    offset_y_mm = Column(Float, nullable=False, default=0, comment="通り芯からのY方向オフセット")
    
    # 接続先（梁・壁用）
    start_grid_x = Column(String(50), nullable=True, comment="始点X通り芯")
    start_grid_y = Column(String(50), nullable=True, comment="始点Y通り芯")
    end_grid_x = Column(String(50), nullable=True, comment="終点X通り芯")
    end_grid_y = Column(String(50), nullable=True, comment="終点Y通り芯")
    
    # 寸法
    width_mm = Column(Float, nullable=True, comment="幅")
    depth_mm = Column(Float, nullable=True, comment="奥行")
    height_mm = Column(Float, nullable=True, comment="高さ")
    
    # 階層・位置
    floor = Column(String(50), nullable=True, comment="階層（1F, 2F等）")
    z_offset_mm = Column(Float, nullable=False, default=0, comment="床からのZ方向オフセット")
    
    # 3D座標（計算値キャッシュ）
    calculated_x_m = Column(Float, nullable=True, comment="計算された3D X座標(m)")
    calculated_y_m = Column(Float, nullable=True, comment="計算された3D Y座標(m)")
    calculated_z_m = Column(Float, nullable=True, comment="計算された3D Z座標(m)")
    
    # 検証情報
    detected_by_ai = Column(Boolean, nullable=False, default=False)
    ai_confidence = Column(Float, nullable=True)
    verified_by_user = Column(Boolean, nullable=False, default=False)
    validation_status = Column(String(50), nullable=True, comment="valid, warning, error")
    validation_message = Column(String(500), nullable=True)
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# ============================================================
# 図面間統合マスタテーブル
# ============================================================

class MemberMaster(Base):
    """
    部材マスタ
    部材符号（C1, G1等）と仕様（寸法・配筋・コンクリート強度）を管理
    
    積算士のワークフロー:
    1. 符号認識 → 2. 形状定義 → 3. 配置検出 → 4. 数量集計
    
    このテーブルは「符号→形状定義」を担当
    """
    __tablename__ = "member_master"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 部材符号と種別
    member_code = Column(String(50), nullable=False, index=True, comment="部材符号（C1, G1, W1, S1等）")
    member_type = Column(String(50), nullable=False, index=True, comment="column, beam, wall, slab")
    member_name = Column(String(200), nullable=True, comment="部材名称（フル表記）")
    
    # 階層紐づけ（階ごとに仕様が異なる場合に対応）
    floor_id = Column(Integer, ForeignKey("floor_master.id"), nullable=True, index=True)
    floor_name = Column(String(50), nullable=True, comment="対象階（1F, 2F等、NULLは全階共通）")
    
    # ============================================================
    # 寸法情報（部材種別により使用フィールドが異なる）
    # ============================================================
    # 柱: width_mm, depth_mm, height_mm
    # 梁: width_mm, depth_mm(=height), length_mm(自動計算)
    # 壁: thickness_mm, height_mm, length_mm(自動計算)
    # スラブ: thickness_mm
    width_mm = Column(Float, nullable=True, comment="幅（柱・梁）")
    depth_mm = Column(Float, nullable=True, comment="奥行/成（柱・梁）")
    height_mm = Column(Float, nullable=True, comment="高さ（柱・壁）")
    thickness_mm = Column(Float, nullable=True, comment="厚さ（壁・スラブ）")
    
    # ============================================================
    # コンクリート仕様
    # ============================================================
    concrete_fc = Column(Integer, nullable=True, comment="コンクリート設計基準強度 Fc（N/mm²）")
    concrete_slump = Column(Integer, nullable=True, comment="スランプ値（cm）")
    concrete_type = Column(String(50), nullable=True, comment="コンクリート種別（普通, 高強度等）")
    
    # ============================================================
    # 鉄筋仕様（JSON形式で柔軟に格納）
    # ============================================================
    rebar_spec = Column(JSONB, nullable=True, comment="""
        鉄筋仕様（例）:
        {
            "main_rebar": {"diameter": "D25", "count": 8, "material": "SD345"},
            "hoop": {"diameter": "D10", "pitch_mm": 100, "material": "SD295A"},
            "stirrup": {...}
        }
    """)
    
    # ============================================================
    # 追加属性（将来の拡張用）
    # ============================================================
    specifications = Column(JSONB, nullable=True, comment="追加仕様（耐火被覆、仕上げ等）")
    
    # 検出・検証情報
    source_drawing_id = Column(UUID(as_uuid=True), nullable=True, comment="情報元の図面ID（リスト図等）")
    source_page = Column(Integer, nullable=True, comment="情報元のページ番号")
    detected_by_ai = Column(Boolean, nullable=False, default=False)
    ai_confidence = Column(Float, nullable=True, comment="AI検出の信頼度")
    verified_by_user = Column(Boolean, nullable=False, default=False)
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # リレーション
    floor = relationship("FloorMaster", backref="member_masters", foreign_keys=[floor_id])

class FloorMaster(Base):
    """
    階層マスタ
    各階のFL（床レベル）・階高・スラブ厚を管理
    3D表示で全階層を正確に配置するために使用
    """
    __tablename__ = "floor_master"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 階層情報
    floor_name = Column(String(50), nullable=False, comment="階名（1F, 2F, RF等）")
    floor_code = Column(String(20), nullable=True, comment="階コード（01, 02等）")
    order_index = Column(Integer, nullable=False, default=0, comment="並び順（下から上）")
    
    # レベル情報 (mm単位)
    floor_level_mm = Column(Float, nullable=False, default=0, comment="FL（床レベル）基準からの高さ")
    floor_height_mm = Column(Float, nullable=False, default=3000, comment="階高（この階の天井までの高さ）")
    slab_thickness_mm = Column(Float, nullable=False, default=150, comment="スラブ厚")
    
    # 構造体高さ
    column_height_mm = Column(Float, nullable=True, comment="この階の柱高さ")
    beam_depth_mm = Column(Float, nullable=True, comment="この階の標準梁成")
    
    # 参照図面
    source_drawing_id = Column(UUID(as_uuid=True), nullable=True, comment="情報元の図面ID")
    
    # 検証情報
    verified_by_user = Column(Boolean, nullable=False, default=False)
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class DrawingReference(Base):
    """
    図面参照テーブル
    部材がどの図面から情報を取得したかを追跡
    複数図面から同じ部材の情報を取得した場合の矛盾検出に使用
    """
    __tablename__ = "drawing_reference"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 部材識別
    member_id = Column(Integer, nullable=False, comment="部材のID")
    member_type = Column(String(50), nullable=False, comment="column, beam, wall, slab")
    member_name = Column(String(200), nullable=True, comment="部材名称")
    
    # 参照図面
    drawing_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    drawing_type = Column(String(50), nullable=False, comment="structural, design, section, plan")
    drawing_page = Column(Integer, nullable=True, comment="ページ番号")
    
    # 抽出した値
    extracted_data = Column(JSONB, nullable=True, comment="図面から抽出した値")
    extraction_method = Column(String(50), nullable=True, comment="ai, manual, ocr")
    confidence = Column(Float, nullable=True, comment="抽出信頼度")
    
    # 矛盾検出用
    is_primary = Column(Boolean, nullable=False, default=True, comment="この図面が主情報源か")
    conflict_detected = Column(Boolean, nullable=False, default=False, comment="他図面と矛盾あり")
    conflict_details = Column(JSONB, nullable=True, comment="矛盾の詳細")
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SpatialSlabStep(Base):
    """
    スラブの段差（下げ・増打ち）を管理するモデル。
    親スラブ(SpatialSlab)の領域内にある部分的な高さ変更を表す。
    """
    __tablename__ = "spatial_slab_steps"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 親スラブとのリレーション
    parent_slab_id = Column(Integer, ForeignKey("spatial_slabs.id"), nullable=False, index=True)
    
    # ジオメトリ（段差の範囲）
    geometry = Column(
        Geometry(geometry_type='POLYGON', srid=4326, spatial_index=True),
        nullable=False
    )
    
    # 段差情報
    step_type = Column(String(20), nullable=False, comment="depression(下げ) or raise(増打ち)")
    vertical_offset_mm = Column(Float, nullable=False, comment="親スラブFLからのオフセット(mm)。下げならマイナス")
    
    # 積算用データ
    perimeter_length_mm = Column(Float, nullable=True, comment="段差の全周長")
    contact_length_mm = Column(Float, nullable=True, comment="他部材（柱・壁・梁）と接している長さ（型枠不要部分）")
    effective_perimeter_length_mm = Column(Float, nullable=True, comment="有効周長（型枠が必要な長さ）")
    side_formwork_area_sqm = Column(Float, nullable=True, comment="立上がり型枠面積 (有効周長 * 深さ)")
    
    # メタデータ
    description = Column(String, nullable=True, comment="備考（例: UB部分、玄関框等）")
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # リレーション定義
    parent_slab = relationship("SpatialSlab", backref="steps")


class SpatialStair(Base):
    """
    階段の空間データモデル
    階段は複数階にまたがる部材のため、start_floor/end_floorで範囲を定義
    """
    __tablename__ = "spatial_stairs"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 部材マスター参照
    member_master_id = Column(Integer, ForeignKey("member_master.id"), nullable=True, index=True)
    
    # 幾何学データ（平面図上の階段範囲）
    geometry = Column(
        Geometry(geometry_type='POLYGON', srid=4326, spatial_index=True),
        nullable=False
    )
    
    # 属性データ
    stair_type_name = Column(String(100), nullable=True, comment="階段種別（直階段、折返し等）")
    width_mm = Column(Float, nullable=False, comment="階段幅")
    riser_mm = Column(Float, nullable=True, default=200, comment="蹴上げ高さ")
    tread_mm = Column(Float, nullable=True, default=250, comment="踏面奥行")
    number_of_steps = Column(Integer, nullable=True, comment="段数")
    total_rise_mm = Column(Float, nullable=True, comment="総高さ（蹴上げ×段数）")
    
    # レイヤー管理
    layer = Column(String, nullable=False, default='L5_STAIR', index=True, comment="レイヤー種別")
    status = Column(String, nullable=False, default='confirmed', index=True)
    confidence = Column(Float, nullable=True)
    edited_by_user = Column(Boolean, nullable=False, default=False)
    original_ai_data = Column(JSONB, nullable=True)
    
    # 積算データ
    gross_volume_m3 = Column(Float, nullable=True, comment="コンクリート体積")
    formwork_area_sqm = Column(Float, nullable=True, comment="型枠面積（側面+底面）")
    
    # 階層・配置情報（3D表示用）
    start_floor = Column(String(50), nullable=True, comment="開始階（1F等）")
    end_floor = Column(String(50), nullable=True, comment="終了階（2F等）")
    floor_level_mm = Column(Float, nullable=True, comment="開始階のFL(mm)")
    z_offset_mm = Column(Float, nullable=True, default=0, comment="FLからのオフセット")
    height_mm = Column(Float, nullable=True, comment="階段全体の高さ（階高相当）")
    
    # 通り芯配置
    grid_x = Column(String(50), nullable=True)
    grid_y = Column(String(50), nullable=True)
    
    # 部材識別
    member_name = Column(String(100), nullable=True, comment="部材名（ST1等）")
    
    # 図面参照
    source_drawing_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    source_page = Column(Integer, nullable=True)
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # リレーション
    member_master = relationship("MemberMaster")


class SpatialFoundation(Base):
    """
    基礎の空間データモデル
    地中梁・フーチング・べた基礎等を管理
    """
    __tablename__ = "spatial_foundations"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 部材マスター参照
    member_master_id = Column(Integer, ForeignKey("member_master.id"), nullable=True, index=True)
    
    # 幾何学データ
    geometry = Column(
        Geometry(geometry_type='POLYGON', srid=4326, spatial_index=True),
        nullable=False
    )
    
    # 属性データ
    foundation_type = Column(String(50), nullable=False, comment="foundation_beam, footing, mat等")
    foundation_type_name = Column(String(100), nullable=True, comment="基礎種別名（FG1, F1等）")
    width_mm = Column(Float, nullable=True, comment="幅")
    depth_mm = Column(Float, nullable=True, comment="成（高さ）")
    length_mm = Column(Float, nullable=True, comment="長さ（地中梁）")
    thickness_mm = Column(Float, nullable=True, comment="厚さ（べた基礎）")
    
    # レイヤー管理
    layer = Column(String, nullable=False, default='L0_FOUNDATION', index=True, comment="レイヤー種別")
    status = Column(String, nullable=False, default='confirmed', index=True)
    confidence = Column(Float, nullable=True)
    edited_by_user = Column(Boolean, nullable=False, default=False)
    original_ai_data = Column(JSONB, nullable=True)
    
    # 積算データ
    gross_volume_m3 = Column(Float, nullable=True)
    net_volume_m3 = Column(Float, nullable=True)
    formwork_area_sqm = Column(Float, nullable=True)
    
    # 階層・配置情報（基礎は通常GL以下）
    floor = Column(String(50), nullable=True, default='GL', comment="階層（GL, B1F等）")
    floor_level_mm = Column(Float, nullable=True, comment="FL(mm) - 通常マイナス値")
    z_offset_mm = Column(Float, nullable=True, default=0)
    height_mm = Column(Float, nullable=True, comment="基礎高さ")
    
    # 通り芯配置
    start_grid_x = Column(String(50), nullable=True)
    start_grid_y = Column(String(50), nullable=True)
    end_grid_x = Column(String(50), nullable=True)
    end_grid_y = Column(String(50), nullable=True)
    
    # 部材識別
    member_name = Column(String(100), nullable=True)
    
    # 図面参照
    source_drawing_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    source_page = Column(Integer, nullable=True)
    
    # タイムスタンプ
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # リレーション
    member_master = relationship("MemberMaster")
