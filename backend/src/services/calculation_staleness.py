"""再計算が必要な状態（stale）の検知 — 2026-08-03 段階4-6

## 何を直すのか
着手時の実測:

    grep -rn "is_dirty" backend/src
      backend/src/api/projects.py:174:  if getattr(m, 'is_dirty', False):

参照は1箇所だけで、`is_dirty` という列はモデルにも migration にも存在しない。
`getattr(..., False)` なので **常に False** ＝ 一覧の計算状況は
入力を何度変えても「✓ 計算済み」と出続けていた。
実運用相当のデータで保存値と再計算値が 30.16 m² 食い違ったまま
「計算済み」と表示される状態を確認している。

段階4-2 で帳票が出力時に再計算しなくなったため、この食い違いは黙って
提出物に乗る。**古いなら古いと言う**のがこのモジュールの仕事である。

## 設計（3つだけ）
1. 事実は案件単位の1列 `projects.calculation_stale_at`。
   NULL = 保存値が現在の入力と一致している。値あり = その時刻に入力が変わった。
2. 立てるのは「入力が変わった」瞬間で、**変更と同じトランザクション**。
   別トランザクションにすると「部材は消えたのに古い印は立っていない」が作れる。
3. 下ろすのは再計算が**実際に走って完了した**時だけ。しかも
   **計算開始時刻より古い印だけ**を消す（`clear_stale(..., calculated_since=...)`）。
   計算中に人が部材を触った分まで消すと、最も危険な沈黙になる。

## 立てる契機（担当仕様）
| 契機 | 実装場所 |
|---|---|
| 部材の追加・更新・削除 | `operation_log_service.log_operations`（下記の choke point） |
| 開口の増減 | 同上 |
| 通り芯の変更 | 同上 |
| 取り消し（undo） | 同上（undo も値を書き換える＝保存値は古くなる） |
| 階の追加・複製・削除・階高の変更 | `api/floors.py` |
| 案件設定（安全率・打込み金物）の変更 | `api/projects.py` の update_project |
| 図面取込（部材の総入れ替え） | `services/import_pipeline_service.py` |

### なぜ監査ログに相乗りするのか（choke point ではない・2026-08-03 段階4 是正）
記録の入口に相乗りすれば、ルートごとに `mark_stale()` を書いて回るより
書き忘れが減る。相乗り先が commit を持っているので、そのルートについては
「変更は入ったが古い印は立っていない」が起きない。

⚠ 旧版のこの節は「数量に触る API は…形に揃えられた。つまり **記録されない
数量変更は既に存在しない**」と断言していたが、**これは偽だった**。実測で
階の削除・スナップショット復元・AI 取込の置き換えは operation_logs に
1行も残していなかった（現在は3経路とも log_operations を通す）。
相乗りは「取りこぼしを減らす手段」であって「構造的な保証」ではない。
生 SQL の DELETE・ORM の cascade・celery タスク内の直接書込は素通りする。
新しい書込ルートを足すときは、log_operations を呼ぶ責任が呼び出し側にある。

対象テーブルは QUANTITY_INPUT_TABLES で明示する（全部ではない）。
`auxiliary_items`（補助項目の人手上書き）は**入れない**。あれは人が入れた値そのもので、
再計算しても変わらない＝再計算を促しても直らないバッジになるため。

## 帳票側との契約（段階4-2 担当への引き渡し）
帳票は同時進行で読み取り専用化されており、`api/export.py` /
`audit_report_service.py` / `internal_breakdown_export_service.py` は本担当が触らない。
そこで**判定だけ**を関数で提供する:

    from src.services.calculation_staleness import stale_export_warning
    warning = stale_export_warning(project)   # dict | None
    if warning: ...  # ヘッダに載せる / レスポンスに同梱する / 409 で止める

引数は ORM の Project でも、`calculation_stale_at` / `calculation_stale_reason` を
持つ行（Row）でもよい。DB へ行かない純関数なので、出力経路の読み取り専用を壊さない。
"""
import logging
from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# 監査ログの対象テーブルのうち、**保存済みの数量を古くする**もの。
# ここに無いテーブルは記録されても stale を立てない。
QUANTITY_INPUT_TABLES: dict[str, str] = {
    "members": "部材",
    "openings": "開口",
    "grids": "通り芯",
    "floors": "階",
}

# 案件設定のうち、数量計算の入力になるキー。
#   safety_factor     … 承認時に保存値へ乗る係数（段階4-3 の保存値方式）
#   embedded_hardware … 打込み金物の手間（estimation_service が settings から読む）
QUANTITY_SETTING_KEYS: dict[str, str] = {
    "safety_factor": "安全率",
    "embedded_hardware": "打込み金物の設定",
    # S9（2026-08-07）で追加された小開口控除の下限。B系統の加算戻しと
    # スラブ開口控除の両方に効く数量入力（resolve_small_opening_threshold）。
    # 2026-08-10 の調査で未登録が発覚: このキーを変えても要再計算バッジが立たず
    # 監査ログにも残らない＝段階4-6 が塞いだ「古い数量が計算済みの顔で残る」穴の再発
    "small_opening_threshold_m2": "小開口控除の下限",
    "slope_top_n": "傾斜上面の勾配閾値",
    # 2026-11-11: 幾何計算（減算・接触・体積の根拠・確定前の確認）が読む 2 つの選択肢。
    # calculation_constants.resolve_same_type_order / resolve_cross_floor
    "same_type_order": "同じ種類の部材が交わる所の順序",
    "cross_floor_contacts": "別の階の部材との重なりの判定",
    # 2026-11-11: 区分の順序を変える 2 つの選択肢（積算式 A・幾何 B・確定前の確認が読む）。
    # calculation_constants.resolve_structure_type / resolve_foundation_beam_column
    "structure_type": "構造の種類",
    "foundation_beam_column": "基礎梁と柱の取り合い",
    # 2026-11-14: 最下階の柱と基礎柱（幾何 B・積算式 A・見張りが読む）。services/lowest_column.py
    "lowest_column_bottom": "最下階の柱と基礎柱",
}

# 記録に残る action_type のうち、**データを書き換えない**もの。これだけを除外し、
# 残りは全て「入力が変わった」として扱う（許可リストにすると、新しく足された
# 書き込みの action_type が黙って素通りする＝取りこぼす側に倒れる）。
# 実測値: INSERT / UPDATE / DELETE / AUTO_ADJUST（members.py）、UNDO（operation_log.py）、
#         AUX_OVERRIDE 系（auxiliary_items.py・テーブルが対象外なので届かない）
NON_MUTATING_ACTIONS = frozenset({"QUERY", "CALCULATE", "VIEW", "READ", "EXPORT"})

_ACTION_LABELS = {
    "INSERT": "追加",
    "CREATE": "追加",
    "UPDATE": "更新",
    "DELETE": "削除",
    "AUTO_ADJUST": "自動追随",
    "UNDO": "取り消し",
    "RESTORE": "復元",
    "IMPORT": "取込",
}

STALE_EXPORT_MESSAGE = (
    "保存されている数量は、この案件の現在の入力より古い可能性があります"
    "（入力を変更した後に再計算していません）。"
    "提出する前に再計算してください"
)


def _is_lock_only(entry: dict) -> bool:
    """部材をロックしただけの記録か。

    ロックは数量の入力ではない。再計算の後でしかロックできないので（api/members.py）、
    ここで要再計算を立てると、1 件ロックしただけで次の部材をロックできなくなる。
    解除は含めない。ロック中の部材は再計算が書き換えないので、解除の後は数量が古い場合がある。
    """
    old, new = entry.get("old_value"), entry.get("new_value")
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    def inputs(snapshot: dict) -> dict:
        # 人が保存した印（human_modified）は保存のたびに付く。数量の入力ではない
        properties = {key: value for key, value in (snapshot.get("properties") or {}).items()
                      if key != "human_modified"}
        return {**snapshot, "properties": properties}

    before, after = inputs(old), inputs(new)
    changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
    return changed == {"is_locked"} and after.get("is_locked") is True


# 記録に付ける印の名前。値が True の記録は「部材の面ごとの型枠の区分だけを変えた」と、書いた側が申告したもの。
# 下線で始まるので、記録の表には書かれない（operation_log_service.log_operations）
FACE_CLASS_ONLY_KEY = "_face_class_only"
FACE_CLASS_FIELDS = frozenset({"side_class", "bottom_class"})


def _is_face_class_only(entry: dict) -> bool:
    """部材の面ごとの型枠の区分（side_class・bottom_class）だけを変えた記録か。

    区分は、採用済みの面積を内訳のどの行へ入れるかだけを決める（面積は変えない。行は読むたびに今の
    区分で組む）。要再計算を立てると、区分を 1 つ選ぶたびに「数量が古い」と出る（2026-11-11）。

    記録の前後の差分からは推測しない（2026-11-11 レビュー）。差分には載らない入力（輪郭）があり、
    輪郭と区分を一緒に変えた保存が「区分だけ」に見えて、印が付かなかった。逆に、保存のたびに書き直す
    要確認の理由の文が差分に入り、区分だけの変更で印が付いた。何を変えたかを知っている書いた側が、
    送られた項目が区分だけの時にだけ印（FACE_CLASS_ONLY_KEY）を付ける。印の無い記録は、今までどおり要再計算。
    """
    return entry.get(FACE_CLASS_ONLY_KEY) is True


def _reason_from_entries(entries: list[dict]) -> str | None:
    """監査ログの記録から「なぜ古いのか」の短い日本語を作る

    None を返したら stale を立てない（数量の入力ではない記録だった）。
    """
    labels: list[str] = []
    for e in entries:
        table = e.get("target_table")
        if table not in QUANTITY_INPUT_TABLES:
            continue
        raw_action = e.get("action_type")
        # Enum で渡ってくる経路がある（services/ai_agent.py の ActionType）。
        # str() すると "ActionType.UPDATE" になって判定を外すので value を優先する
        action = str(getattr(raw_action, "value", raw_action) or "").upper()
        if action in NON_MUTATING_ACTIONS or _is_lock_only(e) or (
                table == "members" and action in ("UPDATE", "UNDO") and _is_face_class_only(e)):
            continue
        label = f"{QUANTITY_INPUT_TABLES[table]}の{_ACTION_LABELS.get(action, '変更')}"
        if label not in labels:
            labels.append(label)
    if not labels:
        return None
    head = "・".join(labels[:3])
    return head if len(labels) <= 3 else f"{head} ほか"


async def mark_stale(db: AsyncSession, project_id: UUID | str, reason: str) -> datetime:
    """「この案件の保存値は古い」を立てる（commit はしない＝呼び出し側の変更と同じ取引で確定）

    既に古い場合も**時刻と理由を最新に上書きする**。理由が古いままだと
    「部材を消した」と出続けて、その後に変えた設定が画面から消える。

    Returns:
        立てた時刻。セッションは expire_on_commit=False で走っているため、
        同じリクエスト内で ORM の Project を返す呼び出し側は
        この戻り値で属性を揃えること（揃えないと応答だけ古い値になる）。
    """
    now = datetime.utcnow()
    trimmed = reason[:200]
    await db.execute(
        text("""
            UPDATE projects
               SET calculation_stale_at = :now,
                   calculation_stale_reason = :reason
             WHERE id = :pid
        """),
        {"pid": str(project_id), "now": now, "reason": trimmed},
    )
    return now


async def refresh_stale_time(db: AsyncSession, project_id: UUID | str, reason: str) -> datetime:
    """印の時刻だけを今に進める（commit はしない）。理由は、印が立っていれば今のまま・無ければ reason。

    途中で部材を何度も変える処理（取込の座標の解決・位置合わせ・下の階への移動）が、最後に変えた時刻を印に残すため
    （その間に始まった再計算が、動く前の部材を読んで印を下ろさないように）。理由まで上書きすると、その間に利用者が
    変えた設定の理由が画面から消える（2026-11-15 レビュー）。
    """
    now = datetime.utcnow()
    await db.execute(
        text("""
            UPDATE projects
               SET calculation_stale_at = :now,
                   calculation_stale_reason = COALESCE(calculation_stale_reason, :reason)
             WHERE id = :pid
        """),
        {"pid": str(project_id), "now": now, "reason": reason[:200]},
    )
    return now


async def mark_stale_if_clear(
    db: AsyncSession,
    project_id: UUID | str,
    reason: str,
    *,
    marked_at: datetime | None = None,
) -> datetime | None:
    """staleでない案件だけに再計算中markerを立てる（commitはしない）。

    通常の入力変更は :func:`mark_stale` が最新理由へ上書きする。一方、再計算開始は
    既存の入力変更理由より優先度が低いため、NULL行だけを条件付きUPDATEする。
    ``marked_at`` は統合計算taskの開始時刻を渡せるようにし、A/B両系統成功後の
    ``clear_stale(calculated_since=...)`` が従来どおりこのmarkerだけを下ろせる。

    Returns:
        今回markerを立てた時刻。既にstaleなら ``None``。
    """
    at = marked_at or datetime.utcnow()
    trimmed = reason[:200]
    result = await db.execute(
        text("""
            UPDATE projects
               SET calculation_stale_at = :at,
                   calculation_stale_reason = :reason
             WHERE id = :pid
               AND calculation_stale_at IS NULL
         RETURNING calculation_stale_at
        """),
        {"pid": str(project_id), "at": at, "reason": trimmed},
    )
    return result.scalar_one_or_none()


async def mark_stale_for_log_entries(db: AsyncSession, entries: list[dict]) -> None:
    """監査ログの記録から、数量の入力が変わった案件に印を立てる

    entries は operation_log_service.build_entry() の形。
    1リクエストで複数案件に跨る記録は現状無いが、跨っても正しく動くよう
    project_id ごとにまとめる。
    """
    if not entries:
        return
    by_project: dict[str, list[dict]] = {}
    for e in entries:
        pid = e.get("project_id")
        if pid is None:
            continue
        by_project.setdefault(str(pid), []).append(e)

    for pid, group in by_project.items():
        reason = _reason_from_entries(group)
        if reason is None:
            continue  # 数量の入力ではない記録（補助項目の上書き等）
        await mark_stale(db, pid, reason)


def stale_reason_for_settings(before: dict | None, after: dict | None) -> str | None:
    """案件設定の変更が数量の入力を変えたか。変えたなら理由、変えていなければ None

    値が同じなら None を返す（同じ値で保存し直しただけでバッジを出さない）。
    積算の設定 4 つ（構造の種類・同じ種類の順序・基礎梁と柱・別の階の判定）は、計算が使う値
    （calculation_constants.resolve_*）で比べる。既定と同じ値を書いた・既定に戻す（キーを外す）だけでは
    数量が変わらないので印を立てない（2026-11-11）。書いた値そのものの変更は監査（SETTINGS_UPDATE）に残る。
    """
    from src.services.calculation_constants import resolve_calculation_options

    before = before or {}
    after = after or {}
    effective_before = resolve_calculation_options(before)
    effective_after = resolve_calculation_options(after)
    changed = [
        label for key, label in QUANTITY_SETTING_KEYS.items()
        if (effective_before[key] != effective_after[key] if key in effective_before
            else before.get(key) != after.get(key))
    ]
    if not changed:
        return None
    return "・".join(changed) + "の変更"


async def clear_stale(
    db: AsyncSession, project_id: UUID | str, calculated_since: datetime
) -> bool:
    """再計算が完了したので印を下ろす。**計算開始より古い印だけ**を消す

    Args:
        calculated_since: その再計算が**入力を読み始めた**時刻（＝タスク開始時刻）。
            これより後に立った印は、計算が読んだ後に入力が変わったということなので
            残す。ここを無条件 NULL にすると「計算中に部材を1本消した」が
            完全に消え、古い数量が「計算済み」の顔で提出される。

    Returns:
        実際に下ろしたら True。残した（＝計算中に入力が変わった）なら False。
    """
    result = await db.execute(
        text("""
            UPDATE projects
               SET calculation_stale_at = NULL,
                   calculation_stale_reason = NULL
             WHERE id = :pid
               AND calculation_stale_at IS NOT NULL
               AND calculation_stale_at <= :since
        """),
        {"pid": str(project_id), "since": calculated_since},
    )
    return (result.rowcount or 0) > 0


async def is_stale(db: AsyncSession, project_id: UUID | str) -> bool:
    """DB を1回だけ引いて古いかどうかを返す（Celery タスクなど ORM を持たない経路用）"""
    row = (await db.execute(
        text("SELECT calculation_stale_at FROM projects WHERE id = :pid"),
        {"pid": str(project_id)},
    )).first()
    return bool(row and row[0] is not None)


# ============================================================
# 画面・帳票へ渡す判定（DB へ行かない純関数）
# ============================================================

def staleness_of(project) -> dict | None:
    """案件の stale 状態を画面用の形にする。古くなければ None

    project は ORM の Project でも、2列を持つ Row でもよい。
    """
    at = getattr(project, "calculation_stale_at", None)
    if at is None:
        return None
    return {
        "stale": True,
        "since": at.isoformat() if hasattr(at, "isoformat") else str(at),
        "reason_ja": getattr(project, "calculation_stale_reason", None),
        "message_ja": STALE_EXPORT_MESSAGE,
    }


# 帳票の「積算の扱い」に足す 1 行（2026-11-11）。扱いの行は今の案件の設定から作るので、
# 設定を変えた後に再計算していない帳票では、印字した扱いと数量（前回の積算の値）が食い違い得る。
STALE_RULE_NOTE = ("※ 前回の積算の後に入力や積算の設定が変わっています。上の扱いは今の設定で、"
                   "数量は前回の積算の値です（再計算すると変わります）")


def report_rule_notes(project) -> list[str]:
    """帳票に印字する積算の扱い（calculation_constants.calculation_rule_notes）。

    要再計算の案件には STALE_RULE_NOTE を足す。project は ORM の Project でも、
    settings・calculation_stale_at を持つ Row でもよい（DB は読まない）。
    """
    from src.services.calculation_constants import calculation_rule_notes
    notes = calculation_rule_notes(getattr(project, "settings", None))
    if staleness_of(project):
        notes.append(STALE_RULE_NOTE)
    return notes


def stale_export_warning(project) -> dict | None:
    """帳票出力の前に付ける警告。古くなければ None

    段階4-2（帳票の読み取り専用化）担当への契約。DB を書かない・読まない。
    """
    return staleness_of(project)
