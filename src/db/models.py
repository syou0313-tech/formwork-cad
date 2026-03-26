"""
データベースモデル定義

SQLAlchemyのORMモデルを定義
"""
from sqlalchemy import Column, Integer, String, Text, Date, DateTime, Numeric, Boolean, ForeignKey, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from src.db.database import Base


class Project(Base):
    """プロジェクト(工事案件)モデル"""
    __tablename__ = "projects"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(200), nullable=False, index=True)
    client_name = Column(String(200), nullable=True)
    location = Column(String(300), nullable=True)
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    manager = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # アフィン変換関連（Phase 2）
    affine_matrix = Column(JSON, nullable=True)  # アフィン変換行列 [[a,b,tx], [c,d,ty]]
    calibration_residuals = Column(Numeric(15, 6), nullable=True)  # キャリブレーション残差（mm）
    calibration_rmse = Column(Numeric(15, 6), nullable=True)  # キャリブレーションRMSE（mm）
    calibration_points = Column(JSON, nullable=True)  # キャリブレーション制御点
    
    # リレーション
    estimations = relationship("Estimation", back_populates="project", cascade="all, delete-orphan")
    files = relationship("ProjectFile", back_populates="project", cascade="all, delete-orphan")


class ProjectFile(Base):
    """プロジェクト添付ファイルモデル"""
    __tablename__ = "project_files"
    
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    filename = Column(String(255), nullable=False)
    original_filename = Column(String(255), nullable=False)
    file_path = Column(String(500), nullable=False)
    file_type = Column(String(50), nullable=False)  # pdf, image, etc.
    file_size = Column(Integer, nullable=False)  # bytes
    extracted_text = Column(Text, nullable=True)  # PDFから抽出したテキスト
    category = Column(String(50), nullable=True)  # 意匠図, 構造図, その他
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # リレーション
    project = relationship("Project", back_populates="files")


class Estimation(Base):
    """積算データモデル"""
    __tablename__ = "estimations"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    total_amount = Column(Numeric(15, 2), default=0.00)
    material_cost = Column(Numeric(15, 2), default=0.00)
    labor_cost = Column(Numeric(15, 2), default=0.00)
    overhead_cost = Column(Numeric(15, 2), default=0.00)
    tax_amount = Column(Numeric(15, 2), default=0.00)
    tax_rate = Column(Numeric(5, 2), default=10.00)
    status = Column(String(20), default="draft", nullable=False, index=True)  # draft/confirmed/completed
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # リレーション
    project = relationship("Project", back_populates="estimations")
    items = relationship("EstimationItem", back_populates="estimation", cascade="all, delete-orphan")


class EstimationItem(Base):
    """積算明細モデル"""
    __tablename__ = "estimation_items"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    estimation_id = Column(Integer, ForeignKey("estimations.id", ondelete="CASCADE"), nullable=False, index=True)
    item_type = Column(String(20), nullable=False, index=True)  # material/labor/overhead
    name = Column(String(200), nullable=False)
    quantity = Column(Numeric(10, 2), default=0.00, nullable=False)
    unit = Column(String(20), nullable=True)
    unit_price = Column(Numeric(10, 2), default=0.00, nullable=False)
    amount = Column(Numeric(15, 2), default=0.00, nullable=False)
    material_id = Column(Integer, ForeignKey("materials.id", ondelete="SET NULL"), nullable=True)
    labor_type_id = Column(Integer, ForeignKey("labor_types.id", ondelete="SET NULL"), nullable=True)
    remarks = Column(Text, nullable=True)
    
    # 型枠工事専用フィールド
    formwork_type_id = Column(Integer, ForeignKey("formwork_types.id", ondelete="SET NULL"), nullable=True)
    dimensions = Column(JSON, nullable=True)  # 寸法データ {width, height, length, count, etc.}
    area = Column(Numeric(10, 2), nullable=True)  # 計算された面積(m²)
    labor_productivity_id = Column(Integer, ForeignKey("labor_productivities.id", ondelete="SET NULL"), nullable=True)
    calculated_labor_hours = Column(Numeric(10, 2), nullable=True)  # 計算された人工数
    
    # コンクリート数量専用フィールド
    concrete_type_id = Column(Integer, ForeignKey("concrete_types.id", ondelete="SET NULL"), nullable=True)
    thickness = Column(Numeric(10, 2), nullable=True)  # 厚さ (mm)
    volume = Column(Numeric(10, 3), nullable=True)  # 体積 (m³)
    concrete_quantity = Column(Numeric(10, 3), nullable=True)  # コンクリート数量 (m³、ロス率適用後)
    
    # 在庫引き当て情報 (Phase 18)
    stock_allocated = Column(Numeric(10, 2), default=0.00) # 在庫充当数
    purchase_required = Column(Numeric(10, 2), default=0.00) # 購入必要数 (quantity - stock_allocated)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # リレーション
    estimation = relationship("Estimation", back_populates="items")
    material = relationship("Material", back_populates="estimation_items")
    labor_type = relationship("LaborType")
    formwork_type = relationship("FormworkType")
    labor_productivity = relationship("LaborProductivity")
    concrete_type = relationship("ConcreteType")


class Material(Base):
    """材料マスタモデル (プロ仕様拡張版)"""
    __tablename__ = "materials"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(200), nullable=False)
    category = Column(String(50), nullable=False, index=True)
    specification = Column(String(200), nullable=True)
    unit = Column(String(20), nullable=False)
    unit_price = Column(Numeric(10, 2), default=0.00, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    
    # 型枠工事専用フィールド
    reuse_count = Column(Integer, default=1, nullable=False)  # 転用回数
    actual_unit_price = Column(Numeric(10, 2), nullable=True)  # 実質単価(単価÷転用回数)
    stock_quantity = Column(Numeric(10, 2), default=0.00, nullable=False)  # 在庫数 (Phase 17)
    
    # プロ仕様拡張フィールド (全てnullable=Trueで既存データ保護)
    loss_rate = Column(Numeric(5, 2), nullable=True)  # ロス率 (%)
    rental_purchase_type = Column(String(20), nullable=True)  # レンタル/購入区分
    min_order_unit = Column(Numeric(10, 2), nullable=True)  # 最小発注単位
    supplier_name = Column(String(200), nullable=True)  # 仕入先名
    supplier_code = Column(String(50), nullable=True)  # 仕入先コード
    weight_kg = Column(Numeric(10, 2), nullable=True)  # 重量 (kg)
    standard_productivity = Column(Numeric(10, 4), nullable=True)  # 標準歩掛 (人工/単位)
    price_update_date = Column(DateTime(timezone=True), nullable=True)  # 単価更新日
    regional_price_diff = Column(JSON, nullable=True)  # 地域別価格差 {"tokyo": 1.2, "osaka": 1.0}
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # リレーション
    reuse_history = relationship("MaterialReuseHistory", back_populates="material", cascade="all, delete-orphan")
    estimation_items = relationship("EstimationItem", back_populates="material")


class LaborType(Base):
    """労務種別マスタモデル (プロ仕様拡張版)"""
    __tablename__ = "labor_types"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    daily_wage = Column(Numeric(10, 2), default=0.00, nullable=False)
    skill_level = Column(String(20), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    
    # プロ仕様拡張フィールド (全てnullable=Trueで既存データ保護)
    hourly_wage = Column(Numeric(10, 2), nullable=True)  # 時間単価
    social_insurance_rate = Column(Numeric(5, 2), nullable=True)  # 社会保険料率 (%)
    allowance_amount = Column(Numeric(10, 2), nullable=True)  # 諸手当
    qualification = Column(String(200), nullable=True)  # 資格
    grade = Column(Integer, nullable=True)  # 等級 (1-5)
    employment_type = Column(String(20), nullable=True)  # 雇用形態 (常用/応援)
    regional_wage = Column(JSON, nullable=True)  # 地域別賃金 {"tokyo": 28000, "osaka": 25000}
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class FormworkType(Base):
    """型枠部位タイプマスタモデル"""
    __tablename__ = "formwork_types"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(100), nullable=False)  # 壁、柱、梁、スラブ、階段
    code = Column(String(20), nullable=False, unique=True, index=True)  # wall, column, beam, slab, stairs
    calculation_formula = Column(Text, nullable=True)  # 計算式のテンプレート
    required_dimensions = Column(JSON, nullable=True)  # 必要な寸法項目 ["width", "height", "length", "count"]
    description = Column(Text, nullable=True)
    unit = Column(String(20), default="m2", nullable=False)  # 単位
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # リレーション
    compositions = relationship("FormworkComposition", back_populates="formwork_type", cascade="all, delete-orphan")


class LaborProductivity(Base):
    """歩掛マスタモデル (プロ仕様拡張版)"""
    __tablename__ = "labor_productivities"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    formwork_type_id = Column(Integer, ForeignKey("formwork_types.id", ondelete="CASCADE"), nullable=False)
    labor_type_id = Column(Integer, ForeignKey("labor_types.id", ondelete="CASCADE"), nullable=False)
    productivity = Column(Numeric(10, 4), default=0.00, nullable=False)  # 歩掛(人工/m²)
    unit = Column(String(20), default="m²", nullable=False)  # 単位
    source = Column(String(100), nullable=True)  # データソース(PDF名、標準値等)
    remarks = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    
    # プロ仕様拡張フィールド (全てnullable=Trueで既存データ保護)
    base_productivity = Column(Numeric(10, 4), nullable=True)  # 基準歩掛
    height_factor = Column(Numeric(5, 2), default=1.0, nullable=True)  # 高所補正係数
    narrow_space_factor = Column(Numeric(5, 2), default=1.0, nullable=True)  # 狭小補正係数
    winter_factor = Column(Numeric(5, 2), default=1.0, nullable=True)  # 冬季補正係数
    min_productivity = Column(Numeric(10, 4), nullable=True)  # 最小値
    max_productivity = Column(Numeric(10, 4), nullable=True)  # 最大値
    work_detail = Column(String(50), nullable=True)  # 作業内容 (加工/組立/解体)
    machine_required = Column(Boolean, default=False, nullable=True)  # 機械使用有無
    actual_performance = Column(JSON, nullable=True)  # 実績データ
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # リレーション
    formwork_type = relationship("FormworkType")
    labor_type = relationship("LaborType")


class ConcreteType(Base):
    """コンクリート種別マスタモデル (プロ仕様拡張版)"""
    __tablename__ = "concrete_types"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    name = Column(String(100), nullable=False)  # 名称 (普通コンクリート等)
    strength_grade = Column(String(20), nullable=False, index=True)  # 呼び強度 (18N, 21N, 24N, 27N等)
    slump = Column(String(20), nullable=True)  # スランプ (8cm, 12cm, 15cm, 18cm等)
    max_aggregate_size = Column(Integer, nullable=True)  # 粗骨材最大寸法 (mm)
    unit_price = Column(Numeric(10, 2), default=0.00, nullable=False)  # 単価 (円/m³)
    unit = Column(String(20), default="m³", nullable=False)  # 単位
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    
    # プロ仕様拡張フィールド (全てnullable=Trueで既存データ保護)
    cement_type = Column(String(50), nullable=True)  # セメント種類 (普通/早強/高炉)
    admixture = Column(String(200), nullable=True)  # 混和剤 (AE剤/減水剤等)
    transport_distance_km = Column(Numeric(10, 2), nullable=True)  # 運搬距離 (km)
    min_order_volume = Column(Numeric(10, 2), default=0.5, nullable=True)  # 最小発注量 (m³)
    curing_days = Column(Integer, nullable=True)  # 養生日数
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class MaterialReuseHistory(Base):
    """材料転用履歴モデル"""
    __tablename__ = "material_reuse_history"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    material_id = Column(Integer, ForeignKey("materials.id", ondelete="CASCADE"), nullable=False)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    estimation_id = Column(Integer, ForeignKey("estimations.id", ondelete="CASCADE"), nullable=True)
    quantity = Column(Numeric(10, 2), default=0.00, nullable=False)  # 使用数量
    reuse_number = Column(Integer, default=1, nullable=False)  # 何回目の転用か
    condition = Column(String(50), nullable=True)  # 状態(良好、普通、劣化)
    can_reuse = Column(Boolean, default=True, nullable=False)  # 次回転用可能か
    remarks = Column(Text, nullable=True)
    used_date = Column(Date, nullable=True)  # 使用日
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    
    # リレーション
    material = relationship("Material", back_populates="reuse_history")
    project = relationship("Project")
    estimation = relationship("Estimation")


class FormworkComposition(Base):
    """型枠構成マスタ: 部位ごとの必要材料定義（単価分析表）"""
    __tablename__ = "formwork_compositions"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    formwork_type_id = Column(Integer, ForeignKey("formwork_types.id", ondelete="CASCADE"), nullable=False)
    material_id = Column(Integer, ForeignKey("materials.id", ondelete="CASCADE"), nullable=False)
    
    quantity_factor = Column(Numeric(10, 4), nullable=False) # 1m2あたりの必要数量
    loss_rate = Column(Numeric(5, 2), default=0.0) # ロス率(%)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # リレーション
    formwork_type = relationship("FormworkType", back_populates="compositions")
    material = relationship("Material")

    @property
    def material_name(self):
        return self.material.name if self.material else None

# 既存のFormworkTypeにリレーションを追加
# 注意: ここで直接追加するより、FormworkTypeクラス定義内に追加するのが望ましいが
# 順序依存があるため、後から追加するか、クラス定義を修正する。
# ここではFormworkTypeクラス定義を修正するために、一度ファイルを読み直す必要があるが
# replace_file_contentでFormworkTypeも修正する。
