"""社内 Excel 内訳書フォーマット出力サービス（S1-F）

檀社長社内フォーマット対応のため、calculate_project の集計を内訳書 Excel として出力する。

## 行の粒度（2026-08-03 段階3-1 で変更）

旧: 型枠区分の 6 区分だけ（普通型枠 × 3 + 打放型枠 × 3）。
    実データ157部材 3,460.96 m² が「普通型枠 地上部」の **1行**になり、
    元請へ出せる形ではなかった（製品監査 critical 3）。
新: **部位グループ × 階 × 型枠区分**（estimation_service.build_breakdown_rows）。
    1行が複数行に割れるだけで、**総量は変わらない**。

行の出所は `summary["by_breakdown"]` ただ1つ。ここで集計し直さない
（画面プレビュー rows() と Excel が別集計を持つと必ず食い違う）。

## 支保工の階高区分（2026-08-03 段階3-2）

階高が決まっている行は品質・寸法欄に「階高3.5〜4.5m」を併記し、単価も
その区分のキーで引く（階高 5m の建物と 2.8m の建物が同一単価にならないように）。
**階高が未入力の階は区分を推測しない**。品質・寸法欄には何も足さず（元請へ出す
仕様欄を自社の入力漏れで汚さない）、備考・工事小計・合計・冒頭サマリに
「階高未設定 N 件」を出す。単価未設定とは件数を分ける（直し方が違うため、
混ぜると片方を直しても数字が減らず「直したのに消えない」に見える）。

## 単価の引き当て
`item_key_candidates`（新キー → … → 旧キー `CORE:{型枠種別}:{部位区分}`）を順に引き、
最初に当たった単価を使う。部位別の単価が未登録でも、旧キーで登録済みの単価が
そのまま効く（登録済みの単価が無効化されない）。
どのキーで当たったかは画面に出す（黙って一般単価に落ちない）。

## 労務費と法定福利費（2026-08-03 段階3-5）

旧: 末尾の法定福利費が `合計金額 × 手入力率`。**材料費・経費を含む総額**に率を掛けており、
    標準見積書の作法（労務費ベース）と違う。労務費を分離する項目がコード中に無いため
    率だけ直しても正しくならなかった（製品監査 major）。
新: 単価マスタの各行が持つ **労務比率**（材工共のうち労務が占める割合 0〜1・
    unit_price_service）で行ごとの労務費を出し、
        法定福利費 = 労務費合計（J 列の合計）× 率
    にする。列は I（労務比率）・J（うち労務費）を **末尾に足す**
    （既存の A〜H の位置は動かさない＝行の契約・既存の出力を壊さない）。

**比率が未設定なら金額を出さない**。実値は檀社長の単価表ヒアリング（G-4）待ちで未確定で、
0.5 のような既定値を仕込めば誰も決めていない比率で金額が動く。未設定のときは
法定福利費の金額欄を空欄にし、備考・合計・冒頭サマリに「労務比率未設定」を出す
（0 円で黙って合計に入れない）。率（F 列）も同じで、未入力なら金額は空欄のまま。

比率は単価が **当たった行の値**を使う（旧キーへ落ちた行は旧キー行の比率）。
部位別の比率を部位共通の単価へ掛けるのは、別の単価の内訳を推測で当てはめること。

セクション構成:
  - 型枠工事（階見出し → 部位別の行 → 階小計 → 工事小計）
  - S1-C: 特殊型枠（溝・釜場・人通孔・床段差・ラス型枠 等）
  - S1-D: 補助項目（運搬費・躯体補修費・打継目地棒 等）
  - S1-E: 打込み金物手間（タラップ・マンホール・点検口）

設計判断（Plan v2 S1-F）:
  - データ駆動（テンプレコピーではない）→ 顧客ごとのフォーマット差異を吸収
  - スタイル定義は mlit_export_service.py の流儀を踏襲
"""

import asyncio
import io
import logging
from src.services.evidence_report import append_evidence_sheets, attach_evidence
from src.services.export_notice import (
    append_quantity_review_sheet, append_watch_sheet, append_work_zone_sheet, report_notice, row_is_excluded, row_review_note,
)
from datetime import datetime
from uuid import UUID

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.calculation_constants import calculation_rule_notes, quantity_basis_label
from src.services.breakdown_axes import (
    SUPPORT_HEIGHT_UNSET_LABEL,
    SUPPORT_HEIGHT_UNSET_NOTE,
    core_item_key,
    core_item_key_candidates,
    resolve_price,
    support_height_bands_note,
)
from src.services.quantity_read_service import QuantityReadService, attach_watch
from src.utils.jis_round import jis_round

logger = logging.getLogger(__name__)


# スタイル定義（mlit_export_service.py と同じフォント・色味で統一）
TITLE_FONT = Font(name="游ゴシック", bold=True, size=14)
HEADER_FONT = Font(name="游ゴシック", bold=True, size=11)
HEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
SECTION_FONT = Font(name="游ゴシック", bold=True, size=11)
SECTION_FILL = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
# 階の見出し・階小計（2026-08-03 段階3-1）。大区分（FFF2CC）より薄くして
# 「工事 > 階 > 部位」の入れ子が一目で分かるようにする
FLOOR_FILL = PatternFill(start_color="FDF2E9", end_color="FDF2E9", fill_type="solid")
FLOOR_FONT = Font(name="游ゴシック", bold=True, size=11)
TOTAL_FILL = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
BORDER = Border(
    left=Side(style="thin"),
    right=Side(style="thin"),
    top=Side(style="thin"),
    bottom=Side(style="thin"),
)
CENTER_ALIGN = Alignment(horizontal="center", vertical="center")
LEFT_ALIGN = Alignment(horizontal="left", vertical="center")
RIGHT_ALIGN = Alignment(horizontal="right", vertical="center")

# 単価未設定の明示（2026-08-01 段階1-5）
# 金額は `=IFERROR(D*F,0)` なので、単価マスタ未登録の行は 0 円のまま小計・総合計へ入る。
# 「見えない取りこぼし」を「見える取りこぼし」に変えるため、単価セルを Excel 標準の
# 「悪い」書式（薄赤地＋濃赤文字）で塗り、件数を冒頭・小計・合計に併記する。
# 金額の計算式そのものは変えない（勝手に合計から除外すると別の誤差になる）
MISSING_PRICE_FILL = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
MISSING_PRICE_FONT = Font(name="游ゴシック", size=11, color="9C0006")
MISSING_PRICE_NOTE = "単価未設定"
# 単価 0（マスタに 0 円が保存されている）も金額 0 円の行を黙って合計へ入れる。
# 未登録と同じ強さで警告するが、直し方が違う（登録する / 入力値を直す）ので
# ラベルは分ける。管理画面もAPIも 0 を通すため（admin.py の検証は 0<=price）、
# 単価表の入力途中に 0 が残る事態は実際に起こり得る
ZERO_PRICE_NOTE = "単価0円"
# 件数をまとめて出すときの見出し。未登録と 0 円の両方を数えていることを明示する
PRICE_ISSUE_NOTE = "単価未設定・0円"
# 冒頭サマリを置く行（既存のレイアウトを崩さないよう、タイトル直下の空行を使う）
# 冒頭サマリ（⚠警告）の固定行（1=タイトル / 2=プロジェクト名+出力日 / 3=空行＝ここへ書く）。
# ⚠ この内訳書は檀社長の社内フォーマット＝**行構成が契約**。行の挿入・削除をすると
# 本文の行位置を検証している回帰テスト群が正しく赤になる（2026-08-10 に基準行の挿入で実証）。
# 情報を足すときは既存セルへの併記で行う（数量の基準はタイトルへ併記した）
SUMMARY_ROW = 3

# ============================================================
# 労務費・法定福利費（2026-08-03 段階3-5）
# ============================================================
#
# 列は **末尾に足す**。備考（H）を右へ動かせば読みやすくはなるが、既存の出力・
# テスト・受け取り側の目が全部 H＝備考 で出来ているため、位置は動かさない。
LABOR_RATIO_COL = 9      # I: 労務比率（人が単価マスタに入れた値。検算できるよう紙にも出す）
LABOR_AMOUNT_COL = 10    # J: うち労務費（＝金額 × 労務比率／歩掛式なら労務単価 × 延べ人工）
# 歩掛（2026-08-12 G-3 訂正3）。同じく **末尾へ足す**（A〜J の位置は動かさない）
PRODUCTIVITY_COL = 11    # K: 歩掛（人日/単位・人が単価マスタに入れた値）
MAN_DAYS_COL = 12        # L: 延べ人工（＝数量 × 歩掛）
LAST_COL = MAN_DAYS_COL
# 数式に埋める列記号。番号から作る＝列を1つ足したときに式だけ古い記号のまま残らない
LABOR_RATIO_LETTER = get_column_letter(LABOR_RATIO_COL)
LABOR_AMOUNT_LETTER = get_column_letter(LABOR_AMOUNT_COL)
PRODUCTIVITY_LETTER = get_column_letter(PRODUCTIVITY_COL)
MAN_DAYS_LETTER = get_column_letter(MAN_DAYS_COL)

# 単価は入っているのに労務比率が入っていない行の備考。
# 「単価未設定」とは件数も文言も分ける（直す場所が違う＝単価マスタの別の列）
LABOR_RATIO_UNSET_NOTE = "労務比率未設定"
# 法定福利費の行に出す説明。率は会社ごとに違い、実値は未確定（檀社長ヒアリング G-4）。
# 既定値を書かない（例として 0.165 等を書くと、それが正解に見えてそのまま使われる）
LEGAL_WELFARE_LABEL = "法定福利費"
LEGAL_WELFARE_BASIS = "労務費合計 × 率（率をF列へ入力）"
LEGAL_WELFARE_RATE_NOTE = "率（法定福利費率）が未入力の間は金額を出しません（0 円で合計に入れない）"
LEGAL_WELFARE_BLOCKED_BASIS = "労務費が算出できないため計上していません"
LEGAL_WELFARE_BLOCKED_NOTE = (
    f"{LABOR_RATIO_UNSET_NOTE}のため法定福利費を計上していません"
    "（管理画面の単価マスタで各単価の労務比率を入力してください）")
# 合計行の名前。労務比率が無くて法定福利費を計上できないときに
# 「（法定福利費込み）」と名乗らせない（紙の上の嘘を作らない）
TOTAL_WITH_WELFARE_LABEL = "合計（法定福利費込み）"
TOTAL_WITHOUT_WELFARE_LABEL = "合計（法定福利費を含みません）"

# ============================================================
# 歩掛による労務費（2026-08-12 G-3 訂正3）
# ============================================================
#
# 制度上の位置づけ（一次情報で確認・2026-08-12）:
#   国土交通省「労務費・必要経費等を内訳明示した見積りの普及に向けて」は、
#   見積書に内訳明示する労務費額を **技能者の労務の単価 × 歩掛 × 作業量** で
#   算出することを基本とし、「単に労務費の総額を記載するだけでなく
#   **歩掛を合わせて示す**」ことも求めている。
#   出典: https://www.mlit.go.jp/policy/shingikai/content/001855074.pdf
#
#   上の「金額 × 労務比率」は課税標準（法定福利費）を作るには足りるが、
#   制度が基本とする式ではなく、歩掛を紙に出すこともできない。
#
# 2つの式の使い分け（黙って切り替えない）:
#   歩掛が入っている行 … 労務費 = 労務単価 × 歩掛 × 数量（制度の式）
#   入っていない行     … 労務費 = 金額 × 労務比率（従来の経路・残す）
#   両方入っている行   … 歩掛を採る。労務比率は使わない旨を件数で申告する
#   ＝ 歩掛を入れるまで既存案件の金額は 1 円も動かない。
#
# 労務単価（円/人日）は組織で1つ（単価マスタ LABOR:標準 の単価）。
# 紙の上でも変えられるよう、末尾に専用の行を出して各行の式がそこを参照する
# （率を F 列へ入れる作法と同じ＝Excel を開いた人がその場で単価を変えられる）。
PRODUCTIVITY_HEADER = "歩掛（人日/単位）"
MAN_DAYS_HEADER = "延べ人工（人日）"
LABOR_UNIT_PRICE_LABEL = "労務単価"
LABOR_UNIT_PRICE_BASIS = "歩掛式の 1 人日あたり単価（円/人日）"
LABOR_UNIT_PRICE_NOTE = (
    f"この欄を変えると、歩掛のある行の{MAN_DAYS_HEADER}× この単価で"
    "うち労務費（J列）が計算し直されます")
LABOR_UNIT_PRICE_UNSET_NOTE = "労務単価未設定"
LABOR_UNIT_PRICE_UNSET_HINT = (
    f"{LABOR_UNIT_PRICE_UNSET_NOTE}のため歩掛のある行の労務費を計上していません"
    "（管理画面の単価マスタ「労務単価」に円/人日を入力してください）")
# 歩掛と労務比率の両方が入っている行の申告。どちらで出したかを黙らせない
LABOR_RATIO_IGNORED_NOTE = "労務比率は未使用（歩掛で算出）"

# ============================================================
# 安全衛生経費（2026-08-12 G-3）
# ============================================================
#
# 制度上の位置づけ（一次情報で確認・2026-08-12）:
#   改正後の建設業法第20条は「工事の種別ごとの材料費、労務費及び当該建設工事に
#   従事する労働者による適正な施工を確保するために不可欠な経費 … の内訳 …
#   を記載した建設工事の見積書を作成するよう **努めなければならない**」と定める。
#   ＝ 義務ではなく **努力義務**。元請ー下請間・下請ー下請間・発注者ー元請間の
#   いずれも対象。
#   出典: 国土交通省「労務費・必要経費等を内訳明示した見積りの普及に向けて」
#         https://www.mlit.go.jp/policy/shingikai/content/001855074.pdf
#
# 算出方法（同資料 2 ページ「安全衛生経費を内訳明示した見積書 作成手順」）:
#   ○個別工事現場における安全衛生経費 … 個別に積み上げ計算を行う
#       → 製品では **別途計上** の自由行で書く（G-2）
#   ○建設技能者にかかる安全衛生経費 … 延べ人工数×単価÷耐用年数
#                                    / 工事金額×(1年間に購入した保護具等の総額÷売上高)
#   ○店社で支出する安全衛生経費   … 工事金額×(1年間に店社で支出した総額÷売上高)
#   簡便法はいずれも **工事金額 × 率**。法定福利費（労務費総額 × 率）とは
#   率を掛ける相手が違うので、行を分けて課税標準を紙の上に出す。
#   同資料は「見積書には簡便な方法による内訳の示し方も許容する」と明記している。
#
# 率に既定値を置かない理由:
#   率は「1年間に店社で支出した安全衛生経費の総額 ÷ 1年間の売上高」で、
#   会社ごとの実績値。製品が例示値を書くと、それが正解に見えてそのまま通る。
SAFETY_COST_LABEL = "安全衛生経費"
SAFETY_COST_BASIS = "工事金額 × 率（率をF列へ入力）"
SAFETY_COST_RATE_NOTE = (
    "率（安全衛生経費率）が未入力の間は金額を出しません（0 円で合計に入れない）。"
    "率＝1年間に店社で支出した安全衛生経費の総額÷1年間の売上高（国土交通省の作成手順）。"
    "現場ごとに積み上げる場合は別途計上へ行を足してください")
# 合計行の名前は法定福利費の有無だけで決める（TOTAL_WITH/WITHOUT_WELFARE_LABEL）。
# 安全衛生経費は率が未入力の間は金額が出ず、率は Excel を開いた人がその場で入れる。
# 生成時点で「安全衛生経費込み」と名乗れないので、名前には出さない
# ＝名前が実態より多くを主張しない側に倒す


def is_labor_blocked(labor_ratio_missing_count: int, labor_ratio_rows: int,
                     labor_unit_price_missing_count: int = 0) -> bool:
    """法定福利費を計上できない状態か（Excel と画面プレビューが共有する唯一の判定）

    出せないのは3通りで、どれも「労務費合計が欠けている」:
      - 金額が出るのに労務比率も歩掛も入っていない行がある
        （1行でも欠ければ合計が欠ける）
      - 労務費を算出できた行が1つも無い（労務費合計そのものが存在しない）
      - 歩掛は入っているが労務単価（円/人日）が未設定の行がある
        （2026-08-12 G-3。直す場所が違うので件数を分けて数える）

    第2引数は「労務費を算出できた行数」（歩掛の行も数える）。
    引数名は 2026-08-03 以来の呼び出し側との互換のために変えていない。

    **一部だけ入っている状態で率を掛けない**。欠けたぶんだけ小さい法定福利費が
    「計算済みの金額」として出るのが、この製品が潰している沈黙そのもの。

    ⚠ 比率は **フォールバックしない**（unit_price_service 冒頭の設計上の決めごと）。
      単価が当たったキーの行の比率だけを使う。したがって
      「部位共通の6行に入れれば全行へ効く」は成り立たない:
        - 補助項目(AUX) / 特殊型枠(SPECIAL) / 打込み金物(HW) は CORE の外
        - 部位別・階高別の単価を1件でも登録すると、その行の当たりキーはそちらへ移る
      どの行へ入れれば直るかは各行の `labor_ratio_key` が持ち、Excel の備考・
      冒頭サマリ・画面のツールチップに出す（2026-08-03 段階3 是正。
      それまでは「入れても直らないのに、どこへ入れればよいか製品が言わない」状態だった）。
    """
    return (labor_ratio_missing_count > 0
            or labor_unit_price_missing_count > 0
            or labor_ratio_rows == 0)


def _sum_range(col: str, first: int, last: int) -> str:
    """連続する行の合計式（=SUM(G5:G9)）"""
    return f"=SUM({col}{first}:{col}{last})"


def _sum_refs(col: str, rows: list[int]) -> str:
    """飛び飛びの行の合計式（=G10+G20）。小計行だけを足すときに使う"""
    return "=" + "+".join(f"{col}{r}" for r in rows)


# --- 労務費の式（Excel の型変換に依存するので、ここに集約する）---
#
# ⚠ Excel は **空白セルを掛け算で 0 として扱う**（エラーにならない）。
#    したがって `=IFERROR(金額*比率,"")` では、比率が空欄の行に 0 円が出る
#    ＝「労務費 0 円の行」と「比率を入れていない行」が紙の上で区別できない。
#    比率セルが空かどうかを IF で先に見て、空なら **空欄を返す**。
# 空欄（""）は文字列なので SUM / COUNT は無視する。合計は「入っている行だけの和」になり、
# 欠けていることは件数の警告（労務比率未設定 N 件）で別に申告する。


def _labor_cost_formula(target_row: int) -> str:
    """1行の労務費（＝金額 × 労務比率）。比率が空欄なら空欄"""
    ratio = f"{LABOR_RATIO_LETTER}{target_row}"
    return f'=IF({ratio}="","",G{target_row}*{ratio})'


def _labor_sum(refs: str) -> str:
    """労務費の合計。数値が1つも無ければ 0 でなく **空欄**

    0 を出すと「労務費 0 円の工事」に見え、比率の入力漏れが数字の上で消える。
    延べ人工（人日）の合計にも同じ式を使う（「0 人工の工事」を作らない）。
    """
    return f'=IF(COUNT({refs})=0,"",SUM({refs}))'


def _labor_sum_range(first: int, last: int) -> str:
    return _labor_sum(f"{LABOR_AMOUNT_LETTER}{first}:{LABOR_AMOUNT_LETTER}{last}")


def _labor_sum_refs(rows: list[int]) -> str:
    return _labor_sum(",".join(f"{LABOR_AMOUNT_LETTER}{r}" for r in rows))


def _man_days_sum_range(first: int, last: int) -> str:
    """延べ人工の小計。1行も入っていなければ 0 でなく空欄（労務費と同じ作法）"""
    return _labor_sum(f"{MAN_DAYS_LETTER}{first}:{MAN_DAYS_LETTER}{last}")


def _man_days_sum_refs(rows: list[int]) -> str:
    return _labor_sum(",".join(f"{MAN_DAYS_LETTER}{r}" for r in rows))


def _man_days_formula(target_row: int) -> str:
    """1行の延べ人工（＝数量 × 歩掛）。歩掛が空欄なら空欄（2026-08-12 G-3）

    労務単価が未設定でもこの列は出る。人工数は数量と歩掛だけで決まり、
    単価の入力状況に左右されない（元請に「何人工か」を示せる状態を保つ）。
    """
    prod = f"{PRODUCTIVITY_LETTER}{target_row}"
    return f'=IF({prod}="","",D{target_row}*{prod})'


def _labor_cost_by_man_days_formula(target_row: int, rate_row: int) -> str:
    """1行の労務費（＝労務単価 × 延べ人工）。制度が基本とする式（2026-08-12 G-3）

    労務単価は末尾の専用行（F 列）を **絶対参照**する＝Excel を開いた人が
    そこを書き換えれば全行の労務費が計算し直される（率を F 列へ入れる作法と同じ）。
    単価セルが空欄なら空欄を返す（Excel は空白×数値を 0 にするので IF で先に見る）。
    """
    man_days = f"{MAN_DAYS_LETTER}{target_row}"
    rate = f"$F${rate_row}"
    return f'=IF({man_days}="","",IF({rate}="","",{rate}*{man_days}))'


def price_issue_note(price: float | None) -> str | None:
    """単価が「金額を生まない」状態か。生むなら None、生まないならその理由ラベル

    Excel の塗り・画面の赤バッジ・件数集計がこの1関数を共有する。
    判定が分かれると「Excel は警告するが画面は出さない」が起きるため、
    未設定判定はここ以外に書かない。
    """
    if price is None:
        return MISSING_PRICE_NOTE
    try:
        if float(price) <= 0:
            return ZERO_PRICE_NOTE
    except (TypeError, ValueError):
        return MISSING_PRICE_NOTE
    return None


def labor_fields(price, quantity, matched_key, labor_ratio_map: dict,
                 productivity_map: dict | None = None,
                 labor_unit_price: float | None = None) -> dict:
    """1行ぶんの労務費（2026-08-03 段階3-5）。Excel と画面プレビューが共有する唯一の出所

    比率は **単価が当たったキーの行** のものを使う。旧キーへ落ちた行に部位別の比率を
    当てはめるのは、別の単価の内訳を推測で持ってくることになる。

    返す labor_cost は「金額（数量×単価）× 労務比率」。
    比率が入っていなければ **None**（0 を返さない）。0 を返すと
    「労務費 0 円の項目」と「まだ誰も比率を入れていない項目」が区別できなくなり、
    法定福利費が黙って過小に出る。

    labor_ratio_missing は「金額は出るのに労務比率が無い」行だけ True。
    単価が無い行（金額 0 円）は既に単価未設定として警告済みで、同じ入力漏れを
    2件に数えると直しても件数が合わなくなる。

    labor_ratio_key は **比率をどの行に入れれば直るか**（＝単価が当たったキー）。
    比率はフォールバックしないので、「（部位共通）に入れれば全部に効く」は成り立たない
    （部位別の単価を1件でも入れると当たりキーがそちらへ移り、補助項目・特殊型枠・
    金物手間は最初から CORE の外にある）。どこへ入れるかを製品が言えないと、
    約400行のカタログから利用者が当たりキーを突き止める手段が無い（2026-08-03 段階3 是正）。

    ## 歩掛（2026-08-12 G-3 訂正3）

    歩掛（人日/単位）が入っている行は **制度が基本とする式** で出す:
        労務費 = 労務単価（円/人日） × 歩掛 × 数量 、 延べ人工 = 歩掛 × 数量
    入っていない行は従来どおり「金額 × 労務比率」。どちらで出したかは
    labor_basis（"productivity" / "ratio" / None）で申告する
    ＝ 紙にも画面にも同じ根拠が出て、黙って式が変わらない。

    歩掛と労務比率が両方入っている行は歩掛を採り、労務比率は使わない
    （labor_ratio_ignored=True）。制度の式が基本であることと、
    2つの労務費が同じ行に並ぶのを避けるため。使わなかったことは件数で申告する。

    延べ人工（man_days）は **単価が未設定の行でも返す**。人工数は数量と歩掛だけで
    決まり、単価の入力状況に左右されない（元請へ「何人工か」は出せる状態を保つ）。
    金額（labor_cost）は従来どおり単価未設定の行では出さない。
    """
    ratio = labor_ratio_map.get(matched_key) if matched_key is not None else None
    prod = ((productivity_map or {}).get(matched_key)
            if matched_key is not None else None)
    man_days = (None if (prod is None or quantity is None)
                else jis_round(float(quantity) * float(prod), 2))
    base = {
        "labor_ratio": None,
        "labor_cost": None,
        "labor_ratio_missing": False,
        "labor_ratio_key": matched_key,
        "productivity": prod,
        "man_days": man_days,
        # どちらの式で出したか。None は「出せていない」
        "labor_basis": None,
        # 歩掛はあるが労務単価が未設定＝組織で1つ入れれば全行直る
        "labor_unit_price_missing": False,
        # 歩掛を採ったため労務比率を使わなかった行
        "labor_ratio_ignored": False,
        # 労務費を算出できた行か（法定福利費を出せるかの判定に使う）
        "labor_computable": False,
    }
    if price_issue_note(price) is not None:
        # 単価未設定の行。金額が 0 円で出るので労務費も出さない。
        # 労務比率・労務単価の警告も重ねない（同じ1つの入力漏れを2件に数えると、
        # 直しても件数が合わなくなる）。人工数だけは上のとおり返す
        return base
    if prod is not None:
        if labor_unit_price is None:
            return {**base, "labor_basis": "productivity",
                    "labor_unit_price_missing": True,
                    "labor_ratio_ignored": ratio is not None}
        return {
            **base,
            "labor_basis": "productivity",
            "labor_ratio_ignored": ratio is not None,
            "labor_computable": True,
            # quantity=None は「金額は呼び出し側（Excel の式）が持つ」という意味
            "labor_cost": (None if quantity is None
                           else jis_round(float(quantity) * float(prod)
                                          * float(labor_unit_price), 2)),
        }
    if ratio is None:
        return {**base, "labor_ratio_missing": True}
    return {
        **base,
        "labor_ratio": ratio,
        "labor_basis": "ratio",
        "labor_computable": True,
        # quantity=None は「金額は呼び出し側（Excel の式）が持つ」という意味。
        # ここで 0 を返すと、その 0 を金額として書いてしまう経路が将来生まれる
        "labor_cost": (None if quantity is None
                       else jis_round(float(quantity) * float(price) * float(ratio), 2)),
    }


# ============================================================
# 別途計上（2026-08-12 G-2）
# ============================================================
#
# なぜ品目を固定しないか:
#   日本型枠工事業協会の標準見積内訳書は、㎡建ての本体が 9 行なのに対し
#   別途計上（補正割増・雑型枠・型枠関連雑）が約 58 行あり、単位も
#   m / ヶ所 / 本 が混在する。製品が持つのは補助項目 5 種＋特殊型枠 7 種＋
#   打込み金物手間だけで、アンカーボルト・スリーブ・インサート・
#   複雑形状の割増などの受け皿が無い。
#   固定品目を増やしても「この現場だけの項目」は必ず残るため、
#   **行そのものを人が足せる器** にする。
#
# 単価・労務比率の出所（人が上書きできることを既定にする）:
#   1. 行に直接入力された値（unit_price / labor_ratio）
#   2. 無ければ単価マスタの ADD:{名称}
#   自由行は利用者がその場で名前を付けるため、単価マスタ（固定カタログ約400行）に
#   必ず存在するとは限らない。行に直接入れられないと器として成立しない。
ADDITIONAL_KEY_PREFIX = "ADD:"
ADDITIONAL_SECTION_TITLE = "別途計上"
ADDITIONAL_SUBTOTAL_LABEL = "別途計上 小計"
# 単位は自由入力。空なら「式」（協会内訳書でも単位が無い割増行がある）
ADDITIONAL_DEFAULT_UNIT = "式"


def additional_item_key(item: dict) -> str:
    """別途計上1行の単価キー。単価マスタへ登録した場合に当たるキーでもある"""
    return f"{ADDITIONAL_KEY_PREFIX}{item.get('name', '')}"


def valid_additional_items(items) -> list[dict]:
    """出力対象の別途計上行だけを返す

    名称が空の行は出さない（誰も読めない行が内訳書に並ぶ）。
    数量は 0 でも出す ＝ 補助項目・金物手間が「数量 > 0 のみ」なのと分ける。
    別途計上は人が意図して足した行で、0 は「拾ったが 0 だった」という
    申告になり得るため、黙って消すと入力そのものが消えたように見える。
    """
    out: list[dict] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if not str(item.get("name", "")).strip():
            continue
        out.append(item)
    return out


def additional_overrides(items) -> tuple[dict, dict, dict]:
    """別途計上行の直接入力値を、単価マスタと同じ形の3つのマップにして返す

    こうしておくと Excel 側の put_price と画面側の labor_fields が
    **単価マスタと同じ経路のまま** 自由行を扱える。
    未設定・0円・労務比率未設定の判定、赤地の塗り、件数の集計、
    法定福利費を止める条件が自動的に共有される
    （別経路を書くと「Excel は警告するが画面は出さない」が生まれる）。

    値が無い行はマップに **入れない**。0 や None を入れると
    「単価マスタに登録済みの 0 円」と区別できなくなる。
    """
    price_over: dict = {}
    ratio_over: dict = {}
    # 歩掛（2026-08-12 G-3）。自由行にも直接入れられる＝人工で拾う項目
    # （人日単位の割増など）を器の中で完結させる
    productivity_over: dict = {}
    for item in valid_additional_items(items):
        key = additional_item_key(item)
        price = item.get("unit_price")
        if price is not None:
            price_over[key] = price
        ratio = item.get("labor_ratio")
        if ratio is not None:
            ratio_over[key] = ratio
        productivity = item.get("productivity")
        if productivity is not None:
            productivity_over[key] = productivity
    return price_over, ratio_over, productivity_over


def additional_unit(item: dict) -> str:
    unit = str(item.get("unit", "") or "").strip()
    return unit or ADDITIONAL_DEFAULT_UNIT


def auxiliary_remark(item: dict) -> str:
    """補助項目1行の備考欄。数量がどう決まったかを1行で言い切る

    Excel の H 列と画面プレビューの根拠列がこの1関数を共有する。
    別々に組み立てると「Excel には上書きと出るが画面には出ない」が起きる。

    - 人が上書きした行 … 誰がいつ入れたか＋自動算出はいくらだったか
    - 自動算出のままの行 … 係数が暫定 1.0 であること（＝この数量は仮）
    """
    unit = item.get("unit", "")
    if item.get("is_overridden"):
        who = item.get("overridden_by_name") or "不明"
        when = (item.get("overridden_at") or "")[:10]   # YYYY-MM-DD だけ出す
        auto = item.get("auto_quantity")
        parts = [f"人が上書き（{who}"]
        parts.append(f"・{when}）" if when else "）")
        if auto is not None:
            parts.append(f" 自動算出は {auto} {unit}")
        return "".join(parts)
    if item.get("provisional"):
        note = item.get("provisional_note") or "係数は暫定"
        return f"仮）{note}"
    return ""


# 列幅（A〜H・春日井製菓 / UACJ 内訳書を参考に標準化）
COL_WIDTHS = {
    "A": 8,    # 記号（コア型枠は階名。行だけ抜き出しても階が分かるようにする）
    "B": 25,   # 名称（コア型枠は部位グループ）
    "C": 15,   # 品質・寸法（コア型枠は型枠区分）
    "D": 10,   # 数量
    "E": 6,    # 単位
    "F": 10,   # 単価
    "G": 12,   # 金額
    "H": 20,   # 備考
    "I": 10,   # 労務比率（2026-08-03 段階3-5）
    "J": 12,   # うち労務費（＝金額 × 労務比率）
    "K": 14,   # 歩掛（人日/単位・2026-08-12 G-3）
    "L": 14,   # 延べ人工（＝数量 × 歩掛）
}


def normalize_breakdown_rows(summary: dict) -> list[dict]:
    """コア型枠の行を取り出す。出所は summary["by_breakdown"] ただ1つ

    ここで集計をやり直さない。**行を組むのは estimation_service.build_breakdown_rows**
    で、Excel も画面プレビューもその結果をそのまま並べるだけにする。

    by_breakdown を持たない summary（段階3-1 以前に保存された結果・
    by_classification だけを渡す単体テスト）は、階も部位も無い旧6区分の行として
    そのまま出す。階が無い場合は階見出し・階小計を出さないので、
    出力は段階3-1 以前とまったく同じ形になる（互換のための経路であり、
    ここに新しい集計ロジックを足さないこと）。
    """
    rows = summary.get("by_breakdown")
    if rows:
        return list(rows)

    legacy: list[dict] = []
    for item in summary.get("by_classification", []) or []:
        label = item.get("label", "") or ""
        parts = label.split(" ", 1)
        axes = {
            "formwork_type": item.get("formwork_type"),
            "location_type": item.get("location_type"),
            # 部位グループが無い＝旧形式。単価キーも旧キー（2軸）のままになる
            "part_group": None,
            "support_height_band": None,
        }
        legacy.append({
            "floor_id": None,
            "floor_name": None,
            "elevation": None,
            "part_group": None,
            "part_group_label": None,
            # 旧形式は階そのものを持たないので、階高も「未設定」として警告しない
            # （直しようのない警告を出すと、消せる警告まで一緒に無視されるようになる）
            "support_height_band": None,
            "support_height_m": None,
            "support_height_band_label": "",
            "support_height_missing": False,
            "formwork_type": item.get("formwork_type"),
            "location_type": item.get("location_type"),
            "class_label": label,
            # 旧形式は「名称=普通型枠 / 品質・寸法=地上部」の分解で出していた
            "legacy_name": parts[0] if parts else "",
            "legacy_spec": parts[1] if len(parts) > 1 else "",
            "count": item.get("count", 0),
            "formwork_area": item.get("formwork_area", 0),
            "concrete_volume": item.get("concrete_volume", 0),
            "member_ids": item.get("member_ids", []) or [],
            "item_key": core_item_key(axes),
            "item_key_candidates": core_item_key_candidates(axes),
        })
    return legacy


def group_rows_by_floor(
    rows: list[dict], has_floor: bool,
) -> list[tuple[str | None, list[dict]]]:
    """行を階ごとに区切る（並び順は build_breakdown_rows が決めた順のまま）

    行はすでに階順に並んでいる前提で、隣り合う同じ階をまとめるだけ。
    ここで並べ替えると Excel と画面で順序が食い違うため、並べ替えはしない。

    has_floor=False（階の情報が無い旧形式）のときは、階ラベル None の
    1グループだけを返す＝呼び出し側は階見出しも階小計も出さない。
    """
    if not has_floor:
        return [(None, list(rows))] if rows else []

    groups: list[tuple[str | None, list[dict]]] = []
    current_id = object()  # 最初の行で必ず切り替わる番兵
    for item in rows:
        if item.get("floor_id") != current_id:
            current_id = item.get("floor_id")
            groups.append((item.get("floor_name") or "(階未設定)", []))
        groups[-1][1].append(item)
    return groups


CLASS_SPLIT_NOTE = "型枠工事 小計の内数（合計には足していません）"


def class_split_lines(rows: list[dict]) -> list[tuple[str, float]]:
    """型枠工事の行を「在来型枠」と「別の行にする区分」に分けた内訳（表示用の文と面積）

    別の行にする区分（デッキ・断熱兼用型枠など）を使っていない案件では空＝今までと同じ出力。
    面積は行（estimation_service.build_breakdown_rows）の値をそのまま足す（集計し直さない）。
    """
    separate: dict[str, float] = {}
    conventional = 0.0
    for item in rows:
        area = float(item.get("formwork_area") or 0.0)
        if item.get("class_total") == "separate":
            name = item.get("class_name") or item.get("formwork_type") or ""
            separate[name] = separate.get(name, 0.0) + area
        else:
            conventional += area
    if not separate:
        return []
    return [("　うち 在来型枠の合計", jis_round(conventional, 2))] + [
        (f"　うち {name}", jis_round(area, 2)) for name, area in separate.items()]


def row_name_and_spec(row: dict) -> tuple[str, str]:
    """内訳書の「名称」「品質・寸法」列に出す文字列

    部位グループがある行: 名称=部位（柱 / 梁 / 壁 …）・品質・寸法=型枠区分
    無い行（旧形式）    : 名称=普通型枠・品質・寸法=地上部（従来どおり）

    支保工の階高区分（2026-08-03 段階3-2）が決まっている行は、品質・寸法に
    「普通型枠 地上部 階高3.5〜4.5m」のように併記する（どの区分の単価が
    掛かっているかが提出物の上で分かる）。
    **未設定の行にはここで何も足さない**。品質・寸法は元請へ出す仕様の欄で、
    「階高未設定」は自社の入力漏れ＝備考と冒頭サマリで警告する側の情報。
    """
    if row.get("part_group"):
        spec = row.get("class_label") or ""
        band_label = row.get("support_height_band_label") or ""
        if band_label:
            spec = f"{spec} {band_label}".strip()
        return (row.get("part_group_label") or "", spec)
    return (row.get("legacy_name", "") or "", row.get("legacy_spec", "") or "")


# 労務比率が未設定のとき、Excel／画面に出す当たりキーの最大件数。
# 全部出すとカタログ約400行ぶんの文字列が備考欄に流れ込んで読めなくなる。
# 「あと何件あるか」は必ず添えるので、隠したことにはならない
LABOR_RATIO_KEY_HINT_LIMIT = 5


def labor_ratio_hint(keys: list[str]) -> str:
    """「比率をどの行に入れれば直るか」の一文（Excel・画面プレビューで共有）

    比率はフォールバックしないので、当たりキーを名指しできないと
    利用者は約400行のカタログから自力で探すしかない（実質直せない）。
    """
    uniq: list[str] = []
    for k in keys:
        if k and k not in uniq:
            uniq.append(k)
    if not uniq:
        return ""
    shown = uniq[:LABOR_RATIO_KEY_HINT_LIMIT]
    rest = len(uniq) - len(shown)
    tail = f" ほか {rest} 件" if rest > 0 else ""
    return f"単価マスタの次の行に労務比率を入力してください: {' / '.join(shown)}{tail}"


def _total_notes(missing_price_count: int, height_missing_count: int,
                 labor_ratio_missing_count: int = 0,
                 labor_unit_price_missing_count: int = 0) -> str:
    """合計行の備考。「合計だけ見て総額と読む」を防ぐための併記を1か所で組む

    合計行は2つ（合計 / 合計（法定福利費込み））あり、片方だけ直すと
    「上の合計には警告が出ているのに下には出ていない」状態になる。

    3種類の未設定は **件数も文言も分ける**。直す場所が違うため:
      単価未設定 → 単価マスタの単価列 / 階高未設定 → 階の設定 /
      労務比率未設定 → 単価マスタの労務比率列
    """
    notes: list[str] = []
    if missing_price_count:
        notes.append(f"{PRICE_ISSUE_NOTE} {missing_price_count} 件（金額未計上）")
    if height_missing_count:
        notes.append(f"{SUPPORT_HEIGHT_UNSET_LABEL} {height_missing_count} 件"
                     "（階高区分の単価が未適用）")
    if labor_ratio_missing_count:
        notes.append(f"{LABOR_RATIO_UNSET_NOTE} {labor_ratio_missing_count} 件"
                     "（労務費・法定福利費が未計上）")
    # 労務単価未設定（2026-08-12 G-3）も件数を分ける。直す場所が
    # 「単価マスタの労務単価 1 行」で、労務比率とは違うため
    if labor_unit_price_missing_count:
        notes.append(f"{LABOR_UNIT_PRICE_UNSET_NOTE}（歩掛のある "
                     f"{labor_unit_price_missing_count} 行の労務費が未計上）")
    return " / ".join(notes)


def support_height_missing_count(rows: list[dict]) -> int:
    """階高が未設定の行数（＝支保工の階高区分が単価に効いていない行）

    単価未設定（price_issue_note）とは**別に数える**。直し方が違うため:
    単価未設定は「単価マスタに入れる」、階高未設定は「階の設定に階高を入れる」。
    件数を混ぜると、片方を直しても数字が減らず「直したのに消えない」に見える。
    """
    return sum(1 for r in rows if r.get("support_height_missing"))


class InternalBreakdownExportService:
    """社内 Excel 内訳書フォーマット出力サービス"""

    @staticmethod
    async def export(
        db: AsyncSession,
        project_id: UUID,
        project_name: str = "",
    ) -> bytes:
        """プロジェクトの型枠工事内訳書を Excel で出力

        Args:
            db: AsyncSession
            project_id: プロジェクト ID
            project_name: プロジェクト名（タイトルに使用・空 OK）

        Returns:
            bytes: Excel ファイルバイナリ（.xlsx）
        """
        # 保存されている確定値を**読むだけ**（2026-08-03 段階4-2）。
        # 旧実装は calculate_project を呼んでおり、内訳書を出すたびに
        # members と calculation_reasons が書き換わっていた。
        # 未計算なら 409（ProjectNotCalculatedError）＝黙って計算しない。
        calc_result = await attach_watch(db, project_id, await QuantityReadService.read_project_quantities(db, project_id))
        calc_result = await attach_evidence(db, project_id, calc_result)
        report_state = report_notice(calc_result)
        excluded_members = [r for r in calc_result.get("results", []) if row_is_excluded(r)]

        # 拾いの基準（2026-08-10 P0）。この内訳書がどちらの図面から拾った数字かを
        # ヘッダに刷る（組へ出すのは設計図ベース＝出し先の取り違え防止）。
        # .first() を使う（このメソッドの単体テストは .first() だけを実装した
        # モック db を渡す契約・下の _org_row と同じ流儀）。db=None も同契約＝
        # 行構成は本番と同じに保ち、値だけ「未取得」と明示する（黙って設計図と決めつけない）
        if db is not None:
            _basis_row = (await db.execute(
                text("SELECT quantity_basis FROM projects WHERE id = :pid"),
                {"pid": str(project_id)})).first()
            basis_title = quantity_basis_label(_basis_row[0] if _basis_row else None)
        else:
            # db=None は単体テスト（計算モック）の契約。黙って設計図と決めつけない
            basis_title = "基準未取得"
        summary = calc_result.get("summary", {}) or {}
        # コア型枠の行（部位グループ × 階 × 型枠区分）。集計はここでやり直さない
        breakdown_rows = normalize_breakdown_rows(summary)

        # 単価マスタ（フェーズ1-5）: 登録済み単価を単価列（F）に自動記入する。
        # 未登録の行は従来どおり空欄＝手入力。出力後のExcel手修正も引き続き可能。
        # db=None は単体テスト（計算モック）の契約＝マスタなしの従来動作にフォールバック
        price_map: dict = {}
        # 労務比率（2026-08-03 段階3-5）。未登録の行は **入っていない**（0 で埋めない）
        labor_ratio_map: dict = {}
        # 歩掛（2026-08-12 G-3）。同じく未登録の行は入っていない
        productivity_map: dict = {}
        # 労務単価（円/人日）。未設定は None（歩掛のある行の労務費が出せない）
        labor_unit_price: float | None = None
        if db is not None:
            from sqlalchemy import text as _sql_text
            from src.services.unit_price_service import UnitPriceService
            _org_row = (await db.execute(
                _sql_text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": str(project_id)},
            )).first()
            if _org_row:
                price_map = await UnitPriceService.get_price_map(db, _org_row[0])
                labor_ratio_map = await UnitPriceService.get_labor_ratio_map(
                    db, _org_row[0])
                productivity_map = await UnitPriceService.get_productivity_map(
                    db, _org_row[0])
                labor_unit_price = await UnitPriceService.get_labor_unit_price(
                    db, _org_row[0])

        # 別途計上の直接入力値を単価マスタの上に重ねる（2026-08-12 G-2）。
        # 行に入れた値が勝つ＝自動・マスタの値は既定であって固定ではない
        _add_price_over, _add_ratio_over, _add_prod_over = additional_overrides(
            summary.get("additional_items"))
        price_map = {**price_map, **_add_price_over}
        labor_ratio_map = {**labor_ratio_map, **_add_ratio_over}
        productivity_map = {**productivity_map, **_add_prod_over}

        # Workbook 作成
        wb = Workbook()
        ws = wb.active
        ws.title = "内訳書"

        # 列幅設定
        for col, width in COL_WIDTHS.items():
            ws.column_dimensions[col].width = width

        # 金額が出ない行（単価未登録＋単価0円）の数。最後にまとめて出す
        missing_price_count = 0
        # 階高が未設定の行の数（2026-08-03 段階3-2）。単価未設定とは別に数える
        # ＝直し方が違うので、混ぜると「直したのに件数が減らない」に見える
        height_missing_count = 0
        # 金額は出るのに労務比率が入っていない行の数（2026-08-03 段階3-5）。
        # 1 件でもあれば労務費合計が欠けるので、法定福利費は計上しない
        labor_ratio_missing_count = 0
        # 労務比率が入っている行の数。0 なら労務費合計そのものが存在しない
        labor_ratio_rows = 0
        # 比率が欠けている行の **単価が当たったキー**（＝そこへ入れれば直る行）。
        # 比率はフォールバックしないため、件数だけ出しても人は直せない
        labor_ratio_missing_keys: list[str] = []
        # --- 歩掛（2026-08-12 G-3）---
        # 歩掛は入っているが労務単価（円/人日）が未設定の行数。労務比率未設定とは
        # **別に数える**（直す場所が違う＝単価マスタの「労務単価」1行）
        labor_unit_price_missing_count = 0
        # 歩掛で労務費を出した行 / 労務比率で出した行。どちらの式で出したかを申告する
        productivity_basis_rows = 0
        ratio_basis_rows = 0
        # 歩掛を採ったため労務比率を使わなかった行（黙って無視しない）
        labor_ratio_ignored_count = 0
        # 歩掛式の行番号。労務単価の行は最後に出すため、J 列の式は
        # その行番号が確定してから **後から** 書き込む（下の「第2走査」）
        productivity_rows: list[int] = []

        def put_price(target_row: int, item_key, note_suffix: str = "",
                      extra_notes: tuple[str, ...] = ()) -> bool:
            """F 列に単価を入れる。金額が出ない単価なら赤地＋備考で明示し、True を返す

            未設定・0円の行は金額が 0 円で小計に入るため、セルを見ただけで
            「手入力待ち／入力ミス」と分かる状態にする（空欄のままだと見落とす）

            item_key は文字列（単一キー）と候補キーの list の両方を受ける。
            list の場合は先頭（最も具体的なキー）から順に引き、最初に当たった単価を使う
            ＝新しい軸を足しても旧キーで登録済みの単価がそのまま効く。
            note_suffix は「どのキーで当たったか」を備考へ添えるための文字列で、
            部位別の単価を入れたつもりが一般単価に落ちている状態を黙って通さない。
            extra_notes は単価以外の警告（階高未設定など）で、単価の状態に関わらず
            必ず備考に残す＝単価が入っている行でも入力漏れが隠れない。

            労務費（2026-08-03 段階3-5）も同時に書く。比率は **単価が当たったキーの行**
            のものを使う（別の単価の内訳を推測で当てはめない）。
            比率が未設定なら I 列は空欄のままにし、J 列の式は自動的に空欄を返す。
            """
            nonlocal missing_price_count, labor_ratio_missing_count, labor_ratio_rows
            nonlocal labor_ratio_missing_keys, labor_unit_price_missing_count
            nonlocal productivity_basis_rows, ratio_basis_rows, labor_ratio_ignored_count
            candidates = [item_key] if isinstance(item_key, str) else list(item_key)
            price, _matched = resolve_price(price_map, candidates)
            cell = ws.cell(row=target_row, column=6, value=price)
            cell.alignment = RIGHT_ALIGN
            note = price_issue_note(price)
            notes: list[str] = []
            if note is not None:
                missing_price_count += 1
                cell.fill = MISSING_PRICE_FILL
                cell.font = MISSING_PRICE_FONT
                notes.append(note)
            elif note_suffix:
                notes.append(note_suffix)

            # --- 労務費（段階3-5）---
            # 単価が引けなかった行（金額 0 円）は労務費も出ない。その行は既に
            # 「単価未設定」で警告済みなので、労務比率の警告を重ねない
            # （同じ1つの入力漏れが2件に数えられ、直しても件数が合わなくなる）
            # 判定は labor_fields に一本化する（画面プレビューと同じ関数）。
            # ここで別の条件を書くと「Excel は警告するが画面は出さない」が起きる。
            # 金額そのものは Excel の式（J列）が持つので quantity は渡さない
            labor = labor_fields(price, None, _matched, labor_ratio_map,
                                 productivity_map, labor_unit_price)
            ratio_cell = ws.cell(row=target_row, column=LABOR_RATIO_COL,
                                 value=labor["labor_ratio"])
            ratio_cell.alignment = RIGHT_ALIGN

            # --- 歩掛（2026-08-12 G-3）---
            # 歩掛のある行は K/L を書く。単価未設定の行でも人工数は出す
            # （人工は数量と歩掛だけで決まり、単価の入力状況に左右されない）
            if labor["productivity"] is not None:
                ws.cell(row=target_row, column=PRODUCTIVITY_COL,
                        value=labor["productivity"]).alignment = RIGHT_ALIGN
                ws.cell(row=target_row, column=MAN_DAYS_COL,
                        value=_man_days_formula(target_row)).alignment = RIGHT_ALIGN
            if labor["labor_basis"] == "productivity":
                # J 列の式は労務単価の行番号が要る＝この時点ではまだ確定しない。
                # 行番号だけ覚えて、末尾で labor_unit_price 行を出してから書く
                productivity_rows.append(target_row)
                productivity_basis_rows += 1
                if labor["labor_unit_price_missing"]:
                    labor_unit_price_missing_count += 1
                if labor["labor_ratio_ignored"]:
                    labor_ratio_ignored_count += 1
                    notes.append(LABOR_RATIO_IGNORED_NOTE)
            elif labor["labor_basis"] == "ratio":
                ratio_basis_rows += 1

            if labor["labor_ratio_missing"]:
                labor_ratio_missing_count += 1
                # どの行へ入れれば直るか（＝単価が当たったキー）を集めておく。
                # 比率はフォールバックしないので、これを言えないと利用者は
                # 約400行のカタログから当たりキーを自力で探すことになる
                if labor.get("labor_ratio_key"):
                    labor_ratio_missing_keys.append(labor["labor_ratio_key"])
                # 備考（H列）には書かない。全行に同じ文が並ぶと本当に見るべき
                # 警告（単価未設定・階高未設定）が埋もれる。
                # 単価未設定と同じ「悪い」書式で空欄を塗り、件数と当たりキーは
                # 冒頭サマリ・法定福利費の行にまとめて出す
                ratio_cell.fill = MISSING_PRICE_FILL
                ratio_cell.font = MISSING_PRICE_FONT
            if labor["labor_computable"]:
                labor_ratio_rows += 1
            if labor["labor_basis"] != "productivity":
                # 比率セルが空欄なら空欄を返す（_labor_cost_formula の IF(比率="") ）。
                # ⚠ Excel は空白セル×数値を #VALUE! にせず **0 にする**ので、
                #   IFERROR 方式では 0 円の労務費が出てしまう。IF で先に空欄を見ること
                #   （理由の詳細はこのファイル冒頭の「労務費の式」ブロック）
                ws.cell(row=target_row, column=LABOR_AMOUNT_COL,
                        value=_labor_cost_formula(target_row)).alignment = RIGHT_ALIGN

            notes.extend(n for n in extra_notes if n)
            if notes:
                ws.cell(row=target_row, column=8,
                        value=" / ".join(notes)).alignment = LEFT_ALIGN
            return note is not None

        def fallback_note(row_data: dict) -> str:
            """部位別の単価が無く、旧キー（部位を問わない単価）に落ちた行の注記

            落ちたこと自体は正常な動作（登録済みの単価が無効にならないための仕組み）。
            ただし黙って一般単価を使うと「柱の単価を入れたのに効いていない」に気づけないため、
            どのキーで当たったかを備考に出す。
            """
            candidates = row_data.get("item_key_candidates") or []
            if len(candidates) <= 1:
                return ""
            _price, matched = resolve_price(price_map, candidates)
            if matched is None or matched == candidates[0]:
                return ""
            return f"単価は「{matched}」を適用（より細かい区分の単価は未登録）"

        row = 1

        # === タイトル ===
        # 数量の基準はタイトルへ併記（2026-08-10 P0）。この紙がどちらの図面から
        # 拾った数字かを1行目で言い切る＝組（元請）と職人の取り違え防止。
        # 独立行にしない理由: この帳票は行構成が檀社長フォーマットの契約（上の SUMMARY_ROW 註）
        title_cell = ws.cell(row=row, column=1, value=f"型枠工事 内訳書【{basis_title}】")
        title_cell.font = TITLE_FONT
        title_cell.alignment = CENTER_ALIGN
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=LAST_COL)
        row += 1

        # === プロジェクト名 + 出力日 ===
        ws.cell(row=row, column=1, value=f"プロジェクト: {project_name or '(未指定)'}").alignment = LEFT_ALIGN
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
        ws.cell(row=row, column=6, value=f"出力日: {datetime.now().strftime('%Y-%m-%d')}").alignment = RIGHT_ALIGN
        ws.merge_cells(start_row=row, start_column=6, end_row=row, end_column=LAST_COL)
        row += 1

        # 空行
        row += 1

        # === ヘッダー行 ===
        # 労務比率・うち労務費は **末尾へ足す**（既存の A〜H の位置を動かさない）。
        # 「うち」＝金額の内数であることを見出しで言い切る（金額に足す列ではない）
        headers = ["記号", "名称", "品質・寸法", "数量", "単位", "単価", "金額", "備考",
                   "労務比率", "うち労務費", PRODUCTIVITY_HEADER, MAN_DAYS_HEADER]
        for col_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=row, column=col_idx, value=h)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.border = BORDER
            cell.alignment = CENTER_ALIGN
        row += 1

        # === 大区分: 型枠工事 ===
        section_cell = ws.cell(row=row, column=2, value="型枠工事")
        section_cell.font = SECTION_FONT
        section_cell.alignment = LEFT_ALIGN
        for col_idx in range(1, LAST_COL + 1):
            ws.cell(row=row, column=col_idx).border = BORDER
            ws.cell(row=row, column=col_idx).fill = SECTION_FILL
        row += 1

        # === コア型枠: 階見出し → 部位別の行 → 階小計 ===
        #
        # 階の情報がある行は「階ごとにまとめて、階小計を挟む」形で出す。
        # 階が無い行（旧形式の summary）は見出しも階小計も出さない
        # ＝出力は段階3-1 以前とまったく同じ形になる。
        subtotal_rows = []  # 各セクション小計行を追跡（総合計の金額で参照）
        # 面積（m²）で数えるセクションの小計行だけを別に持つ。
        # 総合計の数量列（D）はこちらだけを足す。
        # 旧実装は subtotal_rows[:2] を「コア型枠＋特殊型枠」と決め打ちしていたが、
        # 特殊型枠が無い案件では 2 番目が補助項目（単位 m や箇所）になっていた。
        # 現状は補助項目の小計に D 値を書いていないため合計は偶然合っていたが、
        # 単位の違う小計を面積合計へ足す形が残っていること自体が事故待ちなので直す
        area_subtotal_rows: list[int] = []

        core_missing = 0
        # 数量が入っている行（重複計上を避けるため、見出し・小計の行は含めない）
        data_rows: list[int] = []
        floor_subtotal_rows: list[int] = []  # 階小計行
        # 階の情報を持つ行が1つでもあるか。無いなら見出しも階小計も出さない
        has_floor = any(r.get("floor_id") for r in breakdown_rows)

        for floor_label, floor_rows in group_rows_by_floor(breakdown_rows, has_floor):
            if floor_label is not None:
                # 階の見出し行
                ws.cell(row=row, column=2, value=floor_label).font = FLOOR_FONT
                ws.cell(row=row, column=2).alignment = LEFT_ALIGN
                for col in range(1, LAST_COL + 1):
                    ws.cell(row=row, column=col).border = BORDER
                    ws.cell(row=row, column=col).fill = FLOOR_FILL
                row += 1

            floor_data_rows: list[int] = []
            for item in floor_rows:
                name, spec = row_name_and_spec(item)
                ws.cell(row=row, column=1,
                        value=item.get("floor_name") or "").alignment = CENTER_ALIGN
                ws.cell(row=row, column=2, value=name).alignment = LEFT_ALIGN
                ws.cell(row=row, column=3, value=spec).alignment = LEFT_ALIGN
                ws.cell(row=row, column=4,
                        value=item.get("formwork_area", 0)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
                ws.cell(row=row, column=7,
                        value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
                ws.cell(row=row, column=8, value="").alignment = LEFT_ALIGN
                # 階高未設定は単価の状態と関係なく必ず備考へ出す（2026-08-03 段階3-2）。
                # 単価が入っている行でも、その単価は階高区分の単価ではない
                height_notes: tuple[str, ...] = ()
                if item.get("support_height_missing"):
                    height_missing_count += 1
                    height_notes = (SUPPORT_HEIGHT_UNSET_NOTE,)
                # マスタ→未登録は赤地＋「単価未設定」（H 列）で明示。
                # 登録済みでも旧キー（部位を問わない単価）に落ちた場合は備考でその旨を出す
                if put_price(row, item.get("item_key_candidates") or [item.get("item_key")],
                             note_suffix=fallback_note(item), extra_notes=height_notes):
                    core_missing += 1

                for col_idx in range(1, LAST_COL + 1):
                    ws.cell(row=row, column=col_idx).border = BORDER

                floor_data_rows.append(row)
                row += 1

            data_rows.extend(floor_data_rows)

            # 階小計行（階の情報がある場合のみ）
            if floor_label is not None and floor_data_rows:
                ws.cell(row=row, column=2, value=f"{floor_label} 小計").font = FLOOR_FONT
                ws.cell(row=row, column=2).alignment = LEFT_ALIGN
                d_first, d_last = floor_data_rows[0], floor_data_rows[-1]
                ws.cell(row=row, column=4,
                        value=_sum_range("D", d_first, d_last)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
                ws.cell(row=row, column=7,
                        value=_sum_range("G", d_first, d_last)).alignment = RIGHT_ALIGN
                # 労務費（段階3-5）。SUM は空文字（比率未設定の行）を無視するので、
                # 未設定の行があっても壊れず「その行のぶんだけ欠けた合計」になる。
                # 欠けていること自体は件数で別に警告する（黙って過小にしない）
                ws.cell(row=row, column=LABOR_AMOUNT_COL,
                        value=_labor_sum_range(d_first, d_last)).alignment = RIGHT_ALIGN
                # 延べ人工（2026-08-12 G-3）。歩掛が1行も無ければ空欄
                ws.cell(row=row, column=MAN_DAYS_COL,
                        value=_man_days_sum_range(d_first, d_last)).alignment = RIGHT_ALIGN
                for col in range(1, LAST_COL + 1):
                    ws.cell(row=row, column=col).border = BORDER
                    ws.cell(row=row, column=col).fill = FLOOR_FILL
                floor_subtotal_rows.append(row)
                row += 1

        # コア型枠小計行
        if data_rows:
            # 階小計がある場合は **階小計だけ** を足す（データ行と階小計を同じ範囲で
            # SUM すると全部材を2回数えて総量が倍になる）
            if floor_subtotal_rows:
                area_formula = _sum_refs("D", floor_subtotal_rows)
                amount_formula = _sum_refs("G", floor_subtotal_rows)
                labor_formula = _labor_sum_refs(floor_subtotal_rows)
                man_days_formula = _man_days_sum_refs(floor_subtotal_rows)
            else:
                area_formula = _sum_range("D", data_rows[0], data_rows[-1])
                amount_formula = _sum_range("G", data_rows[0], data_rows[-1])
                labor_formula = _labor_sum_range(data_rows[0], data_rows[-1])
                man_days_formula = _man_days_sum_range(data_rows[0], data_rows[-1])
            ws.cell(row=row, column=2, value="型枠工事 小計").font = SECTION_FONT
            ws.cell(row=row, column=2).alignment = LEFT_ALIGN
            ws.cell(row=row, column=4, value=area_formula).alignment = RIGHT_ALIGN
            ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
            ws.cell(row=row, column=7, value=amount_formula).alignment = RIGHT_ALIGN
            ws.cell(row=row, column=LABOR_AMOUNT_COL,
                    value=labor_formula).alignment = RIGHT_ALIGN
            ws.cell(row=row, column=MAN_DAYS_COL,
                    value=man_days_formula).alignment = RIGHT_ALIGN
            core_notes = []
            if core_missing:
                core_notes.append(f"{PRICE_ISSUE_NOTE} {core_missing} 件")
            if height_missing_count:
                core_notes.append(
                    f"{SUPPORT_HEIGHT_UNSET_LABEL} {height_missing_count} 件")
            if labor_ratio_missing_count:
                core_notes.append(
                    f"{LABOR_RATIO_UNSET_NOTE} {labor_ratio_missing_count} 件")
            if core_notes:
                ws.cell(row=row, column=8,
                        value=" / ".join(core_notes)).alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
            subtotal_rows.append(row)
            area_subtotal_rows.append(row)   # 面積（m²）のセクション
            row += 1

            # 型枠の区分ごとの内訳（面ごとの区分・2026-11-11）。「別の行にする」区分を使っている案件だけ出す
            # （使っていない案件は今までと同じ形）。上の小計の内数なので、小計・合計の式には入れない
            for label, area in class_split_lines(breakdown_rows):
                ws.cell(row=row, column=2, value=label).alignment = LEFT_ALIGN
                ws.cell(row=row, column=4, value=area).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
                ws.cell(row=row, column=8, value=CLASS_SPLIT_NOTE).alignment = LEFT_ALIGN
                for col_idx in range(1, LAST_COL + 1):
                    ws.cell(row=row, column=col_idx).border = BORDER
                row += 1

        # === S1-C: 大区分: 特殊型枠 ===
        special_formwork = summary.get("special_formwork", []) or []
        if special_formwork:
            row += 1  # 空行
            section_cell = ws.cell(row=row, column=2, value="特殊型枠")
            section_cell.font = SECTION_FONT
            section_cell.alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = SECTION_FILL
            row += 1

            sp_start = row
            sp_missing = 0
            for item in special_formwork:
                ws.cell(row=row, column=2, value=item.get("label", "")).alignment = LEFT_ALIGN
                ws.cell(row=row, column=4, value=item.get("formwork_area", 0)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
                ws.cell(row=row, column=7, value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
                if put_price(row, f"SPECIAL:{item.get('type')}"):
                    sp_missing += 1
                for col_idx in range(1, LAST_COL + 1):
                    ws.cell(row=row, column=col_idx).border = BORDER
                row += 1
            sp_end = row - 1

            # 特殊型枠小計
            ws.cell(row=row, column=2, value="特殊型枠 小計").font = SECTION_FONT
            ws.cell(row=row, column=2).alignment = LEFT_ALIGN
            if sp_start <= sp_end:
                ws.cell(row=row, column=4,
                        value=_sum_range("D", sp_start, sp_end)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
                ws.cell(row=row, column=7,
                        value=_sum_range("G", sp_start, sp_end)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=LABOR_AMOUNT_COL,
                        value=_labor_sum_range(sp_start, sp_end)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=MAN_DAYS_COL,
                        value=_man_days_sum_range(sp_start, sp_end)).alignment = RIGHT_ALIGN
            if sp_missing:
                ws.cell(row=row, column=8,
                        value=f"{PRICE_ISSUE_NOTE} {sp_missing} 件").alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
            subtotal_rows.append(row)
            area_subtotal_rows.append(row)   # 面積（m²）のセクション
            row += 1

        # === S1-D: 大区分: 補助項目 ===
        auxiliary_items = summary.get("auxiliary_items", []) or []
        if auxiliary_items:
            row += 1  # 空行
            section_cell = ws.cell(row=row, column=2, value="補助項目")
            section_cell.font = SECTION_FONT
            section_cell.alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = SECTION_FILL
            row += 1

            aux_start = row
            aux_missing = 0
            for item in auxiliary_items:
                ws.cell(row=row, column=2, value=item.get("name", "")).alignment = LEFT_ALIGN
                # 根拠欄。人が上書きした行は「人が上書き（理由）／自動算出は N」になる
                # （文字列は auxiliary_items_service.override_basis が組み立てる唯一の出所）
                ws.cell(row=row, column=3, value=item.get("basis", "")).alignment = LEFT_ALIGN
                # 数量は **実効値**（上書きがあれば上書き値）。自動算出値は備考へ回す
                ws.cell(row=row, column=4, value=item.get("quantity", 0)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value=item.get("unit", "m²")).alignment = CENTER_ALIGN
                ws.cell(row=row, column=7, value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
                # 備考（H列）: 誰がいつ上書きしたか / 自動算出値が仮であること。
                # 元請へ出す紙の上で「この数量はどう決まったか」が黙らないようにする。
                # H列に直接書かず extra_notes に渡すのは、put_price が同じ列へ
                # 単価未設定の警告を書くため（直接書くと後から上書きされて消える）
                if put_price(row, f"AUX:{item.get('name')}",
                             extra_notes=(auxiliary_remark(item),)):
                    aux_missing += 1
                for col_idx in range(1, LAST_COL + 1):
                    ws.cell(row=row, column=col_idx).border = BORDER
                row += 1
            aux_end = row - 1

            ws.cell(row=row, column=2, value="補助項目 小計").font = SECTION_FONT
            ws.cell(row=row, column=2).alignment = LEFT_ALIGN
            if aux_start <= aux_end:
                ws.cell(row=row, column=7,
                        value=_sum_range("G", aux_start, aux_end)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=LABOR_AMOUNT_COL,
                        value=_labor_sum_range(aux_start, aux_end)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=MAN_DAYS_COL,
                        value=_man_days_sum_range(aux_start, aux_end)).alignment = RIGHT_ALIGN
            if aux_missing:
                ws.cell(row=row, column=8,
                        value=f"{PRICE_ISSUE_NOTE} {aux_missing} 件").alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
            subtotal_rows.append(row)
            row += 1

        # === S1-E: 大区分: 打込み金物手間 ===
        embedded_hardware = summary.get("embedded_hardware", []) or []
        hardware_with_qty = [h for h in embedded_hardware if h.get("quantity", 0) > 0]
        if hardware_with_qty:
            row += 1  # 空行
            section_cell = ws.cell(row=row, column=2, value="打込み金物手間")
            section_cell.font = SECTION_FONT
            section_cell.alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = SECTION_FILL
            row += 1

            hw_start = row
            hw_missing = 0
            for item in hardware_with_qty:
                ws.cell(row=row, column=2, value=item.get("type", "")).alignment = LEFT_ALIGN
                ws.cell(row=row, column=4, value=item.get("quantity", 0)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="箇所").alignment = CENTER_ALIGN
                ws.cell(row=row, column=7, value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
                if put_price(row, f"HW:{item.get('type')}"):
                    hw_missing += 1
                for col_idx in range(1, LAST_COL + 1):
                    ws.cell(row=row, column=col_idx).border = BORDER
                row += 1
            hw_end = row - 1

            ws.cell(row=row, column=2, value="金物手間 小計").font = SECTION_FONT
            ws.cell(row=row, column=2).alignment = LEFT_ALIGN
            if hw_start <= hw_end:
                ws.cell(row=row, column=7,
                        value=_sum_range("G", hw_start, hw_end)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=LABOR_AMOUNT_COL,
                        value=_labor_sum_range(hw_start, hw_end)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=MAN_DAYS_COL,
                        value=_man_days_sum_range(hw_start, hw_end)).alignment = RIGHT_ALIGN
            if hw_missing:
                ws.cell(row=row, column=8,
                        value=f"{PRICE_ISSUE_NOTE} {hw_missing} 件").alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
            subtotal_rows.append(row)
            row += 1

        # === 別途計上（人が足した自由行・2026-08-12 G-2）===
        # 行が1つも無ければセクションごと出さない＝既存案件の出力は1行も動かない
        additional_items = valid_additional_items(summary.get("additional_items"))
        if additional_items:
            row += 1  # 空行
            section_cell = ws.cell(row=row, column=2, value=ADDITIONAL_SECTION_TITLE)
            section_cell.font = SECTION_FONT
            section_cell.alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = SECTION_FILL
            row += 1

            add_start = row
            add_missing = 0
            for item in additional_items:
                ws.cell(row=row, column=2, value=item.get("name", "")).alignment = LEFT_ALIGN
                ws.cell(row=row, column=3, value=item.get("spec", "")).alignment = LEFT_ALIGN
                ws.cell(row=row, column=4, value=item.get("quantity", 0)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value=additional_unit(item)).alignment = CENTER_ALIGN
                ws.cell(row=row, column=7, value=f"=IFERROR(D{row}*F{row},0)").alignment = RIGHT_ALIGN
                # 単価・労務比率は price_map / labor_ratio_map へ重ねた直接入力値が
                # 当たる。未入力なら単価マスタの ADD:{名称}、それも無ければ
                # 単価未設定として赤地＋件数に入る（他セクションと同じ扱い）
                if put_price(row, additional_item_key(item),
                             extra_notes=(str(item.get("remark", "") or ""),)):
                    add_missing += 1
                for col_idx in range(1, LAST_COL + 1):
                    ws.cell(row=row, column=col_idx).border = BORDER
                row += 1
            add_end = row - 1

            ws.cell(row=row, column=2, value=ADDITIONAL_SUBTOTAL_LABEL).font = SECTION_FONT
            ws.cell(row=row, column=2).alignment = LEFT_ALIGN
            if add_start <= add_end:
                ws.cell(row=row, column=7,
                        value=_sum_range("G", add_start, add_end)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=LABOR_AMOUNT_COL,
                        value=_labor_sum_range(add_start, add_end)).alignment = RIGHT_ALIGN
                ws.cell(row=row, column=MAN_DAYS_COL,
                        value=_man_days_sum_range(add_start, add_end)).alignment = RIGHT_ALIGN
            if add_missing:
                ws.cell(row=row, column=8,
                        value=f"{PRICE_ISSUE_NOTE} {add_missing} 件").alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
                ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
            # 金額（G）の総合計には入れる。面積（D）の合計には入れない
            # ＝単位が m / ヶ所 / 本 と混在するため（補助項目・金物手間と同じ扱い）
            subtotal_rows.append(row)
            row += 1

        # === 総合計行（全セクション小計の合算）===
        row += 1  # 空行
        total_cell = ws.cell(row=row, column=2, value=report_state["quantity_label"])
        total_cell.font = Font(name="游ゴシック", bold=True, size=12)
        total_cell.alignment = LEFT_ALIGN
        if subtotal_rows:
            # 数量（D列）: 型枠系小計のみ合算（補助項目・金物手間は単位が異なるため除外）
            # 単位が m² のセクション（コア型枠・特殊型枠）の小計だけを足す。
            # 補助項目（m）・打込み金物手間（箇所）は単位が違うので面積合計に入れない
            area_refs = [f"D{r}" for r in area_subtotal_rows]
            if area_refs:
                ws.cell(row=row, column=4, value=f"={'+'.join(area_refs)}").alignment = RIGHT_ALIGN
                ws.cell(row=row, column=5, value="m²").alignment = CENTER_ALIGN
            # 金額（G列）: 全セクション小計を合算
            ws.cell(row=row, column=7,
                    value=_sum_refs("G", subtotal_rows)).alignment = RIGHT_ALIGN
            # うち労務費（J列・段階3-5）: 全セクション小計を合算＝法定福利費の課税標準。
            # **金額の内数**なので、合計金額（G）には足さない
            ws.cell(row=row, column=LABOR_AMOUNT_COL,
                    value=_labor_sum_refs(subtotal_rows)).alignment = RIGHT_ALIGN
            # 延べ人工の総合計（人日）。安全衛生経費の「建設技能者にかかる分」
            # （延べ人工数 × 単価 ÷ 耐用年数）を人が積み上げるときの土台にもなる
            ws.cell(row=row, column=MAN_DAYS_COL,
                    value=_man_days_sum_refs(subtotal_rows)).alignment = RIGHT_ALIGN
        # 合計の横に必ず未設定件数を併記する。合計だけ見て「これが総額」と読まれるのを防ぐ
        total_notes = _total_notes(missing_price_count, height_missing_count,
                                   labor_ratio_missing_count,
                                   labor_unit_price_missing_count)
        if report_state["is_draft"]:
            # 件数・古い保存値の説明は固定の冒頭欄へ。狭い備考欄では参照先を明記する。
            total_notes = "／".join(filter(None, ["未確定（詳細は冒頭）", total_notes]))
        if total_notes:
            ws.cell(row=row, column=8, value=total_notes).alignment = LEFT_ALIGN
            if report_state["is_draft"]:
                ws.cell(row=row, column=8).alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
                ws.row_dimensions[row].height = 16 * max(1, (len(total_notes) + 9) // 10)
        for col_idx in range(1, LAST_COL + 1):
            ws.cell(row=row, column=col_idx).border = BORDER
            ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
        grand_total_row = row
        row += 1

        # === 法定福利費（2026-07-29 フェーズ4-3 / 2026-08-03 段階3-5 で労務費ベースへ）===
        #
        # 旧: =IFERROR(合計金額 × F, 0)。材料費・経費を含む **総額** に率を掛けていた。
        #     標準見積書の作法は「労務費 × 法定保険料率」で、総額ベースでは過大に出る。
        #     さらに率が未入力なら 0 円が「合計（法定福利費込み）」へ黙って入っていた。
        # 新: 数量欄に労務費合計（J列の合計）を置き、単価欄に率を入れて掛ける
        #     ＝紙の上で「何に率を掛けたか」が読み取れる（数量 × 単価 = 金額 のまま）。
        #
        # 出せない場合は **空欄＋注記**（0 円で合計に入れない）。出せないのは2通り:
        #   labor_blocked … 労務比率（または歩掛のある行の労務単価）が未設定 /
        #                   算出できた行が1つも無い ＝労務費合計そのものが欠けている。
        #                   人が単価マスタで直す
        #   率が未入力    … Excel を開いた人がその場で入れる値なので、
        #                   数式側で IF(F="" , "" , …) にして 0 を出さない
        labor_blocked = is_labor_blocked(labor_ratio_missing_count, labor_ratio_rows,
                                         labor_unit_price_missing_count)
        ws.cell(row=row, column=2, value=LEGAL_WELFARE_LABEL).alignment = LEFT_ALIGN
        welfare_notes: list[str] = []
        if labor_blocked:
            ws.cell(row=row, column=3,
                    value=LEGAL_WELFARE_BLOCKED_BASIS).alignment = LEFT_ALIGN
            # 金額欄・数量欄・単価欄はいずれも空欄のまま（数式を入れない）。
            # 率だけ入れれば数字が出る状態にすると、欠けた労務費に率を掛けた
            # 過小な金額が「法定福利費」として通る
            # 止まっている理由ごとに文言を分ける（2026-08-12 G-3）。
            # 労務単価が原因のときに「労務比率を入力してください」と出すと、
            # 入れても直らない場所を製品が名指しすることになる
            if labor_unit_price_missing_count:
                welfare_notes.append(
                    f"{LABOR_UNIT_PRICE_UNSET_NOTE}（歩掛のある "
                    f"{labor_unit_price_missing_count} 行）"
                    "— 単価マスタの「労務単価」に円/人日を入力すると計上されます")
            if labor_ratio_missing_count or not labor_unit_price_missing_count:
                welfare_notes.append(
                    f"{LABOR_RATIO_UNSET_NOTE}"
                    + (f" {labor_ratio_missing_count} 件"
                       if labor_ratio_missing_count else "")
                    + "（単価マスタの労務比率または歩掛を入力すると計上されます）")
                # どの行へ入れれば直るかを紙の上に出す。件数だけでは、比率が
                # フォールバックしない以上、利用者が当たりキーを突き止められない
                hint = labor_ratio_hint(labor_ratio_missing_keys)
                if hint:
                    welfare_notes.append(hint)
        else:
            ws.cell(row=row, column=3, value=LEGAL_WELFARE_BASIS).alignment = LEFT_ALIGN
            # 数量 = 労務費合計（円）。率を掛ける相手を紙の上に出す
            ws.cell(row=row, column=4,
                    value=f"={LABOR_AMOUNT_LETTER}{grand_total_row}").alignment = RIGHT_ALIGN
            ws.cell(row=row, column=5, value="円").alignment = CENTER_ALIGN
            ws.cell(row=row, column=6, value=None).alignment = RIGHT_ALIGN
            ws.cell(row=row, column=7,
                    value=f'=IF(F{row}="","",D{row}*F{row})').alignment = RIGHT_ALIGN
            welfare_notes.append(LEGAL_WELFARE_RATE_NOTE)
        ws.cell(row=row, column=8,
                value=" / ".join(welfare_notes)).alignment = LEFT_ALIGN
        for col_idx in range(1, LAST_COL + 1):
            ws.cell(row=row, column=col_idx).border = BORDER
        welfare_row = row
        row += 1

        # === 安全衛生経費（2026-08-12 G-3）===
        #
        # 法定福利費と違い、率を掛ける相手は **工事金額**（労務費ではない）。
        # 国土交通省の作成手順が示す簡便法が
        #   工事金額 ×（1年間に店社で支出した安全衛生経費の総額 ÷ 1年間の売上高）
        # であるため。相手が違うので行を分け、課税標準を紙の上に出す。
        #
        # 労務費が出せない（labor_blocked）状態でも **この行は出す**。
        # 工事金額は労務比率と無関係に出ているので、率さえ入れれば正しく出る
        # ＝法定福利費の欠けに巻き込んで黙らせない。
        ws.cell(row=row, column=2, value=SAFETY_COST_LABEL).alignment = LEFT_ALIGN
        ws.cell(row=row, column=3, value=SAFETY_COST_BASIS).alignment = LEFT_ALIGN
        # 数量 = 工事金額（円）。率を掛ける相手を紙の上に出す
        ws.cell(row=row, column=4, value=f"=G{grand_total_row}").alignment = RIGHT_ALIGN
        ws.cell(row=row, column=5, value="円").alignment = CENTER_ALIGN
        ws.cell(row=row, column=6, value=None).alignment = RIGHT_ALIGN
        # 率が空欄なら空欄を返す（Excel は空白×数値を 0 にするので IF で先に見る）
        ws.cell(row=row, column=7,
                value=f'=IF(F{row}="","",D{row}*F{row})').alignment = RIGHT_ALIGN
        ws.cell(row=row, column=8, value=SAFETY_COST_RATE_NOTE).alignment = LEFT_ALIGN
        for col_idx in range(1, LAST_COL + 1):
            ws.cell(row=row, column=col_idx).border = BORDER
        safety_row = row
        row += 1

        # 合計（法定福利費込み）。計上できていないときに「込み」と名乗らせない
        final_label = TOTAL_WITHOUT_WELFARE_LABEL if labor_blocked else TOTAL_WITH_WELFARE_LABEL
        if report_state["is_partial"]:
            final_label = final_label.replace("合計", "計算済み小計")
        ws.cell(row=row, column=2,
                value=final_label).font = Font(
                    name="游ゴシック", bold=True, size=12)
        ws.cell(row=row, column=2).alignment = LEFT_ALIGN
        # SUM は空欄・文字列を無視する。率が未入力（G が空文字）でも #VALUE! にならず、
        # 「法定福利費ぶんだけ入っていない合計」が出る
        ws.cell(row=row, column=7,
                value=f"=SUM(G{grand_total_row},G{welfare_row},G{safety_row})"
                ).alignment = RIGHT_ALIGN
        ws.cell(row=row, column=LABOR_AMOUNT_COL,
                value=f"={LABOR_AMOUNT_LETTER}{grand_total_row}").alignment = RIGHT_ALIGN
        ws.cell(row=row, column=MAN_DAYS_COL,
                value=f"={MAN_DAYS_LETTER}{grand_total_row}").alignment = RIGHT_ALIGN
        if total_notes:
            ws.cell(row=row, column=8, value=total_notes).alignment = LEFT_ALIGN
            if report_state["is_draft"]:
                ws.cell(row=row, column=8).alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
                ws.row_dimensions[row].height = 16 * max(1, (len(total_notes) + 9) // 10)
        for col_idx in range(1, LAST_COL + 1):
            ws.cell(row=row, column=col_idx).border = BORDER
            ws.cell(row=row, column=col_idx).fill = TOTAL_FILL
        row += 1

        # === 労務単価（歩掛式の一部・2026-08-12 G-3）===
        #
        # 品目の行ではなく **式のパラメータ**なので、合計より下に置く
        # （合計の内側に置くと、金額の無い行が工事の項目として読まれる）。
        # 歩掛のある行の J 列はこのセルを絶対参照する＝ここを書き換えれば
        # 労務費が全行で計算し直される（率を F 列へ入れる作法と同じ）。
        # 歩掛の行が1つも無い案件では出さない（使わないパラメータを紙に載せない）。
        labor_rate_row = None
        if productivity_rows:
            row += 1  # 空行
            ws.cell(row=row, column=2,
                    value=LABOR_UNIT_PRICE_LABEL).alignment = LEFT_ALIGN
            ws.cell(row=row, column=3,
                    value=LABOR_UNIT_PRICE_BASIS).alignment = LEFT_ALIGN
            rate_cell = ws.cell(row=row, column=6, value=labor_unit_price)
            rate_cell.alignment = RIGHT_ALIGN
            notes_rate = [LABOR_UNIT_PRICE_NOTE]
            if labor_unit_price is None:
                # 単価未設定と同じ「悪い」書式。ここが空だと歩掛をいくら入れても
                # 労務費が 1 円も出ない＝最も直すべき1セル
                rate_cell.fill = MISSING_PRICE_FILL
                rate_cell.font = MISSING_PRICE_FONT
                notes_rate.insert(0, LABOR_UNIT_PRICE_UNSET_HINT)
            ws.cell(row=row, column=5, value="円/人日").alignment = CENTER_ALIGN
            ws.cell(row=row, column=8,
                    value=" / ".join(notes_rate)).alignment = LEFT_ALIGN
            for col_idx in range(1, LAST_COL + 1):
                ws.cell(row=row, column=col_idx).border = BORDER
            labor_rate_row = row
            row += 1

        # === 第2走査: 歩掛の行の労務費（J列）===
        # 労務単価の行番号が確定してから書く。行を書きながらでは、まだ存在しない
        # 行を参照する式になる（openpyxl は書けてしまい、Excel で #REF! になる）
        if labor_rate_row is not None:
            for target_row in productivity_rows:
                ws.cell(row=target_row, column=LABOR_AMOUNT_COL,
                        value=_labor_cost_by_man_days_formula(
                            target_row, labor_rate_row)).alignment = RIGHT_ALIGN

        # === 冒頭サマリ（件数が確定してから書く。行位置は固定なのでレイアウトは動かない）===
        # 未設定が 0 件なら何も書かない＝「警告が出ていない＝全行に単価が入っている」と読める。
        # 階高未設定も同じ1セルに足す（行を増やすと以降のレイアウトが全部ずれる）
        summary_parts: list[str] = [report_state["label"] + "：" + report_state["notice"]]
        if excluded_members:
            summary_parts[0] += "（理由は「計算対象外」シート）"
        # 積算の扱い（案件の積算の設定と小口の扱い・2026-11-11）。保存数量の読み出しが案件の設定から作る
        summary_parts.extend(calc_result.get("calculation_rule_notes") or calculation_rule_notes(None))
        if missing_price_count:
            summary_parts.append(
                f"⚠ {PRICE_ISSUE_NOTE} {missing_price_count} 件 "
                f"— 該当行の金額は 0 円で小計・合計に入っています（単価マスタを登録してください）")
        if height_missing_count:
            summary_parts.append(
                f"⚠ {SUPPORT_HEIGHT_UNSET_LABEL} {height_missing_count} 件 "
                f"— 支保工の階高区分が単価に効いていません（階の設定に階高を入力してください）。"
                f"{support_height_bands_note()}")
        # 労務比率（段階3-5）。件数が 0 でも「1行も入っていない」なら出す
        # ＝法定福利費が空欄である理由が冒頭で分かる（黙って欠けた合計にしない）
        if labor_blocked:
            # 労務単価が原因のぶんは先に、別の文で出す（2026-08-12 G-3）。
            # 直す場所が「単価マスタの労務単価 1 行」で、比率とは違うため
            if labor_unit_price_missing_count:
                summary_parts.append(
                    f"⚠ {LABOR_UNIT_PRICE_UNSET_NOTE}（歩掛のある "
                    f"{labor_unit_price_missing_count} 行）— {LABOR_UNIT_PRICE_UNSET_HINT}")
            if labor_ratio_missing_count or not labor_unit_price_missing_count:
                # 比率はフォールバックしない＝「部位共通に入れれば全部に効く」は成り立たない。
                # 当たりキーを名指しできないと、利用者は約400行のカタログから自力で
                # 探すことになる（2026-08-03 段階3 是正）
                hint = labor_ratio_hint(labor_ratio_missing_keys)
                summary_parts.append(
                    f"⚠ {LABOR_RATIO_UNSET_NOTE}"
                    + (f" {labor_ratio_missing_count} 件 " if labor_ratio_missing_count
                       else " ")
                    + "— 労務費が出せないため法定福利費を計上していません"
                    "（管理画面の単価マスタで各単価の労務比率または歩掛を入力してください）"
                    + (f" {hint}" if hint else ""))
        # どの式で労務費を出したか（2026-08-12 G-3）。警告ではないので ⚠ を付けない。
        # 混在（歩掛の行と労務比率の行が並ぶ）は入力の途中では普通に起きるため、
        # 「どちらで出したか」を紙の上で必ず読めるようにする
        if productivity_basis_rows:
            basis_note = (f"労務費の算出: 歩掛 {productivity_basis_rows} 行"
                          + (f" / 労務比率 {ratio_basis_rows} 行"
                             if ratio_basis_rows else ""))
            if labor_ratio_ignored_count:
                basis_note += (f"（うち {labor_ratio_ignored_count} 行は労務比率も"
                               "入力済みですが、制度の式である歩掛を採用）")
            summary_parts.append(basis_note)
        if summary_parts:
            summary = ws.cell(
                row=SUMMARY_ROW, column=1, value="\n".join(summary_parts))
            # 赤地は **警告があるときだけ**。算出方法の申告（歩掛 N 行）だけの場合に
            # 赤く塗ると、直すところが無いのに「何か間違っている」と読まれる
            if report_state["is_draft"] or missing_price_count or height_missing_count or labor_blocked:
                summary.font = MISSING_PRICE_FONT
                summary.fill = MISSING_PRICE_FILL
            summary.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            # 既存の行番号・式を維持し、状態と従来の単価警告を印刷時にも読める高さにする。
            ws.row_dimensions[SUMMARY_ROW].height = 16 * sum(max(1, (len(p) + 109) // 110) for p in summary_parts)
            ws.merge_cells(start_row=SUMMARY_ROW, start_column=1,
                           end_row=SUMMARY_ROW, end_column=LAST_COL)

        if excluded_members:
            excluded_ws = wb.create_sheet("計算対象外")
            excluded_ws.append([report_state["label"] + "：" + report_state["notice"]])
            excluded_ws.merge_cells("A1:E1")
            excluded_ws.append(["名称", "型", "階", "計算対象外の理由", "部材ID"])
            for member in excluded_members:
                excluded_ws.append([member.get("member_name", member.get("name", "")), member.get("member_type", member.get("type", "")),
                                    member.get("floor_name", ""), row_review_note(member),
                                    str(member.get("member_id", member.get("id", "")))])
            for letter, col_width in {"A": 24, "B": 16, "C": 16, "D": 85, "E": 40}.items():
                excluded_ws.column_dimensions[letter].width = col_width
            for cells in excluded_ws:
                for cell in cells:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
            excluded_ws.row_dimensions[1].height = 34
            for number, member in enumerate(excluded_members, 3):
                excluded_ws.row_dimensions[number].height = max(30, 16 * ((len(row_review_note(member)) + 39) // 40))

        append_quantity_review_sheet(wb, calc_result)
        append_watch_sheet(wb, calc_result)   # 確かめた項目と見落としの疑い（2026-11-12）
        append_work_zone_sheet(wb, calc_result)   # 工区ごとの小計（工区の決めごとがある案件だけ・板 T-K0）

        def finish() -> bytes:
            append_evidence_sheets(wb, calc_result)   # 値の根拠（2026-11-24・根拠の計画の段 2）
            output = io.BytesIO()
            wb.save(output)
            return output.getvalue()

        # 根拠の別紙は部材が多いと数秒かかる。書き出しの間、ほかの要求を止めない
        return await asyncio.to_thread(finish)

    @staticmethod
    async def rows(db: AsyncSession, project_id: UUID) -> dict:
        """内訳書と同じ行構成を JSON で返す（2026-07-30 フェーズ3-3 視覚トレーサビリティ）

        Excel と同じ QuantityReadService.read_project_quantities を唯一の出所にすることで、
        画面プレビューと出力Excelが恒久的に一致する（別集計を書くと必ず乖離する）。
        各行の member_ids により「内訳書の行 → 図面上のどの部材の積み上げか」を
        逆引きでき、職人が数量を目で検算できる状態を作る。

        member_ids が空の行は「部材の積み上げでない行」（補助項目・金物手間）で、
        traceable=False で明示する。数量の出所を曖昧にしない。

        unit_price_missing（2026-08-01 段階1-5）は「金額 0 円で合計に入る行」の印で、
        単価マスタ未登録だけでなく **単価 0 円で登録済み** も含む（price_issue_note）。
        0 を「登録済み」と数えると、0 円の行が塗りからも件数からも消えて
        本機能が防ごうとしている取りこぼしそのものが再発するため。
        どちらなのかは unit_price_note（"単価未設定" / "単価0円"）で区別する。
        Excel 側の赤地表示と同じ関数を共有し、画面と出力で見え方が食い違わないようにする。
        """
        # Excel と同じく保存値の読み取りのみ（画面を開いただけで数量が動かない）
        calc_result = await QuantityReadService.read_project_quantities(db, project_id)
        summary = calc_result.get("summary", {}) or {}

        price_map: dict = {}
        labor_ratio_map: dict = {}
        productivity_map: dict = {}
        labor_unit_price: float | None = None
        if db is not None:
            from sqlalchemy import text as _sql_text
            from src.services.unit_price_service import UnitPriceService
            _org_row = (await db.execute(
                _sql_text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": str(project_id)},
            )).first()
            if _org_row:
                price_map = await UnitPriceService.get_price_map(db, _org_row[0])
                labor_ratio_map = await UnitPriceService.get_labor_ratio_map(
                    db, _org_row[0])
                productivity_map = await UnitPriceService.get_productivity_map(
                    db, _org_row[0])
                labor_unit_price = await UnitPriceService.get_labor_unit_price(
                    db, _org_row[0])

        # 別途計上の直接入力値を重ねる（Excel 側と同じ順序・同じ勝ち負け）。
        # ここを揃えないと「画面では単価が入っているのに Excel は赤地」が起きる
        _add_price_over, _add_ratio_over, _add_prod_over = additional_overrides(
            summary.get("additional_items"))
        price_map = {**price_map, **_add_price_over}
        labor_ratio_map = {**labor_ratio_map, **_add_ratio_over}
        productivity_map = {**productivity_map, **_add_prod_over}

        def _labor(price, quantity, matched_key) -> dict:
            """労務費の欄（Excel と同じ labor_fields ただ1つ・歩掛と労務単価を渡す）"""
            return labor_fields(price, quantity, matched_key, labor_ratio_map,
                                productivity_map, labor_unit_price)

        sections: list[dict] = []

        def missing_count(rows: list[dict]) -> int:
            return sum(1 for r in rows if r["unit_price_missing"])

        def labor_missing_count(rows: list[dict]) -> int:
            """金額は出るのに労務比率が入っていない行の数（2026-08-03 段階3-5）"""
            return sum(1 for r in rows if r.get("labor_ratio_missing"))

        def labor_unit_price_missing_count(rows: list[dict]) -> int:
            """歩掛は入っているが労務単価が未設定の行数（2026-08-12 G-3）

            労務比率未設定とは**別に数える**。直す場所が違う
            （単価マスタの「労務単価」1行 / 各行の労務比率列）。
            """
            return sum(1 for r in rows if r.get("labor_unit_price_missing"))

        def man_days_subtotal(rows: list[dict]) -> float | None:
            """延べ人工の小計（人日）。**1行も歩掛が入っていなければ None**

            0 を返すと「人がいらない工事」に見え、歩掛の入力漏れが数字から消える。
            """
            values = [r["man_days"] for r in rows if r.get("man_days") is not None]
            return jis_round(sum(values), 2) if values else None

        def labor_subtotal(rows: list[dict]) -> float | None:
            """労務費の小計。**1行も算出できていなければ None**（0 を返さない）

            0 を返すと「労務費が 0 円の工事」に見え、比率の入力漏れが数字の上で
            消える。None なら画面が「—」を出して、金額が無いことが分かる。
            """
            values = [r["labor_cost"] for r in rows if r.get("labor_cost") is not None]
            return jis_round(sum(values), 2) if values else None

        # === コア型枠（部位グループ × 階 × 型枠区分）===
        # Excel と同じ normalize_breakdown_rows を通す＝画面と出力で行が一致する
        core_rows = []
        for item in normalize_breakdown_rows(summary):
            name, spec = row_name_and_spec(item)
            candidates = item.get("item_key_candidates") or [item.get("item_key")]
            _price, _matched = resolve_price(price_map, candidates)
            core_rows.append({
                "name": name,
                "spec": spec,
                "quantity": item.get("formwork_area", 0),
                "unit": "m²",
                "unit_price": _price,
                "unit_price_missing": price_issue_note(_price) is not None,
                "unit_price_note": price_issue_note(_price),
                "count": item.get("count", 0),
                "member_ids": item.get("member_ids", []) or [],
                "traceable": True,
                # --- 折りたたみ・並べ替えの軸（2026-08-03 段階3-1）---
                "floor_id": item.get("floor_id"),
                "floor_name": item.get("floor_name"),
                "elevation": item.get("elevation"),
                "part_group": item.get("part_group"),
                "part_group_label": item.get("part_group_label"),
                # --- 型枠の区分（面ごとの区分・2026-11-11）---
                "class_code": item.get("formwork_type"),
                "class_name": item.get("class_name"),
                "class_total": item.get("class_total") or "conventional",
                # --- 支保工の階高区分（2026-08-03 段階3-2）---
                # band が None かつ support_height_missing=True＝階高が入っていない。
                # 画面はここを見て「階高未設定」のバッジを出す（数量には影響しない）
                "support_height_band": item.get("support_height_band"),
                "support_height_band_label": item.get("support_height_band_label") or "",
                "support_height_m": item.get("support_height_m"),
                "support_height_missing": bool(item.get("support_height_missing")),
                # --- 単価がどのキーで当たったか ---
                # 部位別の単価を登録したつもりで旧キー（部位を問わない単価）に
                # 落ちている状態を画面で見せる。黙って一般単価を使わない
                "unit_price_key": _matched,
                "unit_price_key_expected": candidates[0] if candidates else None,
                "unit_price_is_fallback": bool(
                    _matched is not None and candidates and _matched != candidates[0]),
                # --- 労務費（2026-08-03 段階3-5）---
                # 比率が未設定なら labor_cost は None（0 を出さない）。
                # 判定は Excel と同じ labor_fields ただ1つ
                **_labor(_price, item.get("formwork_area", 0), _matched),
            })
        if core_rows:
            sections.append({"key": "core", "title": "型枠工事", "rows": core_rows,
                             "subtotal": jis_round(sum(r["quantity"] for r in core_rows), 2),
                             "subtotal_unit": "m²",
                             "unit_price_missing_count": missing_count(core_rows),
                             "support_height_missing_count":
                                 support_height_missing_count(core_rows),
                             "labor_ratio_missing_count": labor_missing_count(core_rows),
                             "labor_subtotal": labor_subtotal(core_rows),
                             "labor_unit_price_missing_count":
                                 labor_unit_price_missing_count(core_rows),
                             "man_days_subtotal": man_days_subtotal(core_rows)})

        # === 特殊型枠 ===
        special_rows = []
        for item in summary.get("special_formwork", []) or []:
            _price = price_map.get(f"SPECIAL:{item.get('type')}")
            special_rows.append({
                "name": item.get("label", ""),
                "spec": "",
                "quantity": item.get("formwork_area", 0),
                "unit": "m²",
                "unit_price": _price,
                "unit_price_missing": price_issue_note(_price) is not None,
                "unit_price_note": price_issue_note(_price),
                "count": item.get("count", 0),
                "member_ids": item.get("member_ids", []) or [],
                "traceable": True,
                **_labor(_price, item.get("formwork_area", 0),
                         f"SPECIAL:{item.get('type')}"),
            })
        if special_rows:
            sections.append({"key": "special", "title": "特殊型枠", "rows": special_rows,
                             "subtotal": jis_round(sum(r["quantity"] for r in special_rows), 2),
                             "subtotal_unit": "m²",
                             "unit_price_missing_count": missing_count(special_rows),
                             "labor_ratio_missing_count":
                                 labor_missing_count(special_rows),
                             "labor_subtotal": labor_subtotal(special_rows),
                             "labor_unit_price_missing_count":
                                 labor_unit_price_missing_count(special_rows),
                             "man_days_subtotal": man_days_subtotal(special_rows)})

        # === 補助項目（コア型枠面積・延長からの自動算出＝個別部材に紐づかない）===
        # 数量は実効値（上書きがあれば上書き値）。自動算出値は auto_quantity に残し、
        # 画面から編集できるよう editable / edit_key を付ける（2026-08-03 段階3-3）
        aux_rows = []
        for item in summary.get("auxiliary_items", []) or []:
            _price = price_map.get(f"AUX:{item.get('name')}")
            aux_rows.append({
                "name": item.get("name", ""),
                "spec": item.get("basis", ""),
                "quantity": item.get("quantity", 0),
                "unit": item.get("unit", "m²"),
                "unit_price": _price,
                "unit_price_missing": price_issue_note(_price) is not None,
                "unit_price_note": price_issue_note(_price),
                "count": None,
                "member_ids": [],
                "traceable": False,
                # --- 人による上書き（段階3-3）---
                # editable=True の行だけ画面が数量入力欄を出す。edit_key は
                # PUT /projects/{id}/auxiliary-items/{edit_key} の {edit_key}
                "editable": True,
                "edit_kind": "auxiliary",
                "edit_key": item.get("name", ""),
                "auto_quantity": item.get("auto_quantity"),
                "auto_basis": item.get("auto_basis"),
                "is_overridden": bool(item.get("is_overridden")),
                "override_reason": item.get("override_reason"),
                "overridden_by_name": item.get("overridden_by_name"),
                "overridden_at": item.get("overridden_at"),
                # 自動算出値が仮（係数 暫定1.0）であることの明示
                "provisional": bool(item.get("provisional")),
                "provisional_note": item.get("provisional_note"),
                "remark": auxiliary_remark(item),
                **_labor(_price, item.get("quantity", 0),
                         f"AUX:{item.get('name')}"),
            })
        if aux_rows:
            sections.append({"key": "auxiliary", "title": "補助項目", "rows": aux_rows,
                             "subtotal": None, "subtotal_unit": None,
                             "unit_price_missing_count": missing_count(aux_rows),
                             "labor_ratio_missing_count": labor_missing_count(aux_rows),
                             "labor_subtotal": labor_subtotal(aux_rows),
                             "labor_unit_price_missing_count":
                                 labor_unit_price_missing_count(aux_rows),
                             "man_days_subtotal": man_days_subtotal(aux_rows)})

        # === 打込み金物手間（人間が settings に入力した値）===
        hw_rows = []
        for item in summary.get("embedded_hardware", []) or []:
            if not item.get("quantity", 0) > 0:
                continue
            _price = price_map.get(f"HW:{item.get('type')}")
            hw_rows.append({
                "name": item.get("type", ""),
                "spec": "",
                "quantity": item.get("quantity", 0),
                "unit": "箇所",
                "unit_price": _price,
                "unit_price_missing": price_issue_note(_price) is not None,
                "unit_price_note": price_issue_note(_price),
                "count": None,
                "member_ids": [],
                "traceable": False,
                **_labor(_price, item.get("quantity", 0),
                         f"HW:{item.get('type')}"),
            })
        if hw_rows:
            sections.append({"key": "hardware", "title": "打込み金物手間", "rows": hw_rows,
                             "subtotal": None, "subtotal_unit": None,
                             "unit_price_missing_count": missing_count(hw_rows),
                             "labor_ratio_missing_count": labor_missing_count(hw_rows),
                             "labor_subtotal": labor_subtotal(hw_rows),
                             "labor_unit_price_missing_count":
                                 labor_unit_price_missing_count(hw_rows),
                             "man_days_subtotal": man_days_subtotal(hw_rows)})

        # === 別途計上（人が足した自由行・2026-08-12 G-2）===
        add_rows = []
        for item in valid_additional_items(summary.get("additional_items")):
            _key = additional_item_key(item)
            _price = price_map.get(_key)
            add_rows.append({
                "name": item.get("name", ""),
                "spec": item.get("spec", "") or "",
                "quantity": item.get("quantity", 0),
                "unit": additional_unit(item),
                "unit_price": _price,
                "unit_price_missing": price_issue_note(_price) is not None,
                "unit_price_note": price_issue_note(_price),
                "count": None,
                # 部材の積み上げでない行＝図面へ逆引きできないことを明示する
                # （補助項目・金物手間と同じ扱い。曖昧にしない）
                "member_ids": [],
                "traceable": False,
                "remark": str(item.get("remark", "") or ""),
                **_labor(_price, item.get("quantity", 0), _key),
            })
        if add_rows:
            sections.append({"key": "additional", "title": ADDITIONAL_SECTION_TITLE,
                             "rows": add_rows,
                             "subtotal": None, "subtotal_unit": None,
                             "unit_price_missing_count": missing_count(add_rows),
                             "labor_ratio_missing_count": labor_missing_count(add_rows),
                             "labor_subtotal": labor_subtotal(add_rows),
                             "labor_unit_price_missing_count":
                                 labor_unit_price_missing_count(add_rows),
                             "man_days_subtotal": man_days_subtotal(add_rows)})

        # コア型枠以外の行にも同じ欄を（値 None で）持たせる。
        # 欄そのものが無いと、画面側が「階が無い行」と「欄が無い行」を区別できず
        # 折りたたみの実装が行の種類ごとに分岐して壊れやすくなる
        for section in sections:
            for r in section["rows"]:
                if section["key"] != "core":
                    r.setdefault("floor_id", None)
                    r.setdefault("floor_name", None)
                    r.setdefault("elevation", None)
                    r.setdefault("part_group", None)
                    r.setdefault("part_group_label", None)
                    r.setdefault("unit_price_key", None)
                    r.setdefault("unit_price_key_expected", None)
                    r.setdefault("unit_price_is_fallback", False)
                    # 階高区分はコア型枠だけの概念だが、欄は全行に持たせる
                    # （特殊型枠・補助項目・金物手間は支保工の階高で単価が変わらない）
                    r.setdefault("support_height_band", None)
                    r.setdefault("support_height_band_label", "")
                    r.setdefault("support_height_m", None)
                    r.setdefault("support_height_missing", False)
                # 編集の欄も全行に持たせる（コア型枠含む）。欄が無い行があると
                # 画面が「編集できない行」と「欄が無い行」を区別できず、
                # 行の種類ごとに分岐した実装になって壊れやすくなる
                r.setdefault("editable", False)
                r.setdefault("edit_kind", None)
                r.setdefault("edit_key", None)
                r.setdefault("auto_quantity", None)
                r.setdefault("auto_basis", None)
                r.setdefault("is_overridden", False)
                r.setdefault("override_reason", None)
                r.setdefault("overridden_by_name", None)
                r.setdefault("overridden_at", None)
                r.setdefault("provisional", False)
                r.setdefault("provisional_note", None)
                r.setdefault("remark", "")
                # 労務費の欄も全行に持たせる（2026-08-03 段階3-5）。
                # 欄が無い行があると、画面が「比率が未設定の行」と「欄が無い行」を
                # 区別できず、労務費の列だけ行の種類ごとの分岐になる
                r.setdefault("labor_ratio", None)
                r.setdefault("labor_cost", None)
                r.setdefault("labor_ratio_missing", False)
                r.setdefault("labor_ratio_key", None)
                # 歩掛の欄も全行に持たせる（2026-08-12 G-3）。同じ理由
                # ＝欄の有無で画面の分岐が増えると、列の描画が行の種類ごとに壊れる
                r.setdefault("productivity", None)
                r.setdefault("man_days", None)
                r.setdefault("labor_basis", None)
                r.setdefault("labor_unit_price_missing", False)
                r.setdefault("labor_ratio_ignored", False)
                r.setdefault("labor_computable", False)

        # 法定福利費を出せるか。判定は Excel と同じ is_labor_blocked ただ1つ。
        # 第2引数は「労務費を算出できた行数」＝歩掛の行も数える（2026-08-12 G-3）
        labor_unit_price_missing_total = sum(
            s.get("labor_unit_price_missing_count", 0) for s in sections)
        welfare_blocked = is_labor_blocked(
            sum(s.get("labor_ratio_missing_count", 0) for s in sections),
            sum(1 for s in sections for r in s["rows"] if r.get("labor_computable")),
            labor_unit_price_missing_total,
        )
        # 比率が欠けている行の当たりキー（＝そこへ入れれば直る行）。
        # Excel と同じ labor_ratio_hint を画面にも配る＝どちらを見ても同じ直し方が読める
        labor_missing_keys = [r["labor_ratio_key"] for s in sections for r in s["rows"]
                              if r.get("labor_ratio_missing") and r.get("labor_ratio_key")]

        return {
            "sections": sections,
            "completion": calc_result.get("completion"),
            "stale_warning": calc_result.get("stale_warning"),
            "report_status": calc_result.get("report_status", "draft"),
            "report_notice": report_notice(calc_result),
            "quantity_review_members": [dict(r, review_note=row_review_note(r))
                                        for r in calc_result.get("results", []) if r.get("quantity_notes")],
            "excluded_members": [dict(r, exclusion_reason=row_review_note(r))
                                 for r in calc_result.get("results", []) if row_is_excluded(r)],
            # 総合計は Excel の D 列総合計と同じ定義（コア型枠＋特殊型枠の面積のみ。
            # 補助項目・金物手間は単位が異なるため面積合計に含めない）
            "total_formwork": summary.get("total_formwork", 0),
            # 型枠の区分ごとの合計（面ごとの区分・2026-11-11）。別の行にする区分を使っていない案件では
            # separate_classes は空で、conventional_total は型枠工事の行の合計（特殊型枠が無ければ total_formwork と同じ）
            "by_class": summary.get("by_class", []),
            "separate_classes": summary.get("separate_classes", []),
            "conventional_total": summary.get("conventional_total", summary.get("total_formwork", 0)),
            # 特殊型枠（別の節）の合計。在来型枠の合計 ＋ 別の行の区分 ＋ これ ＝ total_formwork
            "special_total": summary.get("special_total", 0),
            "face_classes": summary.get("face_classes"),
            # 単価未設定の行数（Excel 冒頭サマリと同じ数）。画面側で必ず併記させ、
            # 「金額が出ている＝全部入っている」と読み違えられないようにする
            "unit_price_missing_count": sum(
                s["unit_price_missing_count"] for s in sections),
            # 階高が未設定の行数（2026-08-03 段階3-2）。単価未設定と**分けて**返す。
            # 直し方が違う（階の設定に階高を入れる / 単価マスタに単価を入れる）ので、
            # 1つの数字にまとめると片方を直しても減らず「直したのに消えない」に見える
            "support_height_missing_count": sum(
                s.get("support_height_missing_count", 0) for s in sections),
            # いまの階高区分の刻み（暫定値）。画面が自前で文言を持つと
            # 設定で刻みを変えたとき表示だけ古いまま残るため、サーバから配る
            "support_height_bands_note": support_height_bands_note(),
            # --- 労務費・法定福利費（2026-08-03 段階3-5）---
            # 単価未設定・階高未設定と**分けて**返す（直す場所が違う＝
            # 単価マスタの労務比率列）。まとめると片方を直しても数が減らない
            "labor_ratio_missing_count": sum(
                s.get("labor_ratio_missing_count", 0) for s in sections),
            # 「どの行へ入れれば直るか」。比率はフォールバックしないので、
            # 件数だけ出しても人は直せない（＝機能が有効化できないまま出荷される）
            "labor_ratio_missing_keys": sorted(set(labor_missing_keys)),
            "labor_ratio_hint": labor_ratio_hint(labor_missing_keys),
            # 労務費合計（法定福利費の課税標準）。1行も算出できていなければ None。
            # 0 を返すと「労務費が 0 円の工事」に見えて入力漏れが数字から消える
            "labor_total": (
                jis_round(sum(s["labor_subtotal"] for s in sections
                              if s.get("labor_subtotal") is not None), 2)
                if any(s.get("labor_subtotal") is not None for s in sections)
                else None),
            # --- 歩掛（2026-08-12 G-3）---
            # 労務単価（円/人日）。未設定なら None＝歩掛のある行の労務費が出ない
            "labor_unit_price": labor_unit_price,
            # 歩掛は入っているが労務単価が未設定の行数。労務比率未設定と**分けて**返す
            # （直す場所が違う＝単価マスタの「労務単価」1行）
            "labor_unit_price_missing_count": labor_unit_price_missing_total,
            "labor_unit_price_hint": (
                LABOR_UNIT_PRICE_UNSET_HINT if labor_unit_price_missing_total else ""),
            # 延べ人工の合計（人日）。1行も歩掛が入っていなければ None
            "man_days_total": (
                jis_round(sum(s["man_days_subtotal"] for s in sections
                              if s.get("man_days_subtotal") is not None), 2)
                if any(s.get("man_days_subtotal") is not None for s in sections)
                else None),
            # どちらの式で労務費を出したかの行数。混在は入力の途中で普通に起きるので、
            # 画面でも紙でも「どちらで出したか」を必ず読めるようにする
            "labor_basis_counts": {
                "productivity": sum(1 for s in sections for r in s["rows"]
                                    if r.get("labor_basis") == "productivity"),
                "ratio": sum(1 for s in sections for r in s["rows"]
                             if r.get("labor_basis") == "ratio"),
                "ratio_ignored": sum(1 for s in sections for r in s["rows"]
                                     if r.get("labor_ratio_ignored")),
            },
            # 法定福利費を計上できるか。できないなら理由を文言で返す
            # （画面が自前で条件を書くと Excel と食い違う）
            "legal_welfare_blocked": welfare_blocked,
            "legal_welfare_note": (
                # 労務単価が原因なら、直す場所が違うのでそちらを名指しする
                LABOR_UNIT_PRICE_UNSET_HINT if labor_unit_price_missing_total
                else LEGAL_WELFARE_BLOCKED_NOTE if welfare_blocked
                else LEGAL_WELFARE_RATE_NOTE),
            # 安全衛生経費（2026-08-12 G-3）。Excel には行があるが、率は
            # Excel を開いた人がその場で入れる値なので画面では金額を出せない。
            # それでも **行が存在すること** を画面が言わないと、
            # 「画面に無い＝この経費は無い」と読まれる（Excel と食い違う）
            "safety_cost_note": SAFETY_COST_RATE_NOTE,
        }
