import os

file_path = r"c:\Users\syou\.gemini\antigravity\scratch\formwork-cad\backend\src\api\projects.py"

if not os.path.exists(file_path):
    print(f"File not found: {file_path}")
    exit(1)

print(f"Scanning {file_path} for 'members_query'...")
found = False
with open(file_path, "r", encoding="utf-8") as f:
    for i, line in enumerate(f, 1):
        if "members_query" in line:
            print(f"Line {i}: {line.strip()}")
            found = True

if not found:
    print("String 'members_query' NOT found in file.")
    # Print file size and line count
    with open(file_path, "r", encoding="utf-8") as f:
        content = f.read()
        print(f"File size: {len(content)} bytes")
        print(f"Total lines: {content.count('\\n') + 1}")
