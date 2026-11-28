"""計算の決まりの一覧（決まり先行方式の段 0・2026-11-19）

案件ごとに選べる「計算の決まり」を 1 か所に型で持つ。計画 `docs/plans/2026-11-19-rules-first-plan.md` の段 0。

- 1 つの決まりにつき: キー（`projects.settings` のキー）・表示名・型・選択肢・既定値（基準どおり、
  基準に定めの無いものは判断した既定）・基準の条文の箇所・効く所・二通りで並べる対象か・
  変えたら要再計算の印を立てるか。
- `calculation_staleness.QUANTITY_SETTING_KEYS` はこの一覧から作る（二重に持たない）。
- 値の解決（未設定・不正値は既定）は従来どおり `calculation_constants.resolve_*` 等が行う。
  この一覧は計算の式を持たない（数量は変わらない）。既定値と選択肢が解決の関数と同じであることは試験で守る。
- 「なぜそう決めたか」のメモは `projects.settings[RULE_REASONS_KEY]`（決まりのキー → 文）。計算は読まない。
  一覧に無いキーへのメモは受け付けない（型に入らない新しい決まりは「未対応」として人に回す）。

このモジュールは `geometry_quantity_bridge._CODE` の指紋の対象のファイルを変えない（読むだけ）。
"""

from __future__ import annotations

from dataclasses import dataclass

from src.services.calculation_constants import (
    QUANTITY_OPTION_CHOICES,
    QUANTITY_OPTION_DEFAULTS,
    SMALL_OPENING_THRESHOLD,
)

# 効く所（計画の段 0）
EFFECT_FORMULA = "formula"      # 積算式（A）
EFFECT_GEOMETRY = "geometry"    # 形の計算（B）
EFFECT_WATCH = "watch"          # 見張り
EFFECT_REPORT = "report"        # 帳票
EFFECT_APPROVAL = "approval"    # 承認時の保存値
EFFECTS = (EFFECT_FORMULA, EFFECT_GEOMETRY, EFFECT_WATCH, EFFECT_REPORT, EFFECT_APPROVAL)

# 型
KIND_CHOICE = "choice"          # 決めた値から 1 つ
KIND_NUMBER = "number"          # 0 以上の有限の数値
KIND_LIST = "list"              # 行の一覧（打込み金物）
KIND_CLASS_RULES = "class_rules"  # 面の区分の決まり（専用の入口 PUT /projects/{id}/face-classes が書く）
KINDS = (KIND_CHOICE, KIND_NUMBER, KIND_LIST, KIND_CLASS_RULES)

# 「なぜそう決めたか」のメモの置き場（projects.settings の中の別キー。計算は読まない）
RULE_REASONS_KEY = "quantity_rule_reasons"
RULE_REASON_MAX_CHARS = 1000

# 基準に定めが無く、製品で判断した既定であることを示す文
NO_ARTICLE = "基準に定め無し（判断した既定）"


@dataclass(frozen=True)
class QuantityRule:
    key: str
    title: str
    kind: str
    default: object
    article: str
    effects: tuple[str, ...]
    choices: tuple | None = None
    # 二通りで並べて見せる対象か（段 1 以降で足す決まりが True になる。今の決まりはどれも選んだ方だけで計算する）
    compare_both: bool = False
    # 変えたら保存済みの数量を古くするか（要再計算の印・監査・承認時の指紋）。区分は面積を変えないので立てない
    marks_stale: bool = True


QUANTITY_RULES: tuple[QuantityRule, ...] = (
    QuantityRule(
        key="safety_factor", title="安全率", kind=KIND_NUMBER, default=1.0,
        article="基準の外（承認時に保存値へ乗る係数）", effects=(EFFECT_APPROVAL, EFFECT_REPORT),
    ),
    QuantityRule(
        key="embedded_hardware", title="打込み金物の設定", kind=KIND_LIST, default=(),
        article="基準の外（打込み金物の手間）", effects=(EFFECT_FORMULA, EFFECT_REPORT),
    ),
    QuantityRule(
        key="small_opening_threshold_m2", title="小開口控除の下限", kind=KIND_NUMBER,
        default=SMALL_OPENING_THRESHOLD,
        article="第4編第2章第2節（開口部 0.5㎡以下は控除しない）",
        effects=(EFFECT_FORMULA, EFFECT_GEOMETRY),
    ),
    QuantityRule(
        # 既定の 3 は slope_formwork.SLOPE_TOP_N_DEFAULT（同じ値であることは試験で守る）
        key="slope_top_n", title="傾斜上面の勾配閾値", kind=KIND_NUMBER, default=3.0,
        article="基準の既定 3/10（条文の箇所は未記入）", effects=(EFFECT_FORMULA, EFFECT_GEOMETRY),
    ),
    QuantityRule(
        # 既定の 0.15 は wall_carried_beam_top.FLOOR_BAND_DEFAULT（同じ値であることは試験で守る）
        key="wall_carried_top_floor_band_m", title="壁付きの梁の上面を数えない床の高さの帯",
        kind=KIND_NUMBER, default=0.15,
        article="第4編第2章第2節1(2)5)（「階の中間」の範囲の定めは無い・判断した既定）",
        effects=(EFFECT_FORMULA, EFFECT_GEOMETRY),
    ),
    QuantityRule(
        key="same_type_order", title="同じ種類の部材が交わる所の順序", kind=KIND_CHOICE,
        default=QUANTITY_OPTION_DEFAULTS["same_type_order"],
        choices=tuple(QUANTITY_OPTION_CHOICES["same_type_order"]),
        article="第4編第2章第2節 4)（どちらが先かの定めは無い・判断した既定）",
        effects=(EFFECT_GEOMETRY, EFFECT_REPORT),
    ),
    QuantityRule(
        key="cross_floor_contacts", title="別の階の部材との重なりの判定", kind=KIND_CHOICE,
        default=QUANTITY_OPTION_DEFAULTS["cross_floor_contacts"],
        choices=tuple(QUANTITY_OPTION_CHOICES["cross_floor_contacts"]),
        article=NO_ARTICLE, effects=(EFFECT_GEOMETRY, EFFECT_REPORT),
    ),
    QuantityRule(
        key="structure_type", title="構造の種類", kind=KIND_CHOICE,
        default=QUANTITY_OPTION_DEFAULTS["structure_type"],
        choices=tuple(QUANTITY_OPTION_CHOICES["structure_type"]),
        article="第4編第1章第2節（壁式構造の区分）", effects=(EFFECT_FORMULA, EFFECT_GEOMETRY, EFFECT_REPORT),
    ),
    QuantityRule(
        key="foundation_beam_column", title="基礎梁と柱の取り合い", kind=KIND_CHOICE,
        default=QUANTITY_OPTION_DEFAULTS["foundation_beam_column"],
        choices=tuple(QUANTITY_OPTION_CHOICES["foundation_beam_column"]),
        article="第4編第1章第2節（基礎梁は内法部分）", effects=(EFFECT_FORMULA, EFFECT_GEOMETRY, EFFECT_REPORT),
    ),
    QuantityRule(
        key="lowest_column_bottom", title="最下階の柱と基礎柱", kind=KIND_CHOICE,
        default=QUANTITY_OPTION_DEFAULTS["lowest_column_bottom"],
        choices=tuple(QUANTITY_OPTION_CHOICES["lowest_column_bottom"]),
        article="第4編第1章第2節(2)",
        effects=(EFFECT_FORMULA, EFFECT_GEOMETRY, EFFECT_WATCH, EFFECT_REPORT),
    ),
    QuantityRule(
        # 2026-11-24 翔さん決定（問 C-008）。基礎梁がさき・土間があとの部分（区分の順序）で、既定は接続部として引く
        key="slab_beam_contact", title="土間が接する基礎梁の側面", kind=KIND_CHOICE,
        default=QUANTITY_OPTION_DEFAULTS["slab_beam_contact"],
        choices=tuple(QUANTITY_OPTION_CHOICES["slab_beam_contact"]),
        article="第4編第2章第2節 1(2)2)（梁と床板の接続部・後打ちの扱いの定めは無い）",
        effects=(EFFECT_GEOMETRY, EFFECT_REPORT),
    ),
    QuantityRule(
        # キーは face_classes.SETTING_RULES（同じ値であることは試験で守る。循環 import を避けて文字で持つ）。
        # 既定は決まり無し＝全部の面が普通型枠。打放・化粧打放の範囲を誰がいつ埋めるかは段 2
        key="face_class_rules", title="面ごとの型枠の区分の決まり", kind=KIND_CLASS_RULES, default=(),
        article="条文の箇所は段 2 で確かめる（未確認）", effects=(EFFECT_REPORT,), marks_stale=False,
    ),
)

RULES_BY_KEY: dict[str, QuantityRule] = {rule.key: rule for rule in QUANTITY_RULES}


def stale_setting_keys() -> dict[str, str]:
    """変えると保存済みの数量を古くする設定のキー → 表示名（QUANTITY_SETTING_KEYS の正典）"""
    return {rule.key: rule.title for rule in QUANTITY_RULES if rule.marks_stale}


def validate_rule_reasons(value) -> dict[str, str] | None:
    """「なぜそう決めたか」のメモを検査する（PUT /api/projects/{id}）。

    None は「メモを外す」。辞書のキーは一覧にある決まりだけ、値は空でない文（RULE_REASON_MAX_CHARS 字まで）。
    一覧に無いキーは ValueError（型に入らない新しい決まりは、未対応として人に回す）。
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("決まりの理由のメモは、決まりのキーと理由の文の組で指定してください")
    unknown = sorted(str(key) for key in value if key not in RULES_BY_KEY)
    if unknown:
        raise ValueError(f"決まりの一覧に無いキーの理由は保存できません（未対応の決まり）: {', '.join(unknown)}")
    cleaned: dict[str, str] = {}
    for key, reason in value.items():
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"「{RULES_BY_KEY[key].title}」の理由は空でない文で指定してください")
        if len(reason) > RULE_REASON_MAX_CHARS:
            raise ValueError(f"「{RULES_BY_KEY[key].title}」の理由は {RULE_REASON_MAX_CHARS} 字以内で指定してください")
        cleaned[key] = reason.strip()
    return cleaned
