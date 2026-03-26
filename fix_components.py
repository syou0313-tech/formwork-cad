
import os

FILE = "frontend/js/components.js"

REPLACEMENTS = [
    # Syntax Fix: Split comment and function
    ("projectCard(project) {", "\n    projectCard(project) {"),
    
    # Text Fixes (Mojibake to JP)
    ("蝣ｴ謇€譛ｪ險ｭ螳・", "場所未設定"),
    ("諡・ｽ楢€・悴險ｭ螳・", "担当者未設定"),
    ("蜑企勁", "削除"),
    ("髢句ｧ区律", "開始日"),
    ("邨ゆｺ・律", "終了日"),
    ("譛ｪ險ｭ螳・", "未設定"),
    ("譁ｰ隕上・繝ｭ繧ｸ繧ｧ繧ｯ繝・", "新規プロジェクト"),
    ("繝励Ο繧ｸ繧ｧ繧ｯ繝育ｷｨ髮・", "プロジェクト編集"),
    ("繝励Ο繧ｸ繧ｧ繧ｯ繝亥錐", "プロジェクト名"),
    ("鬘ｧ螳｢蜷・", "顧客名"),
    ("菫晏ｭ・", "保存"),
    ("謇€", "所"), # Partial fix if split
    ("遨咲ｮ怜玄蛻・", "積算区分"),
    ("い繧､繝・Β", "アイテム"),
]

def fix():
    with open(FILE, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # 1. Fix line 84 specifically if it contains // and projectCard
    lines = content.split('\n')
    new_lines = []
    for line in lines:
        if "projectCard(project) {" in line and "//" in line:
            # Check if commented out
            print(f"Fixing line: {line.strip()}")
            parts = line.split("projectCard(project) {")
            # preserve comment, adding newline
            new_lines.append(parts[0]) 
            new_lines.append("    projectCard(project) {" + parts[1])
        else:
            new_lines.append(line)
    
    content = '\n'.join(new_lines)

    # 2. Text Replacements
    for bad, good in REPLACEMENTS:
        if bad in content:
            print(f"Replacing {bad} -> {good}")
            content = content.replace(bad, good)
            
    with open(FILE, 'w', encoding='utf-8') as f:
        f.write(content)
    print("Fixed components.js")

if __name__ == "__main__":
    fix()
