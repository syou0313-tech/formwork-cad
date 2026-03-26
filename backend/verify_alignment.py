"""
翔理論: 3コンポーネント整合性チェック
ハルシネーション防止のための実測値検証
"""
import re
from pathlib import Path

# 1. PRIORITY_MAP から抽出
priority_map_path = Path("src/services/spatial_calculation_service_v2.py")
priority_types = set()
with open(priority_map_path, 'r', encoding='utf-8') as f:
    content = f.read()
    # PRIORITY_MAP = { ... } の中身を取得
    match = re.search(r"PRIORITY_MAP\s*=\s*\{([^}]+)\}", content, re.DOTALL)
    if match:
        for line in match.group(1).split('\n'):
            m = re.search(r"'(\w+)':", line)
            if m:
                priority_types.add(m.group(1))

# 2. AI_TYPE_MAP から抽出
register_path = Path("scripts/register_analyzed_project.py")
ai_type_map_types = set()
with open(register_path, 'r', encoding='utf-8') as f:
    content = f.read()
    # AI_TYPE_MAP = { ... } の中身を取得
    match = re.search(r"AI_TYPE_MAP\s*=\s*\{([^}]+)\}", content, re.DOTALL)
    if match:
        for line in match.group(1).split('\n'):
            # "COLUMN": ("COL", ... のパターン
            m = re.search(r'"(\w+)":\s*\("(\w+)"', line)
            if m:
                ai_type_map_types.add(m.group(2))  # DB Type (COL, GIR等)

# 3. エージェント MEMBER_TYPE から抽出
agent_types = set()
agents_dir = Path("src/agents")
for agent_file in agents_dir.glob("*_agent.py"):
    with open(agent_file, 'r', encoding='utf-8') as f:
        content = f.read()
        m = re.search(r'MEMBER_TYPE\s*=\s*"(\w+)"', content)
        if m:
            agent_types.add(m.group(1))

print("=" * 60)
print("翔理論: 3コンポーネント整合性チェック（実測値）")
print("=" * 60)

print("\n【PRIORITY_MAP のタイプ】")
print(f"  {sorted(priority_types)}")
print(f"  合計: {len(priority_types)} タイプ")

print("\n【AI_TYPE_MAP の出力タイプ（DB Type）】")
print(f"  {sorted(ai_type_map_types)}")
print(f"  合計: {len(ai_type_map_types)} タイプ")

print("\n【エージェント MEMBER_TYPE】")
print(f"  {sorted(agent_types)}")
print(f"  合計: {len(agent_types)} タイプ")

# 相違チェック
print("\n" + "=" * 60)
print("【相違チェック】")
print("=" * 60)

# AI_TYPE_MAP → PRIORITY_MAP 
missing_in_priority = ai_type_map_types - priority_types
if missing_in_priority:
    print(f"\n❌ AI_TYPE_MAPにあるがPRIORITY_MAPにないタイプ:")
    print(f"   {sorted(missing_in_priority)}")
else:
    print(f"\n✅ AI_TYPE_MAP → PRIORITY_MAP: 全て対応済み")

# エージェント → PRIORITY_MAP
missing_agent_in_priority = agent_types - priority_types
if missing_agent_in_priority:
    print(f"\n❌ エージェントにあるがPRIORITY_MAPにないタイプ:")
    print(f"   {sorted(missing_agent_in_priority)}")
else:
    print(f"\n✅ エージェント → PRIORITY_MAP: 全て対応済み")

# PRIORITY_MAP → AI_TYPE_MAP
missing_in_ai = priority_types - ai_type_map_types
# 予備タイプ（RWL）は除外
missing_in_ai = missing_in_ai - {'RWL', 'SLA'}
if missing_in_ai:
    print(f"\n⚠️ PRIORITY_MAPにあるがAI_TYPE_MAPにないタイプ:")
    print(f"   {sorted(missing_in_ai)}")
else:
    print(f"\n✅ PRIORITY_MAP → AI_TYPE_MAP: 全て対応済み")

print("\n" + "=" * 60)
if not missing_in_priority and not missing_agent_in_priority and not missing_in_ai:
    print("✅ 結論: 全コンポーネント完全整合")
else:
    print("❌ 結論: 不整合あり - 修正が必要")
print("=" * 60)
