"""案件の「積算準備」チェックリスト API（WS-F・2026-07-31 import-trust プラン）

「足りない物を人間に促す」の実装。何が揃っていて何が足りないかを
案件単位で返し、UI はヘッダーのチップ列＋積算実行前ゲートで表示する。
判定は防御でなく導線（feedback_function_over_guards）: error は「積算が
物理的に成立しない」場合のみ。それ以外は warning ＝確認の上で実行可。
"""
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_org_id, get_current_user, get_db
from src.db.models import Drawing, MemberSchedule, Project, User
from src.services.calculation_constants import OPENING_AWARE_TYPES
from src.services.calculation_staleness import staleness_of
from src.services.opening_input_review import project_opening_placement_issues
from src.services.calculation_scope_review import project_calculation_scope

logger = logging.getLogger(__name__)
router = APIRouter()


def derive_next_action(items: list[dict]) -> dict:
    """readiness の項目一覧から「次の一手」を1つだけ導く（U1・2026-08-10）。

    「今どこまで進んでいて、次に何をすべきか」を利用者の仕事の順
    （図面を保管 → 符号表を読む → 伏図を取り込む → 積算 → 警告確認 → 出力）で返す。
    判定の材料は readiness が既に計算した items だけ＝物差しを2本にしない。
    純関数（DBを見ない）: 6状態の分岐はテストで固定する。

    target はフロントの遷移先の語彙:
        import_wizard = 図面一括取込ウィザードを開く（保管・符号表・伏図を内包）
        calculate     = 積算を実行する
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
    if level("schedule") == "warning":
        return {"key": "read_schedule", "target": "import_wizard",
                "label_ja": "断面リスト（符号表）を読み取る",
                "hint_ja": "寸法の正しさは符号表が土台です。伏図より先に読み取ります"}
    if level("members") == "error":
        return {"key": "import_plan", "target": "import_wizard",
                "label_ja": "伏図を取り込む",
                "hint_ja": "伏図から部材を取り込むと積算できるようになります"}
    if level("calculation_stale") == "warning":
        return {"key": "run_calculation", "target": "calculate",
                "label_ja": "積算を実行する",
                "hint_ja": by["calculation_stale"].get("hint_ja")
                or "入力が変わっています。積算を実行して数量を最新にしてください"}
    warnings = [i for i in items if i["level"] == "warning"]
    if warnings:
        return {"key": "check_warnings", "target": "warnings",
                "count": len(warnings),
                "label_ja": f"警告を確認する（{len(warnings)}件）",
                "hint_ja": "積算はできますが、確認した方がよい点があります"}
    return {"key": "ready", "target": "export",
            "label_ja": "準備完了：内訳書を出力できます",
            "hint_ja": "数量は最新です。画面下の「内訳書」タブで確認・出力できます"}


@router.get("/projects/{project_id}/readiness")
async def get_readiness(
    project_id: UUID,
    threshold: float = Query(0.7, ge=0.0, le=1.0, description="要確認とみなす確信度の閾値"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: UUID = Depends(get_current_org_id),
):
    result = await db.execute(
        select(Project).where(Project.id == project_id)
        .where(Project.organization_id == org_id))
    project = result.scalar_one_or_none()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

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
        add("calculation_stale", "warning", "数字が古くなっています（要再計算）", None,
            f"{stale['reason_ja'] or '入力の変更'}の後、まだ再計算していません。"
            f"このまま出力すると変更前の数量が出ます。積算を実行してください")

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
        if columns == 0:
            add("columns", "warning", "柱が0本です",
                0, "壁式構造でなければ拾い漏れの可能性があります。図面と見比べてください")
        if needs_review > 0:
            add("needs_review", "warning", f"要確認部材 {needs_review} 件",
                needs_review, "AI検査官モードで確信度の低い部材を確認してください")

        # --- 小口（端部の見付け面）の扱い ---
        # スラブ小口・梁端部小口を型枠に計上するかは「現場による」（檀社長ヒアリング回答）。
        # 会社の固定ルールにせず、**図面を読み込んで解析した後に人間へ問う**（翔さん指示 2026-07-31）。
        # 部材が入って初めて意味を持つ問いなので、解析済み（total > 0）のときだけ出す。
        settings = project.settings or {}
        policy = settings.get("edge_face_policy")
        if policy not in ("include", "exclude"):
            add("edge_face_policy", "warning", "小口の扱いが未確定です", None,
                "スラブ・梁の端部（小口）を型枠に拾うかは現場によって変わります。"
                "この案件でどちらにするかを選んでください")
        else:
            add("edge_face_policy", "ok",
                f"小口: {'拾う' if policy == 'include' else '拾わない'}", None)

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
    anchor_rows = (await db.execute(text(
        "SELECT type, length FROM anchors WHERE project_id = :pid"
    ), {"pid": str(project_id)})).all()
    anchor_by_axis: dict[str, float] = {}
    for r in anchor_rows:
        atype = (r[0] or "").upper()
        if "WIDTH" in atype and r[1] is not None:
            anchor_by_axis["X"] = float(r[1])
        elif "DEPTH" in atype and r[1] is not None:
            anchor_by_axis["Y"] = float(r[1])
    if anchor_by_axis:
        span_rows = (await db.execute(text("""
            SELECT f.name, g.axis_type,
                   MAX(g.coordinate) - MIN(g.coordinate) AS span
            FROM grids g JOIN floors f ON g.floor_id = f.id
            WHERE f.project_id = :pid
            GROUP BY f.id, f.name, g.axis_type
            HAVING count(*) >= 2
            ORDER BY f.name, g.axis_type
        """), {"pid": str(project_id)})).all()
        mismatches = []
        for floor_name, axis, span in span_rows:
            expected = anchor_by_axis.get(axis)
            if expected is None:
                continue
            diff_mm = abs(float(span) - expected) * 1000.0
            if diff_mm > 50.0:
                mismatches.append(
                    (floor_name, axis, float(span), expected, diff_mm))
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
    # 基準の中身（0.5m²のままでよいか）は檀社長未決＝器だけ用意（edge_face と同じ扱い）。
    # 既定 0.5m² でも積算は正しく走るため warning でなく ok 表示に留め、
    # 案件で上書きした場合はその値を明示する（黙って違う閾値で計算しない）
    if opening_count > 0:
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
    if schedule_count == 0:
        add("schedule", "warning", "符号表（断面リスト）が未読込です",
            0, "寸法は伏図のAI読取値だけで決まります。先に「寸法表の読み取り」を推奨します")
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
        elif r.get("status") in ("rejected", "failed"):
            add("last_import", "warning", "直近の取込が失敗しています",
                None, r.get("message"))

    scope = await project_calculation_scope(db, project)
    if scope["issues"]:
        first = scope["issues"][0]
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
