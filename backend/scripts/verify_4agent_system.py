#!/usr/bin/env python
# 翔理論 v6.0: 4エージェントシステム検証スクリプト
# Decomposer -> Executor -> Verifier -> Synthesizer フローの確認

import asyncio
import sys
import logging
import json
from pathlib import Path

# パス設定
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.agents.langgraph_orchestrator import LangGraphOrchestrator

def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler("verification.log", encoding='utf-8'),
            logging.StreamHandler()
        ]
    )

async def main():
    setup_logging()
    
    # テスト対象画像
    if len(sys.argv) > 1:
        image_path = sys.argv[1]
    else:
        # デフォルト（存在確認が必要）
        image_path = "uploads/新栄1丁目　構造図_page_10.png"
        
    if not Path(image_path).exists():
        # 絶対パスでトライ
        image_path = str(Path(__file__).parent.parent / "uploads" / "新栄1丁目　構造図_page_10.png")
        if not Path(image_path).exists():
            print(f"Error: Image not found at {image_path}")
            sys.exit(1)

    print(f"=== 4エージェントシステム検証開始: {image_path} ===")
    
    orchestrator = LangGraphOrchestrator(scale_mm_per_pixel=35.0)
    
    # 実行
    result_json = await orchestrator.run_workflow(image_path)
    
    # 結果サマリー表示
    print("\n" + "="*50)
    print("Verification Result Summary")
    print("="*50)
    
    members = result_json.get("members", [])
    print(f"Total Detected Members: {len(members)}")
    
    # タイプ別カウント
    type_counts = {}
    for m in members:
        t = m["type"]
        type_counts[t] = type_counts.get(t, 0) + 1
    
    for t, c in type_counts.items():
        print(f"  - {t}: {c}")
        
    print(f"\nMetadata: {result_json.get('metadata', {})}")
    print(f"Warnings: {len(result_json.get('warnings', []))}")
    for w in result_json.get('warnings', []):
        print(f"  ! {w}")
        
    # JSON保存
    out_path = Path(image_path).parent / "v6_detected_structure.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result_json, f, indent=2, ensure_ascii=False)
        
    print(f"\nResult saved to: {out_path}")
    print("="*50)

if __name__ == "__main__":
    asyncio.run(main())
