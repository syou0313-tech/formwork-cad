
import os

FILE = "frontend/js/components.js"

def fix():
    with open(FILE, 'r', encoding='utf-8') as f:
        content = f.read()

    # Replacements for broken quotes
    # Pattern: '...未設定}  --> '...未設定'}
    
    # 1. Location
    content = content.replace("'蝣ｴ謇€未設定}", "'場所未設定'}")
    # 2. Manager
    content = content.replace("'諡・ｽ楢€・悴險ｭ螳・}", "'担当者未設定'}")
    # 3. Start Date
    content = content.replace("'開始日未設定}", "'開始日未設定'}")
    # 4. End Date (with mojibake separator)
    content = content.replace("'終了日未設定}", "'終了日未設定'}")
    
    # 5. Mojibake separator
    content = content.replace("縲・", " ~ ")
    
    # 6. Icons (Mojibake)
    content = content.replace("桃", "📍")
    content = content.replace("側", "👤")
    content = content.replace("套", "📅")
    content = content.replace("唐", "📋") # Project icon
    content = content.replace("女", "🏗️") # Header icon
    
    with open(FILE, 'w', encoding='utf-8') as f:
        f.write(content)
    print("Fixed syntax issues in components.js")

if __name__ == "__main__":
    fix()
