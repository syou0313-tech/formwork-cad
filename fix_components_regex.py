
import os
import re

FILE = "frontend/js/components.js"

def fix():
    with open(FILE, 'r', encoding='utf-8') as f:
        content = f.read()

    # Regex Replacements
    # Pattern: ${project.location || '...}  (missing closing quote)
    
    # Location
    content = re.sub(
        r"\$\{project\.location \|\| '[^}]+\}", 
        "${project.location || '場所未設定'}", 
        content
    )
    
    # Manager
    content = re.sub(
        r"\$\{project\.manager \|\| '[^}]+\}", 
        "${project.manager || '担当者未設定'}", 
        content
    )
    
    # Start Date (might have mojibake separators around)
    # Pattern: ${project.start_date || '...}
    content = re.sub(
        r"\$\{project\.start_date \|\| '[^}]+\}", 
        "${project.start_date || '開始日未設定'}", 
        content
    )
    
    # End Date
    content = re.sub(
        r"\$\{project\.end_date \|\| '[^}]+\}", 
        "${project.end_date || '終了日未設定'}", 
        content
    )
    
    # Project Title (Ternary)
    # Pattern: <h3>${project ? '...' : '...'}</h3>
    content = re.sub(
        r"<h3>\$\{project \? .*?\}</h3>", 
        "<h3>${project ? 'プロジェクト編集' : '新規プロジェクト'}</h3>", 
        content
    )
    
    with open(FILE, 'w', encoding='utf-8') as f:
        f.write(content)
    print("RegEx Fix complete.")

if __name__ == "__main__":
    fix()
