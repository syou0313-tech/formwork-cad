"""傾斜上面の型枠（勾配 n/10 超・ハンチ）— 判定と面積の唯一の情報源

## なぜ要るか

grep 実測（2026-08-12）でコード全体に「勾配」「ハンチ」が **0 件** だった。
基礎法面・梁ハンチ・勾配屋根のある現場では、型枠面積が実態より不足する。
競合（J-BIM施工図CAD）は部材ごとに実装済みで、この軸では負けていた。

## 規定（一次情報）

建築数量積算基準:
    **傾斜（ハンチ）の勾配が n/10 を超える場合、上面型枠を計測する。n＝3**

判定式は `H / L > n / 10`（H＝立ち上がり、L＝水平長さ）。
超えない場合の上面型枠は **0**（＝計測しない）。

出典: 福井コンピュータ「J-BIM施工図CAD 躯体積算 計算条件」公式マニュアル
      https://www.fukuicompu.co.jp/mnl/JBIM/2018/guide/manual/Kutaisekisan.pdf
      （PDFを取得して本文を抽出・2026-08-12 確認）
      独立基礎 1〜2 ページ / 連続基礎 8 ページに
      「※ハンチの勾配が、ｎ/10を超える場合は上面型枠を計測します。
        ｎ：専用初期設定の値を参照 ［建築数量積算基準 ｎ＝3］」と明記。
      同マニュアルは閾値をユーザーが変更できる前提で書かれているため、
      本実装も案件設定で上書きできるようにする（既定 3）。

## なぜ「宣言された加算項」なのか（幾何から出さない理由）

本製品の部材は直方体（幅・高さ・奥行）で持っており、ハンチや勾配は
**その直方体に入っていない**。したがって幾何B（SFCGAL）も見えない。
図面から自動で復元できない以上、人が入力した値を根拠付きで足すのが正しい。
推測で勾配を作らない＝入力が無ければ 0 のまま、そして
「入力が無いので計上していない」と根拠文に必ず書く（沈黙を作らない）。

## A系統・B系統の両方に足すこと

`OPENING_AWARE_TYPES` と同じ理由で、A（formwork_area）と B（formwork_area_sfcgal）の
**両方に同時に足す**。片方だけ増やすと、採用値が部材型によって
どちらの系統を通るかで食い違い、どちらが正なのか誰にも分からなくなる。
"""

from math import isfinite, sqrt


# 建築数量積算基準の既定値。勾配が n/10 を超えたら上面型枠を計測する
SLOPE_TOP_N_DEFAULT = 3

# 傾斜上面を持ちうる部材型。
#   梁・基礎梁 … ハンチ（断面の肩の傾斜）
#   スラブ     … 勾配屋根・水勾配
# 独立基礎（FND）の四角錐台ハンチは上部寸法（取り付く柱の幅・せい）が要るため
# **今回の対象外**。対象外であることを黙らず、API/根拠文で明示する。
SLOPE_AWARE_TYPES = ('GIR', 'BEM', 'FGB', 'SLB', 'SLA')

# 入力キー（properties・単位は mm。階段の riser/tread と揃える）
KEY_RISE = "slope_rise"      # H: 立ち上がり
KEY_RUN = "slope_run"        # L: 水平長さ
KEY_FACES = "slope_faces"    # 面数（梁の両側ハンチなら 2）

# 面数の既定。梁は断面の両肩、スラブは上面1つ
DEFAULT_FACES = {'GIR': 2, 'BEM': 2, 'FGB': 2, 'SLB': 1, 'SLA': 1}


def resolve_slope_n(settings) -> float:
    """勾配の閾値 n（n/10 を超えたら計測）を案件設定から解決する

    `projects.settings.slope_top_n`。未設定・不正値は既定 3
    （small_opening_threshold_m2 と同じ「基準の中身は案件で上書き可」の扱い）。
    A式・B式の両方がこの1関数を通る＝閾値の二重定義を作らない。
    """
    raw = (settings or {}).get("slope_top_n")
    if raw is None:
        return float(SLOPE_TOP_N_DEFAULT)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return float(SLOPE_TOP_N_DEFAULT)
    if isinstance(raw, bool) or not isfinite(value) or value < 0:
        return float(SLOPE_TOP_N_DEFAULT)
    return value


def _mm_to_m(raw) -> float | None:
    """properties の値（mm）を m にする。数にならない値は「未入力」扱い"""
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return value / 1000.0


def slope_inputs(properties) -> tuple[float | None, float | None, int | None]:
    """properties から (立ち上がり m, 水平長さ m, 面数) を読む。未入力は None"""
    props = properties or {}
    rise = _mm_to_m(props.get(KEY_RISE))
    run = _mm_to_m(props.get(KEY_RUN))
    faces = props.get(KEY_FACES)
    try:
        faces = int(faces) if faces is not None else None
    except (TypeError, ValueError):
        faces = None
    if faces is not None and faces <= 0:
        faces = None
    return rise, run, faces


def exceeds_threshold(rise: float, run: float, n: float) -> bool:
    """勾配が n/10 を **超える** か（等しいときは計測しない＝基準の文言どおり）"""
    if run <= 0:
        return False
    return (rise / run) > (n / 10.0)


def slope_top_area(member_type: str, properties, w: float, h: float, d: float,
                   n: float = SLOPE_TOP_N_DEFAULT) -> tuple[float, list[str]]:
    """傾斜上面の型枠面積（m²）と、その根拠の行を返す

    面積は **0 を返す場合でも必ず理由を返す**。
    「勾配を入れていないから 0」と「勾配が閾値以下だから 0」は意味が違い、
    前者は入力漏れ、後者は基準どおりの正しい 0 だから。
    区別できないと、利用者は自分がどちらの状態にいるのか分からない。

    面積の出し方（部材で違うのは形が違うから。判定規則は共通）:
      梁・基礎梁 … 斜面 √(H²+L²) × 部材の長手方向長さ × 面数
      スラブ     … 平面積 × √(1+(H/L)²)（＝傾斜による割増込みの上面）
    """
    mtype = (member_type or "").upper()
    if mtype not in SLOPE_AWARE_TYPES:
        return 0.0, []

    rise, run, faces = slope_inputs(properties)
    if rise is None or run is None:
        # 入力が無い＝勾配を推測しない。ただし黙らない
        return 0.0, [
            f"傾斜上面型枠: 勾配の入力（{KEY_RISE}／{KEY_RUN}）が無いため計上していません"
        ]

    ratio = rise / run
    if not exceeds_threshold(rise, run, n):
        return 0.0, [
            f"傾斜上面型枠: 勾配 {rise:.3f}/{run:.3f} = {ratio:.3f} ≦ {n:.0f}/10 "
            f"のため計測しません（建築数量積算基準）"
        ]

    if mtype in ('SLB', 'SLA'):
        # 勾配屋根・水勾配。上面は平面積を斜面へ引き伸ばした分だけ増える
        plan = w * d
        area = plan * sqrt(1.0 + ratio * ratio)
        return area, [
            f"傾斜上面型枠: 勾配 {rise:.3f}/{run:.3f} = {ratio:.3f} > {n:.0f}/10 "
            f"→ 上面を計測（建築数量積算基準）",
            f"  = 平面積({w:.3f}×{d:.3f}) × √(1+{ratio:.3f}²) = {area:.3f} m²",
        ]

    # 梁・基礎梁のハンチ。長手方向はA式の梁と同じ判定（幅と奥行の大きい方）
    span = w if w > d else d
    slant = sqrt(rise * rise + run * run)
    face_count = faces if faces is not None else DEFAULT_FACES.get(mtype, 2)
    area = slant * span * face_count
    return area, [
        f"ハンチ上面型枠: 勾配 {rise:.3f}/{run:.3f} = {ratio:.3f} > {n:.0f}/10 "
        f"→ 上面を計測（建築数量積算基準）",
        f"  斜面 √({rise:.3f}²+{run:.3f}²)={slant:.3f} × 長さ{span:.3f} × {face_count}面"
        f" = {area:.3f} m²",
    ]
