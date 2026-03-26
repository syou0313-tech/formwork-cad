"""
フィードバックループ機能

llm_engine.pyに追加する関数
"""

async def analyze_with_feedback_loop(
    image_path: str,
    project_id: str,
    db,
    max_iterations: int = 3
) -> dict:
    """
    フィードバックループ付きAI分析
    
    幾何学的矛盾を検出したら、AIに再考させる。
    最大3回まで反復し、矛盾がなくなるまで繰り返す。
    
    Args:
        image_path: 図面画像のパス
        project_id: プロジェクトID
        db: データベースセッション
        max_iterations: 最大反復回数
    
    Returns:
        最終的な分析結果
    """
    from app.services.geometry_validator import GeometryValidator
    from app.services.llm_engine import analyze_image_with_gemini
    
    print(f"\n{'='*60}")
    print(f"🔄 [FEEDBACK LOOP] 開始: {project_id}")
    print(f"{'='*60}\n")
    
    validator = GeometryValidator(db)
    
    for iteration in range(max_iterations):
        print(f"\n🔄 [ITERATION {iteration + 1}/{max_iterations}]")
        print("-" * 60)
        
        # AI分析
        if iteration == 0:
            print("📊 初回分析を実行中...")
            result = await analyze_image_with_gemini(image_path)
        else:
            print(f"🔁 再分析を実行中（{iteration}回目）...")
            # フィードバックプロンプト生成
            feedback_prompt = generate_feedback_prompt(contradictions)
            print(f"\n📝 フィードバックプロンプト:\n{feedback_prompt}\n")
            
            # 追加プロンプトで再分析
            result = await analyze_image_with_gemini(
                image_path,
                additional_context=feedback_prompt
            )
        
        # TODO: データベースに一時保存
        # await save_temp_result(project_id, result, db)
        
        # 幾何学的検証
        print("🔍 幾何学的検証を実行中...")
        contradictions = await validator.detect_contradictions(project_id)
        
        if not contradictions:
            print(f"\n✅ [SUCCESS] 矛盾なし！{iteration + 1}回目で収束しました。")
            print(f"{'='*60}\n")
            return {
                "result": result,
                "iterations": iteration + 1,
                "contradictions": [],
                "converged": True
            }
        
        print(f"\n⚠️  {len(contradictions)}件の矛盾を検出:")
        for c in contradictions[:5]:  # 最初の5件のみ表示
            print(f"   - [{c.severity.upper()}] {c.type}: {c.message}")
        if len(contradictions) > 5:
            print(f"   ... 他{len(contradictions) - 5}件")
    
    # 最大反復回数に達した
    print(f"\n⚠️  [WARNING] 最大反復回数（{max_iterations}回）に達しました。")
    print(f"   最終的に{len(contradictions)}件の矛盾が残っています。")
    print(f"{'='*60}\n")
    
    return {
        "result": result,
        "iterations": max_iterations,
        "contradictions": [c.dict() for c in contradictions],
        "converged": False
    }


def generate_feedback_prompt(contradictions: list) -> str:
    """
    フィードバックプロンプト生成
    
    検出された矛盾をもとに、AIに再考を促すプロンプトを生成する。
    
    Args:
        contradictions: 検出された矛盾のリスト
    
    Returns:
        フィードバックプロンプト
    """
    messages = []
    
    for c in contradictions:
        if c.type == "floating_wall":
            messages.append(
                f"❌ 壁（ID: {c.element_id}）が柱と接続していません。\n"
                f"   → 壁の端点に柱があるか確認してください。"
            )
        elif c.type == "floating_beam":
            messages.append(
                f"❌ 梁（ID: {c.element_id}）が柱と接続していません。\n"
                f"   → 梁の両端に柱があるか確認してください。"
            )
        elif c.type == "overlapping_members":
            messages.append(
                f"❌ 同じ位置に複数の部材が存在します（ID: {c.element_id}）。\n"
                f"   → 重複認識の可能性があります。"
            )
        elif c.type == "area_anomaly":
            messages.append(
                f"⚠️  面積異常（ID: {c.element_id}）: {c.message}\n"
                f"   → 部材の範囲を確認してください。"
            )
    
    feedback = f"""
【前回の分析結果に以下の問題がありました】

{chr(10).join(messages)}

【再分析の指示】
これらの問題を考慮して、再度分析してください。
特に以下の点に注意してください：

1. 部材の接続関係を正確に認識してください
2. 壁は必ず柱と接続している必要があります
3. 梁は両端が柱に支持されている必要があります
4. 同じ部材を重複して認識しないでください
5. 部材の範囲（面積）が妥当か確認してください

より正確な認識結果を期待しています。
"""
    
    return feedback
