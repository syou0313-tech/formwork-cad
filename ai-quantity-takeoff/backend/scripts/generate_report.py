
import json
import os
import sys

def generate_report():
    input_path = os.path.join(os.path.dirname(__file__), 'db_dump.json')
    output_path = os.path.join(os.path.dirname(__file__), '../../../../.gemini/antigravity/brain/01c4f8c9-2d1e-4951-9c32-e6cd69952bcf/database_report.md')
    
    with open(input_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    lines = []
    lines.append("# データベース登録状況レポート")
    lines.append(f"作成日時: {data.get('generated_at', 'Now')}")
    lines.append("")

    # 1. Master Data Summary
    masters = data.get('member_masters', [])
    lines.append("## 1. 部材マスター (Member Master)")
    lines.append(f"**登録数: {len(masters)} 件**")
    lines.append("")
    lines.append("| ID | 部材名 (Name) | タイプ | 寸法 (W x D x H) |")
    lines.append("|---|---|---|---|")
    for m in masters:
        dims = []
        if m.get('width'): dims.append(f"W{m['width']}")
        if m.get('depth'): dims.append(f"D{m['depth']}")
        if m.get('height'): dims.append(f"H{m['height']}")
        if m.get('thickness'): dims.append(f"t{m['thickness']}")
        dim_str = " x ".join(dims)
        m_name = m.get('name') or m.get('member_name') or m.get('symbol') or "Unknown"
        lines.append(f"| {m['id']} | **{m_name}** | {m.get('member_type', '-')} | {dim_str} |")
    
    lines.append("")

    # 2. Spatial Data Detail
    lines.append("## 2. 空間モデル (Spatial Models)")
    
    # Helper for table
    def add_section(title, items, type_label):
        lines.append(f"### {title} ({len(items)} 件)")
        if not items:
            lines.append("データの登録はありません。")
            lines.append("")
            return

        lines.append("| ID | 階 (Floor) | 符号 (Name) | マスター連携 | 寸法・幾何情報 |")
        lines.append("|---|---|---|---|---|")
        
        for item in items:
            # Check Master Link
            master_id = item.get('member_master_id')
            master_status = "✅ 連携済" if master_id else "⚠️ 未連携"
            if master_id:
                # Find master name
                found = next((m for m in masters if m['id'] == master_id), None)
                if found:
                    master_status += f" ({found['name']})"
            
            # Dimensions
            dims = []
            if item.get('width_mm'): dims.append(f"W={item['width_mm']}")
            if item.get('depth_mm'): dims.append(f"D={item['depth_mm']}")
            if item.get('height_mm'): dims.append(f"H={item['height_mm']}")
            if item.get('thickness_mm'): dims.append(f"t={item['thickness_mm']}")
            
            # Name
            name = item.get('member_name') or item.get('column_type_name') or item.get('beam_type_name') or item.get('wall_type_name') or item.get('slab_type_name') or "Unknown"
            
            floor = item.get('floor', '-')
            
            lines.append(f"| {item['id']} | {floor} | **{name}** | {master_status} | {', '.join(dims)} |")
        lines.append("")

    add_section("柱 (Columns)", data.get('spatial_columns', []), "Column")
    add_section("梁 (Beams)", data.get('spatial_beams', []), "Beam")
    add_section("壁 (Walls)", data.get('spatial_walls', []), "Wall")
    add_section("スラブ (Slabs)", data.get('spatial_slabs', []), "Slab")

    # Write to file
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write("\n".join(lines))
    
    print(f"Report generated at: {output_path}")

if __name__ == "__main__":
    generate_report()
