from sqlalchemy.orm import Session

def seed_complete_formwork_materials(db: Session):
    """
    World-Class Formwork Material Seeding
    Register ALL necessary formwork data (Japanese Standard).
    """
    from src.db.models import Material
    
    # Check if we already have data to avoid duplicates (naive check)
    if db.query(Material).count() > 20: 
        return
        
    materials_data = [
        # --- 1. Panels (Plywood + Frame) ---
        {"name": "塗装パネル 600x1800", "category": "Panel", "unit": "枚", "unit_price": 2500, "specification": "標準パネル 2x6"},
        {"name": "塗装パネル 600x1500", "category": "Panel", "unit": "枚", "unit_price": 2300, "specification": "標準パネル"},
        {"name": "塗装パネル 600x1200", "category": "Panel", "unit": "枚", "unit_price": 2100, "specification": "標準パネル"},
        {"name": "塗装パネル 600x900",  "category": "Panel", "unit": "枚", "unit_price": 1800, "specification": "標準パネル"},
        # Narrow
        {"name": "塗装パネル 300x1800", "category": "Panel", "unit": "枚", "unit_price": 1800, "specification": "調整パネル 1x6"},
        {"name": "塗装パネル 300x1500", "category": "Panel", "unit": "枚", "unit_price": 1600, "specification": "調整パネル"},
        {"name": "塗装パネル 300x1200", "category": "Panel", "unit": "枚", "unit_price": 1400, "specification": "調整パネル"},
        
        # --- 2. Corners ---
        {"name": "入隅 100x100x1800", "category": "Corner", "unit": "本", "unit_price": 1500},
        {"name": "入隅 100x100x1500", "category": "Corner", "unit": "本", "unit_price": 1300},
        {"name": "出隅 50x50x1800", "category": "Corner", "unit": "本", "unit_price": 1200},
        
        # --- 3. Plywood (Raw) ---
        {"name": "塗装合板 12mm 3x6", "category": "Plywood", "unit": "枚", "unit_price": 1600, "specification": "スラブ・カット用"},
        {"name": "普通合板 12mm 3x6", "category": "Plywood", "unit": "枚", "unit_price": 1200, "specification": "捨て型枠用"},
        
        # --- 4. Timber (Lumber) ---
        {"name": "桟木 27x60x4000", "category": "Timber", "unit": "本", "unit_price": 350, "specification": "縦桟・根太"},
        {"name": "バタ角 60x60x4000", "category": "Timber", "unit": "本", "unit_price": 800, "specification": "大引"},
        
        # --- 5. Pipes & Supports ---
        {"name": "単管パイプ 4m", "category": "Pipe", "unit": "本", "unit_price": 1500},
        {"name": "単管パイプ 2m", "category": "Pipe", "unit": "本", "unit_price": 800},
        {"name": "パイプサポート V2", "category": "Support", "unit": "本", "unit_price": 2500, "specification": "H=1500-2700"},
        {"name": "パイプサポート V4", "category": "Support", "unit": "本", "unit_price": 3000, "specification": "H=2500-3800"},
        
        # --- 6. Hardware (Consumables/Reuse) ---
        {"name": "フォームタイ (標準)", "category": "Hardware", "unit": "本", "unit_price": 80, "specification": "埋め込み・回収"},
        {"name": "セパレーター B型 180mm", "category": "Hardware", "unit": "本", "unit_price": 45, "specification": "W180壁用"},
        {"name": "セパレーター B型 150mm", "category": "Hardware", "unit": "本", "unit_price": 40, "specification": "W150壁用"},
        {"name": "Pコン (プラスチックコーン)", "category": "Consumable", "unit": "個", "unit_price": 15},
        {"name": "フラットリブ座金 (バタ毒)", "category": "Hardware", "unit": "個", "unit_price": 120},
        
        # --- 7. Clamps ---
        {"name": "クランプ (直交)", "category": "Clamp", "unit": "個", "unit_price": 250},
        {"name": "クランプ (自在)", "category": "Clamp", "unit": "個", "unit_price": 250},
        
        # --- 8. Consumables ---
        {"name": "釘 N45 (箱)", "category": "Consumable", "unit": "箱", "unit_price": 3000},
        {"name": "剥離剤 (18L缶)", "category": "Consumable", "unit": "缶", "unit_price": 8000}
    ]
    
    for item in materials_data:
        # Check duplicate by name
        exists = db.query(Material).filter(Material.name == item["name"]).first()
        if not exists:
            # Create
            m = Material(**item)
            m.stock_quantity = 100 # Default some stock for demo
            db.add(m)
            
    db.commit()
