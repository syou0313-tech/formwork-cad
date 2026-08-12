"""単価に歩掛の列を足す（労務費を制度の算出式にするため）

2026-08-12 G-3 訂正3。

## なぜ要るか
国土交通省「労務費・必要経費等を内訳明示した見積りの普及に向けて」
（https://www.mlit.go.jp/policy/shingikai/content/001855074.pdf）は、
見積書に内訳明示する労務費額を **技能者の労務の単価 × 歩掛 × 作業量** で
算出することを基本とし、「単に労務費の総額を記載するだけでなく **歩掛を
合わせて示す**」ことも求めている。

この製品の労務費は「金額（材工共）× 労務比率」で、制度が基本とする式ではない。
比率は課税標準（法定福利費）を作るには足りるが、
  - 元請の指値に「この工事は何人工か」で反論できない
  - 見積書に歩掛を併記できない（制度が求める示し方にならない）
という2点が残る。歩掛を持つ場所＝単価マスタの各行。

## 何を入れるか（推測で埋めない）
productivity は **NULL 始まり**。既定値を入れない（0.3 人日/㎡ のような
「それらしい値」を仕込むと、誰も決めていない人工数で労務費と法定福利費が動く）。
実値は檀社長ヒアリング待ち。未設定の行は従来どおり労務比率の経路で計算され、
**既存案件の金額は 1 円も動かない**（歩掛を入れた行だけ制度の式に切り替わる）。

## 労務単価（円/人日）を列にしなかった理由
行ごとに持つと、約400行のカタログ全部に労務単価を入れないと歩掛が使えない
（労務比率と同じくフォールバックしない設計のため）。実務で入るのは職種別の
数値なので、まず組織で 1 行（item_key=`LABOR:標準` の price）として持ち、
職種別の軸は檀社長ヒアリングで職種が確定してから足す。
＝ 新しい列を作らず、既存の単価行として持つので migration も要らない。

可逆性: down は列を落とすだけ（入力済みの歩掛は失われる。additive の逆なので
数量・単価・労務比率には影響しない）。

Revision ID: 20260812_uprice_prod
Revises: 20260810_quantity_basis
Create Date: 2026-08-12
"""
import sqlalchemy as sa

from alembic import op

revision = "20260812_uprice_prod"
down_revision = "20260810_quantity_basis"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "unit_prices",
        sa.Column("productivity", sa.Float(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("unit_prices", "productivity")
