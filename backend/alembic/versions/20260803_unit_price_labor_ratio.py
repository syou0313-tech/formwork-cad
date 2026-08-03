"""単価に労務比率の列を足す（法定福利費を労務費ベースにするため）

2026-08-03 段階3-5。

## なぜ要るか
法定福利費は「労務費 × 法定保険料率」で出すのが標準見積書の作法。
この製品は内訳書末尾で **合計金額（材料費・経費込み）× 手入力率** を計上していた
（製品監査 major「法定福利費が総額×率」）。型枠工事は労務比率が高いが、それでも
材料費・経費まで課税標準に含めれば法定福利費は過大に出る。
そして **労務費を分離する項目がコード中に1つも無かった**ため、率だけ直しても
正しくならない。分解する場所＝単価マスタの各行に労務比率を持たせる。

## 何を入れるか（推測で埋めない）
labor_ratio は **NULL 始まり**。既定値を入れない（type 0.5 等を入れた瞬間、
誰も決めていない比率で法定福利費という金額が動き出す）。
実値は檀社長の単価表ヒアリング（G-4）待ちで未確定。
未設定の間、内訳書は労務費を空欄にし、法定福利費を計上せず「労務比率未設定」と明示する。

## 絶対額の労務単価にしなかった理由
`LABOR:{軸}` のキーで労務単価（円/m²）を別に持つ道もあったが、
材工共 < 労務 の値が入ると材料費が負になり、その矛盾が誰にも見えないまま
金額へ流れる。比率（0〜1）なら範囲検査だけで矛盾が起きない。

可逆性: down は列を落とすだけ（入力済みの比率は失われる。additive の逆なので
数量・単価には影響しない）。

Revision ID: 20260803_uprice_labor
Revises: 20260803_floor_sh
Create Date: 2026-08-03
"""
import sqlalchemy as sa

from alembic import op

revision = "20260803_uprice_labor"
down_revision = "20260803_floor_sh"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "unit_prices",
        sa.Column("labor_ratio", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("unit_prices", "labor_ratio")
