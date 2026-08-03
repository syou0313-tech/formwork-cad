"""単価キーに部位グループの軸を足せるよう item_key を広げる

2026-08-03 段階3-1: 内訳書を「部位グループ × 階 × 型枠区分」の粒度で出すのに伴い、
単価キーを CORE:{型枠種別}:{部位区分} から CORE:{型枠種別}:{部位区分}:{部位グループ} へ拡張した。

## 既存の単価は無効にならない（データは1行も書き換えない）
旧キーの行はそのまま残す。内訳書は
    CORE:{型枠種別}:{部位区分}:{部位グループ}  →  CORE:{型枠種別}:{部位区分}
の順に引き、部位別が未登録なら旧キーの単価をそのまま使う
（breakdown_axes.core_item_key_candidates / resolve_price）。

**旧キーを新キーへ複製する移行はあえて行わない**。
複製すると「今の一般単価」が部位ごとの行に焼き付き、あとで一般単価を直しても
複製先が古い値のまま残る（＝直したつもりで直っていない）。
読み取り時にフォールバックする方式なら、一般単価を1か所直せば全部位に効く。

## この移行が実際に変えるもの
item_key の長さ制限だけ（64 → 128・additive）。
現行の最長キーは CORE:EXPOSED:EQUIPMENT_FOUNDATION:FOUNDATION_BEAM = 49 文字で
64 にも収まるが、段階3-2（支保工の階高区分）・3-5（労務費）が軸を足すと超える。
upsert_bulk は長すぎるキーを保存しない（＝「保存しました」と出るのに値が入らない）ため、
軸を足す前に枠を広げておく。

可逆性: down は 64 文字を超える item_key が1行でもあると戻せない。
黙って切り詰めると別のキーに化けて単価が入れ替わるため、例外で止める
（推測でデータを書き換えない）。

Revision ID: 20260803_uprice_axes
Revises: 20260802_sched_floor
Create Date: 2026-08-03
"""
import sqlalchemy as sa

from alembic import op

revision = "20260803_uprice_axes"
down_revision = "20260802_sched_floor"
branch_labels = None
depends_on = None

# 正典は src/services/breakdown_axes.ITEM_KEY_MAX_LEN。
# migration からアプリのコードを import すると、将来その定数を動かしたときに
# 過去の migration の意味まで変わってしまうので、ここは実行時点の値を literal で持つ
NEW_LEN = 128
OLD_LEN = 64


def upgrade() -> None:
    op.alter_column(
        "unit_prices", "item_key",
        existing_type=sa.String(OLD_LEN),
        type_=sa.String(NEW_LEN),
        existing_nullable=False,
    )


def downgrade() -> None:
    conn = op.get_bind()
    too_long = conn.execute(sa.text(
        "SELECT count(*) FROM unit_prices WHERE length(item_key) > :n"
    ), {"n": OLD_LEN}).scalar_one()
    if too_long:
        raise RuntimeError(
            f"item_key が {OLD_LEN} 文字を超える行が {too_long} 件あります。"
            f"{OLD_LEN} へ戻すと切り詰められて別のキーに化け、単価が入れ替わります。"
            "どの単価を残すかを人が決めて該当行を整理してから downgrade してください"
        )
    op.alter_column(
        "unit_prices", "item_key",
        existing_type=sa.String(NEW_LEN),
        type_=sa.String(OLD_LEN),
        existing_nullable=False,
    )
