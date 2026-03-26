
"""
部材マスターデータサービス (簡易版)
将来的にはDBのmaster_membersテーブルなどを参照する想定だが、
現時点では定数定義として実装し、SSOT(Single Source of Truth)の代わりとする。
"""

MASTER_DEFINITIONS = {
    # 柱 (Columns) - Test Data Defaults
    "C1": {"width": 0.6, "depth": 0.6},
    "C2": {"width": 0.6, "depth": 0.6},

    # 壁 (Walls) - 一般的な厚み設定
    # W11など特定の部材に対する定義
    "W11": {"width": 0.18, "depth": None}, # 厚み180mm, 長さは現場合わせ(None)
    "W12": {"width": 0.18, "depth": None},


    # 汎用タイプデフォルト
    "__DEFAULT__": {
        "COL": {"width": 0.6, "depth": 0.6},
        "GIR": {"width": 0.4, "depth": 0.8},
        "BEM": {"width": 0.3, "depth": 0.6},
        "WAL": {"width": 0.2, "depth": None}, # 壁は厚みのみデフォルト
        "SLB": {"width": None, "depth": None, "height": 0.2}, # スラブは厚み(height)
    }
}

# Runtime storage for AI-learned definitions (The "Box")
# Key: project_id (str) or "GLOBAL", Value: Dict[member_name, dimensions]
RUNTIME_OVERRIDES = {}

class MasterDataService:
    @staticmethod
    def get_all_definitions() -> dict:
        """全ての定義を取得"""
        return MASTER_DEFINITIONS

    @staticmethod
    def update_definitions(new_defs: dict, scope: str = "GLOBAL"):
        """
        AIが学習した定義を保存する (The "Box" Filler)
        
        Args:
            new_defs: {"C1": {"width": 0.8, "depth": 0.8}, ...}
            scope: project_id or "GLOBAL"
        """
        if scope not in RUNTIME_OVERRIDES:
            RUNTIME_OVERRIDES[scope] = {}
        
        RUNTIME_OVERRIDES[scope].update(new_defs)
        # Log or print for debugging
        print(f"[MasterDataService] Updated definitions for {scope}: {len(new_defs)} items added.")

    @staticmethod
    def get_defaults(name: str, member_type: str, scope: str = "GLOBAL") -> dict:
        """
        部材名とタイプからデフォルト寸法を取得する
        Priority: 1. Runtime Overrides (AI Learned) > 2. Static Master > 3. Smart Defaults
        """
        defaults = {}

        # 0. Runtime Overrides check
        if scope in RUNTIME_OVERRIDES and name in RUNTIME_OVERRIDES[scope]:
             defaults.update(RUNTIME_OVERRIDES[scope][name])
             return defaults
             
        # Global fallback if project specific not found
        if "GLOBAL" in RUNTIME_OVERRIDES and name in RUNTIME_OVERRIDES["GLOBAL"]:
             defaults.update(RUNTIME_OVERRIDES["GLOBAL"][name])
             return defaults

        # 1. 名前による完全一致検索 (Static)
        if name in MASTER_DEFINITIONS:
            defaults.update(MASTER_DEFINITIONS[name])
            return defaults

        # 1.5 Prefix Matching (Smart Defaults)
        if name.startswith("W") and name[1:].isdigit():
             # W + Number -> Wall (Use W11 defaults or Generic Wall)
             # Assume standard wall thickness if specific W# is not defined
             defaults.update({"width": 0.18, "depth": None}) # Default to W11 thickness
             return defaults

        if name.startswith("C") and name[1:].isdigit():
             # C + Number -> Column
             defaults.update({"width": 0.6, "depth": 0.6})
             return defaults

        # 2. タイプによる汎用デフォルト
        type_defaults = MASTER_DEFINITIONS["__DEFAULT__"].get(member_type, {})
        defaults.update(type_defaults)

        return defaults

    @staticmethod
    def resolve_dimensions(name: str, member_type: str,
                         width_in: float | None, depth_in: float | None, height_in: float | None):
        """
        入力値とマスターデータをマージしてお勧めの寸法を返す
        入力値(width_inなど)が有効ならそれを優先する。
        """
        master = MasterDataService.get_defaults(name, member_type)

        # 入力がなければマスターを使う、マスターもなければハードコードデフォルト(0.5)
        # width
        final_width = width_in
        if final_width is None or final_width == 0:
            final_width = master.get("width", 0.5)

        # depth
        final_depth = depth_in
        if final_depth is None or final_depth == 0:
            final_depth = master.get("depth", 0.5)

        # height
        final_height = height_in
        if final_height is None or final_height == 0:
            final_height = master.get("height", 3.0) # height default 3m

        return final_width, final_depth, final_height
