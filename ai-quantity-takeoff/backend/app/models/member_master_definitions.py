
class MemberMaster(Base):
    """
    部材マスターモデル
    符号（Symbol）と仕様（Specifications）のマッピングを管理
    """
    __tablename__ = "member_master"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    
    # 基本情報
    member_code = Column(String(50), nullable=False, index=True, comment="部材符号（C1, G1等）")
    member_type = Column(String(50), nullable=False, comment="column, beam, wall, slab")
    member_name = Column(String(200), nullable=True)
    
    # 階層
    floor_id = Column(Integer, nullable=True)
    floor_name = Column(String(50), nullable=True)
    
    # 寸法
    width_mm = Column(Float, nullable=True)
    depth_mm = Column(Float, nullable=True)
    height_mm = Column(Float, nullable=True)
    thickness_mm = Column(Float, nullable=True)
    
    # 材料
    concrete_fc = Column(Integer, nullable=True)
    concrete_slump = Column(Integer, nullable=True)
    concrete_type = Column(String(50), nullable=True)
    
    # 鉄筋（JSONBで格納）
    rebar_spec = Column(JSONB, nullable=True)
    specifications = Column(JSONB, nullable=True)
    
    # 検出元
    source_drawing_id = Column(UUID(as_uuid=True), nullable=True)
    source_page = Column(Integer, nullable=True)
    detected_by_ai = Column(Boolean, default=False)
    ai_confidence = Column(Float, nullable=True)
    verified_by_user = Column(Boolean, default=False)
    
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

