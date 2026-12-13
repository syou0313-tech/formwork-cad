"""案件の「積算準備」チェックリスト API（WS-F・2026-07-31 import-trust プラン）

「足りない物を人間に促す」の実装。何が揃っていて何が足りないかを
案件単位で返し、UI はヘッダーのチップ列＋積算実行前ゲートで表示する。
判定は防御でなく導線（feedback_function_over_guards）: error は「積算が
物理的に成立しない」場合のみ。それ以外は warning ＝確認の上で実行可。
"""
import logging
from datetime import timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.models import BackgroundTask, Drawing, MemberSchedule, Project, TaskStatus, User
from src.db.queries.spatial_queries import COUNT_GEOMETRY_HASH_INELIGIBLE, solid_dimensions_valid_sql
from src.services.calculation_constants import (
    OPENING_AWARE_TYPES,
    QUANTITY_OPTION_DEFAULTS,
    calculation_settings_summary,
    resolve_calculation_options,
)
from src.services.calculation_staleness import CALCULATION_START_REASONS, staleness_of
from src.services.opening_input_review import project_opening_placement_issues
from src.services.calculation_scope_review import project_calculation_scope
from src.services.import_start import import_start_state
from src.services.special_formwork_service import SPECIAL_TYPES
from src.services.watches.core import amount_number, amount_range, watch_down_text

logger = logging.getLogger(__name__)
router = APIRouter()

from src.services.base_slab_candidates import (  # noqa: E402,F401 — 2026-11-14 にサービスへ移した（試験・ほかの読み手の名前は残す）
    BASE_SLAB_NAME_MARKERS, GROUND_LEVEL_TOLERANCE, base_slab_candidates, base_slab_candidates_with_bottoms,
    base_slab_default_rows,
)


def cost_stop_note(stopped: dict) -> str:
    return (f"AI の費用の上限（{stopped['limit_name']} {stopped['limit_usd']} 米ドル）で、読み取りを止めました。"
            "続けると、上限を 1 回分増やして、止めた頁だけを読みます。会社の管理者が押せます")


def derive_next_action(items: list[dict]) -> dict:
    """readiness の項目一覧から「次の一手」を1つだけ導く（U1・2026-08-10）。

    「今どこまで進んでいて、次に何をすべきか」を利用者の仕事の順
    （図面を保管 → 符号表を読む → 伏図を取り込む → 積算 → 警告確認 → 出力）で返す。
    判定の材料は readiness が既に計算した items だけ＝物差しを2本にしない。
    純関数（DBを見ない）: 6状態の分岐はテストで固定する。

    target はフロントの遷移先の語彙:
        import_wizard = 図面一括取込ウィザードを開く（保管・符号表・伏図を内包）。drawing_id があればその図面の続きから
        wait          = 処理が動いている（情報のみ・押す所を出さない）
        calculate     = 積算を実行する
        review        = 読取確認を開く（寸法の足りない部材を直す）。floor_id があればその階
        member        = 部材を選ぶ（読取確認では直せない部材をプロパティ欄で直す）
        warnings      = 警告一覧をその場で見せる（遷移なし＝1画面内で完結）
        export        = 出力できる状態（情報のみ・強制遷移しない）
    """
    by = {i["key"]: i for i in items}

    def level(key: str) -> str | None:
        return by.get(key, {}).get("level")

    if level("drawing_stored") == "warning":
        return {"key": "store_drawing", "target": "import_wizard",
                "label_ja": "図面を保管する",
                "hint_ja": (
                    "元図面（JWW・PDF・画像・DXF）を選ぶと、"
                    "読み取り・部材取込・検算を始められます"
                )}
    stored = by.get("drawing_stored", {})
    pending = stored.get("pending_import")
    resume = {"drawing_id": pending["drawing_id"]} if pending else {}
    # 部材が 1 つも入らないまま前の読み取りが失敗していれば、理由を次の一手に付ける（何が起きたか分からず止まらないように）
    failed = stored.get("last_failure")
    extra = {"failed_ja": failed["reason_ja"]} if failed and level("members") == "error" else {}
    if level("members") == "error" and stored.get("import_running"):
        return {"key": "import_running", "target": "wait",
                "label_ja": "図面を読み取っています",
                "hint_ja": "終わると部材が入ります。この画面を閉じても読み取りは続きます"}
    # AI の費用の上限で止めた取込は、最初からでなく止めた頁から続ける（部材が入っている案件では、次の一手を押しのけず目印だけ）
    stopped = stored.get("cost_stop")
    if stopped and (level("members") == "error" or (stopped["schedule"] and level("schedule") == "warning")):
        return {"key": "continue_import", "target": "continue_import", "task_id": stopped["task_id"],
                "drawing_id": stopped["drawing_id"],
                "label_ja": f"止めた頁の続きを読み取る（{len(stopped['pages'])}頁）",
                "hint_ja": cost_stop_note(stopped)}
    # 符号表を先に読む案内は、断面リストの頁がある図面だけ。頁が無い案件（基礎伏図 1 枚など）に無い図面を求めない
    if level("schedule") == "warning" and by["schedule"].get("schedule_pages"):
        # 断面リストの頁だけ読めなかった時は、部材があっても理由を付ける（理由なしで同じ案内が続かないように）
        if failed and failed.get("schedule_failed"):
            extra = {"failed_ja": failed["reason_ja"]}
        return {"key": "read_schedule", "target": "import_wizard", **resume, **extra,
                "label_ja": "断面リスト（符号表）を読み取る",
                "hint_ja": "寸法の正しさは符号表が土台です。伏図より先に読み取ります"}
    if level("members") == "error":
        if pending:
            readable = pending["plan_pages"] + pending["schedule_pages"] + pending["column_key_pages"]
            return {"key": "resume_import", "target": "import_wizard", **resume, **extra,
                    "label_ja": "図面の読み取りを始める（頁の判定は済み）" if readable else "頁の種類を選んで、図面を読み取る",
                    "hint_ja": f"「{pending['filename']}」の頁の判定は済んでいます。続きを開いて、読み取りを始めてください"
                    if readable else f"「{pending['filename']}」に、伏図と判定できた頁がありません。"
                                     "続きを開いて、頁の種類を選んでください"}
        return {"key": "import_plan", "target": "import_wizard", **extra,
                "label_ja": "伏図を取り込む",
                "hint_ja": "伏図から部材を取り込むと積算できるようになります。"
                           "断面リスト（符号表）の頁もあれば、同じ図面の中で先に読み取ります"}
    uncalculated = by.get("calculation_stale", {}).get("uncalculated")
    if uncalculated:
        # 積算し終えても数量に入らない部材が残っている。もう一度積算しても同じなので、直す所へ送る
        names = "・".join(uncalculated["names"])
        return {"key": "fix_members", "target": "review", "count": uncalculated["count"],
                "floor_id": uncalculated.get("floor_id"),
                "label_ja": f"数量に入っていない部材を直す（{uncalculated['count']}件）",
                "hint_ja": (f"{names}などは、" if names else "") + "寸法や形が決まらず、積算しても数量に入りませんでした。"
                                                                "読取確認で図面と見比べて直すと、次の積算で入ります"}
    outside = by.get("not_in_total")

    def fix_outside() -> dict:
        return {"key": "fix_members", "target": outside["target"], "count": outside["to_fix"],
                "floor_id": outside["floor_id"], "member_id": outside["member_id"],
                "label_ja": f"図面と見比べて直す（{outside['to_fix']}件）", "hint_ja": outside["hint_ja"]}

    if level("calculation_stale") == "warning":
        # 図面との対応が未解決の部材が残ると、その階の部材と関係する部材は積算しても入らない。積算より先に読取確認へ（読取確認から積算できる）
        if outside and outside["target"] == "review" and outside["blocks_floor"]:
            return fix_outside()
        return {"key": "run_calculation", "target": "calculate",
                "label_ja": "積算を実行する",
                "hint_ja": by["calculation_stale"].get("hint_ja")
                or "入力が変わっています。積算を実行して数量を最新にしてください"}
    if outside and outside["target"] == "calculate":
        return {"key": "run_calculation", "target": "calculate", "label_ja": "積算を実行する", "hint_ja": outside["hint_ja"]}
    if outside:
        return fix_outside()
    warnings = [i for i in items if i["level"] == "warning"]
    if warnings:
        return {"key": "check_warnings", "target": "warnings",
                "count": len(warnings),
                "label_ja": f"警告を確認する（{len(warnings)}件）",
                "hint_ja": "積算はできますが、確認した方がよい点があります"}
    return {"key": "ready", "target": "export",
            "label_ja": "準備完了：内訳書を出力できます",
            "hint_ja": "数量は最新です。画面下の「内訳書」タブで確認・出力できます"}


async def _org_project(db: AsyncSession, project_id: UUID, org_id: UUID) -> Project:
    result = await db.execute(
        select(Project).where(Project.id == project_id)
        .where(Project.organization_id == org_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


async def _uncalculated_members(db: AsyncSession, project: Project) -> dict | None:
    """積算し終えた後も、寸法・形が決まらず数量に入らない部材（件数と名前 5 つまで）。無ければ None。

    要再計算の印の後に済んだ積算が「決まらない形が残る」と言い、今も残っている時だけ答える（1 回目の積算・
    部材を直した後は None＝積算を実行する）。印だけを見ると、積算しても消えない案件で「積算を実行する」が続く。
    """
    last = (await db.execute(
        select(BackgroundTask.status, BackgroundTask.result, BackgroundTask.created_at)
        .where(BackgroundTask.name == f"Calculate Quantities for Project {project.id}")
        .order_by(BackgroundTask.created_at.desc(), BackgroundTask.id).limit(1))).first()
    result = (last.result or {}) if last is not None else {}
    if last is None or last.status != TaskStatus.COMPLETED or not result.get("cache_ineligible_count"):
        return None
    # 積算式・壁の答え・底盤の既定に失敗したときは、先に積算をやり直す。
    if (result.get("estimation_a") or {}).get("error") or any(
        (result.get(key) or {}).get("status") == "error" for key in ("wall_answers", "base_slab_defaults")
    ):
        return None
    # 頼んだ後に立った印は、積算の間に入力が変わったということ（積算をやり直す）。積算が自分で立てた印は除く
    asked = last.created_at.astimezone(timezone.utc).replace(tzinfo=None) if last.created_at.tzinfo else last.created_at
    if project.calculation_stale_at > asked and project.calculation_stale_reason not in CALCULATION_START_REASONS:
        return None
    count = (await db.execute(COUNT_GEOMETRY_HASH_INELIGIBLE, {"project_id": str(project.id)})).scalar_one()
    if not count:
        return None
    missing = (await db.execute(text(f"""
        SELECT m.name, f.id AS floor_id FROM members m JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :pid AND NOT COALESCE(m.is_deleted, false)
          AND NOT COALESCE(({solid_dimensions_valid_sql()}), FALSE)
          AND NOT (m.type = ANY(:special))
        ORDER BY f.elevation, m.name"""), {"pid": str(project.id), "special": list(SPECIAL_TYPES)})).all()
    return {"count": int(count), "names": sorted({row.name for row in missing if row.name})[:5],
            "floor_id": str(missing[0].floor_id) if missing else None}


async def _slab_beam_contact_members(db: AsyncSession, project_id: UUID) -> dict | None:
    """土間（形の計算の補正層と同じ見分け方）と基礎梁の数。どちらかが 0 なら None"""
    from src.services.spatial_calculation_service_v2 import LATE_SLAB_CONDITION_SQL

    row = (await db.execute(text(f"""
        SELECT COUNT(*) FILTER (WHERE {LATE_SLAB_CONDITION_SQL}) AS slabs,
               COUNT(*) FILTER (WHERE m.type = 'FGB') AS beams
        FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
    """), {"pid": str(project_id)})).one()
    if not row.slabs or not row.beams:
        return None
    return {"slabs": int(row.slabs), "beams": int(row.beams)}


@router.get("/projects/{project_id}/readiness")
async def get_readiness(
    project_id: UUID,
    threshold: float = Query(0.7, ge=0.0, le=1.0, description="要確認とみなす確信度の閾値"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    return await readiness_of(db, await _org_project(db, project_id, org_id), threshold)


async def readiness_of(db: AsyncSession, project: Project, threshold: float = 0.7, *,
                       coverage: dict | None = None, watch: dict | None = None) -> dict:
    """積算準備の本体（呼出元で組織の範囲を確かめた案件だけ）。coverage・watch を渡すと、確定前の確認で
    頁の確かめと見張りを流し直さない（質問の一覧が同じ結果を使う・2026-11-22 C4）"""
    project_id = project.id
    items: list[dict] = []

    def add(key: str, level: str, label: str, count=None, hint: str | None = None):
        items.append({"key": key, "level": level, "label_ja": label,
                      "count": count, "hint_ja": hint})

    # --- 要再計算（2026-08-03 段階4-6） ---
    # 保存されている数量が、現在の入力（部材・開口・通り芯・案件設定）より古い状態。
    # 段階4-2 で帳票が出力時に再計算しなくなったため、ここで言わないと
    # **古い数量がそのまま元請へ出る**。積算前ゲート（confirmReadinessGate）と
    # 出力前の確認は同じこの一覧を見るので、両方でこの警告が出る。
    #
    # level は warning（error にしない）。数量そのものは存在していて出力自体は
    # 成立するし、error にすると積算の実行までブロックしてしまう
    # ＝古い状態から抜け出す唯一の手段を塞ぐ。
    stale = staleness_of(project)
    if stale:
        add("calculation_stale", "warning", "再計算が必要です", None,
            f"{stale['reason_ja'] or '計算の未完了'}。{stale['message_ja']}")
        uncalculated = await _uncalculated_members(db, project)
        if uncalculated:
            items[-1]["uncalculated"] = uncalculated

    # --- 部材（積算の物理的前提） ---
    row = (await db.execute(text("""
        SELECT count(*) AS total,
               count(*) FILTER (WHERE m.type = 'COL') AS columns,
               count(*) FILTER (WHERE COALESCE(m.confidence_score, 1.0) < :th
                                AND COALESCE(m.is_confirmed, false) = false
                                AND COALESCE(m.is_locked, false) = false) AS needs_review
        FROM members m JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
    """), {"pid": str(project_id), "th": threshold})).first()
    total, columns, needs_review = row[0], row[1], row[2]

    if total == 0:
        add("members", "error", "部材がありません",
            0, "図面の取り込みか手動追加を行ってください（このままでは積算できません）")
    else:
        add("members", "ok", f"部材 {total} 件", total)
        # 壁式構造（積算の設定・2026-11-11）を選んだ案件は柱が無いのが普通なので出さない
        if columns == 0 and resolve_calculation_options(project.settings)["structure_type"] != "wall":
            add("columns", "warning", "柱が0本です",
                0, "壁式構造なら「積算の設定」で壁式構造を選んでください。"
                   "そうでなければ拾い漏れの可能性があります。図面と見比べてください")
        if needs_review > 0:
            add("needs_review", "warning", f"要確認部材 {needs_review} 件",
                needs_review, "AI検査官モードで確信度の低い部材を確認してください")

    # --- 積算の設定（2026-11-11） ---
    # 案件ごとに選ぶ 4 つの扱い。value は計算が使う値（calculation_constants.resolve_* と同じ）、
    # default は基準どおりの既定。画面の「積算の設定」はこの項目を読む（常に出す）
    settings_now = project.settings or {}
    resolved = resolve_calculation_options(settings_now)
    items.append({
        "key": "calculation_settings", "level": "ok", "label_ja": "積算の設定", "count": None,
        "hint_ja": calculation_settings_summary(settings_now),
        "settings": {key: {"value": resolved[key], "default": default}
                     for key, default in QUANTITY_OPTION_DEFAULTS.items()},
        # 土間と基礎梁の両方がある案件だけ「土間は基礎梁の後に打ちますか」を問いの一覧に個別に出す（2026-11-24・問 C-008）。
        # 部材の数だけ（接しているかは計算の根拠が持つ）。どちらかが無ければ None（聞かない）
        "slab_beam_contact_members": await _slab_beam_contact_members(db, project_id),
    })

    # --- 底盤の可能性がある床板（2026-11-11） ---
    # 地面に打つ底盤・土間の平らな底面は型枠ではない（基準 第4編第2章第2節 (1)4)②）。
    # 部材のデータだけでは決まらないので候補を示し、人が「計上しない」を選ぶ（自動では変えない）
    # 2026-11-14（決め 2）: 答えるまで床板として数えている底面の型枠の量を添える（数えすぎの恐れの側・最後の計算の値）
    candidates = await base_slab_candidates_with_bottoms(db, project_id)
    if candidates:
        known = [c["bottom_m2"] for c in candidates if c["bottom_m2"] is not None]
        items.append({
            "key": "base_slab_candidates", "level": "warning", "label_ja": "底盤の可能性がある床板",
            "count": len(candidates),
            "hint_ja": ("地面に打つ底盤は底面型枠を「計上しない」に、床板として数えるものは「計上する」にすると、"
                        "この一覧から外れます（基準 第4編第2章第2節 (1)4)②）"),
            "members": candidates,
            # 量の分かる床板が無い時は 0 にせず None（未確認を 0 に置き換えない・2026-11-14 レビュー）
            "bottom_m2": round(sum(known), 1) if known else None,
            "bottom_unknown_count": len(candidates) - len(known),
            "overcount_ja": ((f"答えるまで、底面 約{amount_number(sum(known))}㎡ を型枠に数えています（底盤なら型枠ではありません）"
                              + (f"。ほか {len(candidates) - len(known)} 枚は量が分かりません" if len(known) < len(candidates) else ""))
                             if known else
                             f"答えるまで床板として底面も型枠に数えますが、"
                             f"{f'{len(candidates)} 枚とも' if len(candidates) > 1 else ''}底面の量が分かりません"
                             "（未計算など。底盤なら型枠ではありません）"),
        })

    # --- 既定で底盤として扱う床板（2026-11-30・決定 27・板 T-D0） ---
    # 記号 FS・耐圧スラブは判断表の確定の行（ER-DRW-18・ER-BAS-01・ER-FBM-03）どおり、人の答えを待たずに底盤にする。
    # 答えは要らないので確かめの 1 行（質問の一覧では「既定で進んでいる」）。人は「計上する」などで変えられる
    defaults = await base_slab_default_rows(db, project_id)
    if defaults:
        pending = sum(1 for row in defaults if row["pending"])
        items.append({
            "key": "base_slab_defaults", "level": "info", "state": "default",
            "label_ja": "既定で底盤として扱う床板", "count": len(defaults),
            "hint_ja": (f"記号 FS・耐圧スラブの床板 {len(defaults)} 枚を底盤として扱い、底面を型枠に数えません"
                        "（基準 第4編第2章第2節 2(1)4)②）。接する基礎梁の側面からは盤の厚みの分を引きます"
                        + (f"。うち {pending} 枚は次の計算から" if pending else "")
                        + "。床板として数える時は「計上する」を選んでください"),
            "members": defaults,
        })

    # --- 通り芯ラベルの重複 ---
    # 通り芯は梁・壁の長さを決める正典。同じラベルが2本あるとラベル→座標の解決が
    # 後勝ちになり、**間違った長さのまま計算が完走する**（エラーにならず気づけない）。
    # 新規登録は API 側で拒否済みだが、既に入っている重複は
    # 「どちらが図面の値か」を人が図面で確かめないと決められないため自動統合しない。
    # ここで名指しして人に直してもらう（2026-07-31 翔さん判断）
    dup_rows = (await db.execute(text("""
        SELECT g.axis_type, g.label, count(*) AS n
        FROM grids g JOIN floors f ON g.floor_id = f.id
        WHERE f.project_id = :pid
        GROUP BY g.floor_id, g.axis_type, g.label
        HAVING count(*) > 1
        ORDER BY g.axis_type, g.label
    """), {"pid": str(project_id)})).all()
    if dup_rows:
        names = "・".join(f"{r[1]}（{r[2]}本）" for r in dup_rows[:5])
        add("grid_duplicates", "warning",
            f"通り芯ラベルの重複 {len(dup_rows)} 件", len(dup_rows),
            f"{names}。同じラベルが複数あると梁や壁の長さが取り違えられます。"
            f"図面と見比べて余分な方を削除してください")

    # --- 通り芯のスパン合計 vs 建物全長（自己整合・2026-08-06 実案件教訓） ---
    # 実案件で通り芯寸法7箇所の誤読（25〜50mm）が起き、検出できたのは CAD 原図との
    # 機械照合だけだった。最も安価な常設の検算として「両端の通り芯間の距離 =
    # 申告された建物全長（anchors WIDTH/DEPTH）」を階×軸ごとに突き合わせる。
    # 差 50mm 超で名指し警告。anchors が無い案件（手動投入等）は出さない。
    # 自動補正はしない（どちらが図面の正かは人しか決められない = grid_duplicates と同じ判断）
    # 階別の値がある軸はそれを使う。旧案件全体の値は未登録の階・軸だけに適用する。
    span_rows = (await db.execute(text("""
        WITH spans AS (
            SELECT f.id, f.name, g.axis_type, MAX(g.coordinate) - MIN(g.coordinate) AS span
            FROM grids g JOIN floors f ON g.floor_id = f.id
            WHERE f.project_id = :pid
            GROUP BY f.id, f.name, g.axis_type HAVING count(*) >= 2
        ), dimensions AS (
            SELECT floor_id, length,
                   CASE WHEN type ILIKE '%WIDTH%' THEN 'X' WHEN type ILIKE '%DEPTH%' THEN 'Y' END AS axis
            FROM anchors WHERE project_id = :pid AND length IS NOT NULL AND NOT is_partial
        )
        SELECT DISTINCT s.name, s.axis_type, s.span, a.length
        FROM spans s JOIN dimensions a ON a.axis = s.axis_type
        WHERE a.floor_id = s.id OR (a.floor_id IS NULL AND NOT EXISTS (
            SELECT 1 FROM dimensions own WHERE own.floor_id = s.id AND own.axis = s.axis_type
        ))
        ORDER BY s.name, s.axis_type, a.length
    """), {"pid": str(project_id)})).all()
    mismatches = []
    for floor_name, axis, span, expected in span_rows:
        diff_mm = abs(float(span) - expected) * 1000.0
        if diff_mm > 50.0:
            mismatches.append((floor_name, axis, float(span), expected, diff_mm))
    if mismatches:
        names = "・".join(
            f"{fn} {ax}軸（両端間 {sp:.3f}m / 全長 {exp:.3f}m・差 {dm:.0f}mm）"
            for fn, ax, sp, exp, dm in mismatches[:4])
        add("grid_total_mismatch", "warning",
            f"通り芯と建物全長の食い違い {len(mismatches)} 件", len(mismatches),
            f"{names}。通り芯の座標か全長のどちらかに読み違いがある可能性があります。"
            f"図面の寸法線と見比べて通り芯表を確認してください")

    # --- 数量に反映されない開口（2026-08-01 段階1-4 是正） ---
    # 開口の控除が効くのは壁(WAL)・スラブ(SLB)だけ（OPENING_AWARE_TYPES）。
    # それ以外の部材に付いた開口は積算の根拠文に「反映していない」と残るものの、
    # 根拠文は部材を1つずつ開かないと読めず、実質誰の目にも触れない。
    # 案件単位でここに出し、「取込やAIが柱・梁に開口を付けた」を人が入口で気づけるようにする。
    # 自動で型を直したり控除したりはしない（図面を見ないと正解が決まらない＝人が決める）。
    unreflected = (await db.execute(text("""
        SELECT m.type, m.name, count(o.id) AS n
        FROM openings o
        JOIN members m ON o.member_id = m.id
        JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :pid
          AND COALESCE(m.is_deleted, false) = false
          AND NOT (m.type = ANY(:aware))
        GROUP BY m.id, m.type, m.name
        ORDER BY n DESC, m.name
    """), {"pid": str(project_id), "aware": list(OPENING_AWARE_TYPES)})).all()
    if unreflected:
        n_openings = sum(r[2] for r in unreflected)
        names = "・".join(f"{r[1] or '(無名)'}（{r[0]}）" for r in unreflected[:5])
        more = f" 他{len(unreflected) - 5}部材" if len(unreflected) > 5 else ""
        add("unreflected_openings", "warning",
            f"数量に反映されない開口 {n_openings} 件", n_openings,
            f"{names}{more} に開口が登録されていますが、開口の控除は壁(WAL)・スラブ(SLB)"
            f"にしか効きません。数量はこの開口の分だけ多いままです。"
            f"部材の種別が図面どおりか確認してください（種別を直せば控除されます）")

    placement_issues = await project_opening_placement_issues(db, project_id)
    if placement_issues:
        add("opening_placement", "warning", f"壁の開口位置が未解決 {len(placement_issues)} 件",
            len(placement_issues),
            "開口が重複、または壁の範囲を超えています。部材の開口一覧で寸法・位置を修正し、"
            "積算を再実行してください。未解決のまま承認はできません")

    # --- 開口の未登録（S9・2026-08-07 実案件教訓） ---
    # 実案件で蓋スラブの円形開口・マンホール群が未控除のまま数量が確定しかけた。
    # 壁・スラブが居るのに開口が1件も無い案件は「控除漏れの可能性」として名指しする。
    # 開口の無い建物も実在するため warning 止まり（積算は止めない・判断は人間）
    opening_stats = (await db.execute(text("""
        SELECT
            count(*) FILTER (WHERE m.type = ANY(:aware)
                             AND COALESCE(m.is_deleted, false) = false) AS aware_members,
            (SELECT count(*) FROM openings o
             JOIN members m2 ON o.member_id = m2.id
             JOIN floors f2 ON m2.floor_id = f2.id
             WHERE f2.project_id = :pid) AS opening_count
        FROM members m JOIN floors f ON m.floor_id = f.id
        WHERE f.project_id = :pid
    """), {"pid": str(project_id), "aware": list(OPENING_AWARE_TYPES)})).first()
    aware_members = opening_stats[0] if opening_stats else 0
    opening_count = opening_stats[1] if opening_stats else 0
    if aware_members > 0 and opening_count == 0:
        add("openings_missing", "warning", "開口が1件も登録されていません", 0,
            "壁・スラブがあるのに開口（窓・扉・階段穴・マンホール等）が未登録です。"
            "図面に開口があるなら控除漏れ＝数量が多いままです。"
            "無い建物ならこの警告は無視してください")
    elif opening_count > 0:
        add("openings_missing", "ok", f"開口 {opening_count} 件", opening_count)

    # --- 小開口の控除下限（S9・開口がある案件だけに問う） ---
    # 既定は基準の 0.5m²（第4編第2章第2節 1(2)3)）。案件設定で上書きした時に印を出す。
    # 既定 0.5m² でも積算は正しく走るため warning でなく ok 表示に留め、
    # 案件で上書きした場合はその値を明示する（黙って違う閾値で計算しない）
    if opening_count > 0:
        settings = project.settings or {}
        threshold_raw = settings.get("small_opening_threshold_m2")
        from src.services.calculation_constants import (
            resolve_small_opening_threshold)
        effective = resolve_small_opening_threshold(settings)
        if threshold_raw is None:
            add("small_opening_threshold", "ok",
                f"小開口の控除下限: {effective} m²（既定）", None,
                "この面積以下の開口は控除しません（公共建築数量積算基準の既定 0.5 m²。"
                "案件設定 small_opening_threshold_m2 で変更できます）")
        else:
            add("small_opening_threshold", "ok",
                f"小開口の控除下限: {effective} m²（案件設定）", None)

    # --- 符号表（2段階読み取りの1段目） ---
    schedule_count = (await db.execute(
        select(func.count()).select_from(MemberSchedule)
        .where(MemberSchedule.project_id == project_id))).scalar_one()
    import_start = await import_start_state(db, project_id)
    if schedule_count == 0:
        add("schedule", "warning", "符号表（断面リスト）が未読込です",
            0, "寸法は伏図のAI読取値だけで決まります。先に「寸法表の読み取り」を推奨します"
            if import_start["schedule_pages"] else
            "寸法は伏図のAI読取値だけで決まります。断面リスト（符号表）の図面があれば先に取り込んでください。"
            "無ければ、伏図から進められます")
        items[-1]["schedule_pages"] = import_start["schedule_pages"]
    else:
        add("schedule", "ok", f"符号表 {schedule_count} 符号", schedule_count)

    # --- 図面保管（失敗調査・再取込・照合の前提） ---
    drawing_count = (await db.execute(
        select(func.count()).select_from(Drawing)
        .where(Drawing.project_id == project_id))).scalar_one()
    if drawing_count == 0:
        add("drawing_stored", "warning", "図面が保管されていません",
            0, "「図面を保管」を使うと再取込・読み取り結果の検算・失敗時の調査ができます")
    else:
        add("drawing_stored", "ok", f"保管図面 {drawing_count} 件", drawing_count)
        # 頁の判定だけ済んだ図面（続きから再開する所）と、取込が動いているか（2026-11-24）
        items[-1]["pending_import"] = import_start["pending_import"]
        items[-1]["import_running"] = import_start["import_running"]
        # 次の一手を決めた事実（判定した頁の役割の件数・直近の取込の失敗の理由）
        items[-1]["page_counts"] = import_start["page_counts"]
        items[-1]["last_failure"] = import_start["last_failure"]
        # AI の費用の上限で止めた取込（続きから読める）
        items[-1]["cost_stop"] = import_start["cost_stop"]

    # --- 直近のAI取込の警告（取り込んだが要確認のまま、を消さない） ---
    last = (await db.execute(text("""
        SELECT result FROM background_tasks
        WHERE name IN (:n1, :n2) ORDER BY created_at DESC LIMIT 1
    """), {"n1": f"ai-import-{project_id}",
           "n2": f"ai-import-batch-{project_id}"})).first()
    if last and last[0]:
        r = last[0]
        if r.get("status") == "warning" and r.get("warnings"):
            add("last_import", "warning",
                f"直近の取込に警告 {len(r['warnings'])} 件",
                len(r["warnings"]), r["warnings"][0].get("message"))
        elif r.get("status") in ("rejected", "failed", "interrupted"):
            add("last_import", "warning", "直近の取込が失敗しています",
                None, r.get("message"))

    scope = await project_calculation_scope(db, project, coverage=coverage, watch=watch)

    # --- 小計に入っていない部材（2026-11-24 W1） ---
    # 寸法の不足・図面との対応の未解決がある部材と、それに関係する部材（同じ階・接する部材・柱）は、集計から外れる（calculation_service と同じ判定）。
    # 積算が済んでいても 0㎡ のままなので、「警告」に混ぜず、次の一手で読取確認へ送る
    outside = scope.get("not_in_total")
    if outside:
        names = "・".join(outside["names"])
        # 外れた部材が無く、仮の値で小計に入れた部材だけが残る時は、仮の件数を出す（2026-11-29 板 T-X0）
        provisional = outside.get("provisional") or 0
        only_provisional = not outside["excluded"] and provisional
        add("not_in_total", "warning",
            f"仮の数量で小計に入れた部材 {provisional} 件（確かめ待ち）" if only_provisional
            else f"数量に入っていない部材 {outside['excluded']} 件"
            + (f"・仮の数量で小計に入れた部材 {provisional} 件" if provisional else ""),
            outside["excluded"] or provisional,
            ("直す部材はもうありません。積算を実行すると仮が外れます" if only_provisional else
             "直す部材はもうありません。積算を実行すると小計に入ります") if outside["target"] == "calculate" else
            (f"{names}など、" if names else "")
            + f"{outside['to_fix']} 件の寸法・天端などを"
            + (f"読取確認（{outside['floor_name']}から）で" if outside["target"] == "review" else "、部材を選んで右のプロパティ欄で")
            + "図面と見比べて確かめると、"
              + ("仮の数量が確かめた数量になります" if only_provisional else
                 f"関係する部材も合わせて {outside['excluded']} 件が小計に入ります"
                 if outside["excluded"] > outside["to_fix"] else "小計に入ります"))
        if outside["target"] == "review" and outside["elsewhere"]:
            items[-1]["hint_ja"] += (f"。うち {outside['elsewhere']} 件は、案件の画面で部材を選び、右のプロパティ欄で直します"
                                     "（階段の段数・読みの食い違い・ロックの解除など）")
        items[-1].update({key: outside[key] for key in ("to_fix", "target", "blocks_floor", "floor_id", "member_id")})

    # --- 高さが同じ階（2026-11-11） ---
    # 高さが同じ階どうしは、別の階の部材との重なり・接続の判定の相手にしない（spatial_queries.floor_pair_sql）。
    # 確定前の確認（FLOORS_SHARE_ELEVATION）と同じ判定: 高さが同じで、部材（立体の外接箱）が実際に
    # 交わる階だけを出す。重ならない別棟を同じ高さの別の階にしただけの案件には出さない（レビューの指摘）。
    # 判定しない設定（cross_floor_contacts=false）では、確定前の確認と同じく出さない
    shared_floors = scope.get("floors_share_elevation") or []
    if shared_floors:
        items.append({
            "key": "floors_share_elevation", "level": "warning", "label_ja": "高さが同じ階があります",
            "count": len(shared_floors),
            "hint_ja": "これらの階どうしは重なりの判定から外しています。階の高さを確かめてください",
            "floors": shared_floors,
        })

    # --- 見落としの疑い（2026-11-12・計画の追記 9） ---
    # ソフトが正解を見ずに見つけた、読めていない・足りない所。止めない（確定前の確認の「確かめる項目」）。
    # 見張りの一覧で、部材を足すか答える。合計は確定前の確認と同じ結果（同じ呼び出しの中で 1 回だけ作る）
    watch = scope.get("watch") or {}
    totals = watch.get("totals") or {}
    if watch.get("error"):
        items.append({
            "key": "watch_suspicions", "level": "warning", "label_ja": "見落としの疑いを確かめられませんでした",
            "count": None, "hint_ja": "見張りの処理に失敗しました。数量は変わりません。開発に知らせてください",
            "totals": totals,
        })
    elif totals.get("unresolved") or watch.get("failed_watches"):
        parts = []
        # 一部の見張りが落ちた（2026-11-21・C0 (4)）: ほかの見張りの疑いは出し、落ちた見張りの名前を添える（疑い 0 で
        # 「疑いなし」に見せない）
        down = watch_down_text(watch)
        if down:
            parts.append(down)
        numbers = amount_range(totals.get("unresolved_low_m2"), totals.get("unresolved_high_m2"))
        if numbers:
            parts.append(f"不足の見込み 約 {numbers}㎡")
        if totals.get("unresolved_unknown"):
            parts.append(f"量の分からない疑い {totals['unresolved_unknown']} 件")
        if totals.get("unresolved") and len(parts) == (1 if down else 0):
            # 量の分かる不足も量の分からない疑いも無い（見込み 0 の問いだけ）。区切りの「。」から始めない（2026-11-14）
            parts.append("量の分かる不足はありません")
        items.append({
            "key": "watch_suspicions", "level": "warning",
            "label_ja": (f"見落としの疑い {totals['unresolved']} 件" if totals.get("unresolved")
                         else "見落としの疑いを一部確かめられませんでした"),
            "count": totals.get("unresolved") or None,
            "hint_ja": "・".join(parts) + ("。見落としの疑いの一覧で、部材を足すか答えてください" if totals.get("unresolved")
                                           else "。数量は変わりません。開発に知らせてください"),
            "totals": totals,
        })
    else:
        items.append({
            "key": "watch_suspicions", "level": "ok",
            "label_ja": (f"見落としの疑い {totals['count']} 件（片付け済み）" if totals.get("count")
                         else "見落としの疑いなし"),
            "count": 0, "hint_ja": None, "totals": totals,
        })

    if scope["issues"]:
        # 見落としの疑いは上の項目で出しているので、ほかの確認があれば先頭にはそちらを出す
        first = next((i for i in scope["issues"] if i["code"] != "WATCH_SUSPICIONS_UNRESOLVED"), scope["issues"][0])
        add("calculation_scope", "warning",
            f"確定前の確認 {len(scope['issues'])} 件（未解決 {scope['summary']['blockers']} 件）",
            len(scope["issues"]), f"{first['message_ja']}。{first['hint_ja']}。承認画面で対象を確認してください")

    errors = len([i for i in items if i["level"] == "error"])
    warnings = len([i for i in items if i["level"] == "warning"])
    return {
        "items": items,
        "calculation_scope": scope,
        # 次の一手（U1・2026-08-10）。items から導くだけ＝判定の正典は items 側
        "next_action": derive_next_action(items),
        "summary": {
            "errors": errors,
            "warnings": warnings,
            "ok": len(items) - errors - warnings,
            "can_calculate": errors == 0,
            "can_approve": scope["summary"]["can_approve"],
            "requires_scope_review": scope["summary"]["requires_scope_review"],
        },
    }


@router.get("/projects/{project_id}/questions")
async def get_questions(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    """質問の一覧（C4・2026-11-22。読むだけ。承認済みの案件も読める）。他社の案件は 404。

    今ある入口（積算準備・確定前の確認・見張り・壁の質問・頁の確かめ）の結果に、聞く順の 7 段と段 5 の部材の順を
    付けて 1 本に並べる。新しい判定はしない（段の付け方は services/question_list.py）。見張りと頁の確かめは 1 回だけ流す
    """
    from src.db.models import Floor
    from src.services.calculation_constants import QUANTITY_OPTION_LABELS, QUANTITY_OPTION_TITLES
    from src.services.drawing_coverage_review import project_drawing_coverage
    from src.services.question_list import build_question_list
    from src.services.wall_questions import wall_questions
    from src.services.watches.service import run_watches
    from src.services.work_zones import load_question as load_work_zone_question

    project = await _org_project(db, project_id, org_id)
    coverage = await project_drawing_coverage(db, project)
    watch = await run_watches(db, project)
    readiness = await readiness_of(db, project, coverage=coverage, watch=watch)
    floors = (await db.execute(select(Floor.name).where(Floor.project_id == project_id)
                               .where(Floor.story_height.is_(None)).order_by(Floor.elevation, Floor.name))).scalars().all()
    failed: list[dict] = []
    walls = None
    try:
        # 壁の質問は最後に読む（読めなくても、ほかの行は出す。理由を failed_sources に残す）
        walls = await wall_questions(db, project_id, project.settings)
    except Exception as exc:  # noqa: BLE001 — 1 つの入口の失敗で一覧全体を止めない
        logger.exception("質問の一覧: 壁の質問を読めませんでした project=%s", project_id)
        failed.append({"source": "walls", "label_ja": "壁の質問", "error": type(exc).__name__})
    zone = None
    try:
        zone = await load_work_zone_question(db, project_id)
    except Exception as exc:  # noqa: BLE001 — 1 つの入口の失敗で一覧全体を止めない
        logger.exception("質問の一覧: 工区の決めごとを読めませんでした project=%s", project_id)
        failed.append({"source": "work_zone", "label_ja": "工区（施工の範囲）", "error": type(exc).__name__})
    settings = project.settings or {}
    return build_question_list(
        readiness, watch=watch, coverage=coverage, walls=walls, floors_without_height=list(floors),
        explicit_settings={key for key in QUANTITY_OPTION_DEFAULTS if key in settings},
        approved=settings.get("status") == "approved",
        option_titles=QUANTITY_OPTION_TITLES, option_labels=QUANTITY_OPTION_LABELS, failed_sources=failed,
        work_zone=zone)
