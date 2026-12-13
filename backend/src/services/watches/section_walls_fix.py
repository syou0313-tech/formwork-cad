"""見張り「伏図の頁の断面の図」の答えで腰壁・立上りを作る（決定 16・2026-11-24・描き方の知識 49）。

小さな建物の腰壁・立上りは、伏図の頁の断面の図に細い四角と高さの寸法だけで描かれるか、別の図面（矩計図・意匠図）に
だけある（初めての図面の照合用の案件で、内訳の 3 割）。見張りが聞くだけでは数量に入らないので、人が図面で数えた
階・長さ・高さ・厚さを答えると、両面の型枠の壁（型 HRW＝長さ×高さ×2 面）を作る。作る口は api/watch.py の「直す」。
ここは形と名前を決める部品（純関数）。

- 位置は図面から読んでいない。設備基礎と同じく、ほかの部材に接しない所に仮に置く（watches/equipment_fix.place_blocks）。
  接すると隣の部材の接続部の控除が変わる。両面の壁の型枠は長さ×高さ×2 面で、位置によらない
- 下端は階の床（FL）とする（基礎梁の上に立つ 1 階の腰壁・立上り。違う時は読取確認で直す）
- 厚さは型枠の面積に効かないが、コンクリートの体積に効くので人が入れる（推定で埋めない）
- 作った壁は未確認（寸法も位置も確かめていない）。読取確認で確かめるまで計算しない（製品の決まり）
"""
from __future__ import annotations

PART = "section_wall"
WALL_TYPE = "HRW"
MAX_WALLS = 50                  # 1 回の答えで作る壁の数の上限
DEFAULT_NAME = "腰壁"


def wall_size_text(length_m: float, height_m: float, thickness_m: float) -> str:
    """保存時と同じく m で小数4桁にそろえ、mm で表示する。整数の末尾に .0 は付けない。"""
    def mm(value_m: float) -> str:
        return f"{round(value_m, 4) * 1000:.1f}".removesuffix(".0")

    return f"L{mm(length_m)}×H{mm(height_m)}×t{mm(thickness_m)}"


def wall_name(name: str | None, length_m: float, height_m: float, thickness_m: float) -> str:
    """名前を省くと「腰壁 L…×H…×t…」。名前だけ入れた時は名前のまま（部材の名前の上限 40 字で切る）"""
    text = (name or "").strip()
    return (text or f"{DEFAULT_NAME} {wall_size_text(length_m, height_m, thickness_m)}")[:40]


def wall_note(floor_name: str, size: str, where: str) -> str:
    return (f"伏図の頁の断面の図の質問の答え（{floor_name}・{size}mm）で作った。"
            f"位置は図面から読んでいない仮の位置（{where}）・下端は階の床とした。"
            "型枠は長さ×高さ×2 面で位置によらない。位置と寸法は読取確認で確かめる（見張りの答えで作った）")
