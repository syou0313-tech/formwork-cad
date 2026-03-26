#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
翔理論 v6.0 - Overnight E2E Test Script
========================================

このスクリプトは、Gemini API の無料枠レート制限を考慮しながら、
E2Eテストを自動的に実行します。

実行方法:
    python backend/scripts/overnight_e2e_test.py

特徴:
- 429エラー時に自動待機・リトライ
- 1分あたり最大15リクエストを守る（安全マージン: 10リクエスト/分）
- 全ての結果をログファイルに保存
- 朝起きたら結果を確認可能

著者: Sho Theory AI Assistant
"""

import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

# パス設定
sys.path.insert(0, str(Path(__file__).parent.parent))

# 環境変数読み込み
from dotenv import load_dotenv
load_dotenv()

# ログ設定
LOG_DIR = Path(__file__).parent.parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / f"overnight_e2e_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger(__name__)

# 設定
RATE_LIMIT_DELAY_SEC = 6  # 1分あたり10リクエスト以下に抑える
MAX_RETRY_ON_429 = 10  # 429エラー時の最大リトライ回数
RETRY_WAIT_SEC = 60  # 429エラー時の待機時間


class OvernightE2ETester:
    """
    夜間バッチテスター
    
    翔理論プロンプトを使って図面を解析し、結果をログに保存する。
    """
    
    def __init__(self):
        self.results = []
        self.errors = []
        self.start_time = None
        
    async def run(self):
        """メインエントリーポイント"""
        self.start_time = datetime.now()
        logger.info("=" * 60)
        logger.info("  翔理論 v6.0 - Overnight E2E Test")
        logger.info("=" * 60)
        logger.info(f"Log file: {LOG_FILE}")
        logger.info(f"Started at: {self.start_time}")
        
        # Gemini Service 初期化
        try:
            from src.services.gemini_service import GeminiService
            self.gemini = GeminiService()
            
            if not self.gemini.is_ready:
                logger.error("GeminiService is not ready. Check GEMINI_API_KEY.")
                return
            
            logger.info("[OK] GeminiService initialized in LIVE mode")
        except Exception as e:
            logger.error(f"Failed to initialize GeminiService: {e}")
            return
        
        # テスト画像を探す
        test_images = self._find_test_images()
        if not test_images:
            logger.warning("No test images found. Creating a simple API test...")
            await self._run_simple_test()
            return
        
        logger.info(f"Found {len(test_images)} test images")
        
        # 各画像をテスト
        for i, image_path in enumerate(test_images):
            logger.info(f"\n--- Test {i+1}/{len(test_images)}: {image_path.name} ---")
            await self._test_image(image_path)
            
            # レート制限を守るため待機
            if i < len(test_images) - 1:
                logger.info(f"Waiting {RATE_LIMIT_DELAY_SEC}s for rate limit...")
                await asyncio.sleep(RATE_LIMIT_DELAY_SEC)
        
        # 結果サマリー
        self._print_summary()
    
    def _find_test_images(self):
        """テスト用画像を探す"""
        uploads_dir = Path(__file__).parent.parent.parent / "uploads"
        images = []
        
        for ext in ["*.jpg", "*.jpeg", "*.png"]:
            images.extend(uploads_dir.rglob(ext))
        
        return images[:10]  # 最大10枚まで
    
    async def _run_simple_test(self):
        """画像なしのシンプルなAPIテスト"""
        logger.info("Running simple API connectivity test...")
        
        for attempt in range(MAX_RETRY_ON_429):
            try:
                response = self.gemini.flash_model.generate_content(
                    "あなたは建築積算の専門家です。「1+1」は何ですか？数字だけで答えてください。"
                )
                result = response.text.strip()
                logger.info(f"API Response: '{result}'")
                
                if "2" in result:
                    logger.info("[SUCCESS] API is working correctly!")
                    self.results.append({"test": "simple_api", "status": "success", "response": result})
                else:
                    logger.warning(f"[WARNING] Unexpected response: {result}")
                    self.results.append({"test": "simple_api", "status": "warning", "response": result})
                
                return
                
            except Exception as e:
                error_str = str(e)
                if "429" in error_str:
                    logger.warning(f"Rate limit hit (attempt {attempt+1}/{MAX_RETRY_ON_429}). Waiting {RETRY_WAIT_SEC}s...")
                    await asyncio.sleep(RETRY_WAIT_SEC)
                else:
                    logger.error(f"API Error: {e}")
                    self.errors.append({"test": "simple_api", "error": str(e)})
                    return
        
        logger.error("Max retries exceeded for simple test")
    
    async def _test_image(self, image_path: Path):
        """画像を使ったE2Eテスト"""
        
        # プロンプト読み込み
        try:
            from src.prompts.executor import get_executor_prompt
            system_prompt = get_executor_prompt("COLUMN_DETECTION")
        except ImportError:
            system_prompt = "あなたは建築積算の専門家です。この図面から柱(Column)を特定してください。"
        
        user_prompt = """
この図面を解析し、以下の情報をJSON形式で抽出してください：
1. 柱（COL）: 符号、断面寸法、位置
2. グリッド情報: X軸、Y軸のラベル

出力形式:
```json
{
  "columns": [
    {"name": "C1", "width_mm": 800, "depth_mm": 800, "grid": "X1-Y1"}
  ],
  "grids": {
    "x_labels": ["X1", "X2", "X3"],
    "y_labels": ["Y1", "Y2"]
  }
}
```
"""
        
        for attempt in range(MAX_RETRY_ON_429):
            try:
                with open(image_path, "rb") as f:
                    image_data = f.read()
                
                result = await self.gemini.analyze_with_prompt(
                    image_data=image_data,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    use_pro=False  # Flash を使用（安価）
                )
                
                if result.get("success"):
                    logger.info(f"[SUCCESS] Analyzed {image_path.name}")
                    logger.info(f"  Members found: {len(result.get('columns', result.get('members', [])))}")
                    self.results.append({
                        "image": str(image_path.name),
                        "status": "success",
                        "data": result
                    })
                else:
                    logger.warning(f"[WARNING] Analysis returned error: {result.get('error')}")
                    self.results.append({
                        "image": str(image_path.name),
                        "status": "warning",
                        "error": result.get("error")
                    })
                
                return
                
            except Exception as e:
                error_str = str(e)
                if "429" in error_str:
                    logger.warning(f"Rate limit (attempt {attempt+1}/{MAX_RETRY_ON_429}). Waiting {RETRY_WAIT_SEC}s...")
                    await asyncio.sleep(RETRY_WAIT_SEC)
                else:
                    logger.error(f"Error analyzing {image_path.name}: {e}")
                    self.errors.append({"image": str(image_path.name), "error": str(e)})
                    return
        
        logger.error(f"Max retries exceeded for {image_path.name}")
        self.errors.append({"image": str(image_path.name), "error": "Max retries exceeded"})
    
    def _print_summary(self):
        """結果サマリーを出力"""
        end_time = datetime.now()
        duration = end_time - self.start_time
        
        logger.info("\n" + "=" * 60)
        logger.info("  TEST SUMMARY")
        logger.info("=" * 60)
        logger.info(f"Started:  {self.start_time}")
        logger.info(f"Finished: {end_time}")
        logger.info(f"Duration: {duration}")
        logger.info(f"")
        logger.info(f"Total Tests:  {len(self.results) + len(self.errors)}")
        logger.info(f"  Success:    {sum(1 for r in self.results if r.get('status') == 'success')}")
        logger.info(f"  Warnings:   {sum(1 for r in self.results if r.get('status') == 'warning')}")
        logger.info(f"  Errors:     {len(self.errors)}")
        logger.info("")
        logger.info(f"Full log saved to: {LOG_FILE}")
        
        # 結果をJSONでも保存
        result_file = LOG_DIR / f"overnight_e2e_result_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        with open(result_file, "w", encoding="utf-8") as f:
            json.dump({
                "start_time": str(self.start_time),
                "end_time": str(end_time),
                "duration_seconds": duration.total_seconds(),
                "results": self.results,
                "errors": self.errors
            }, f, ensure_ascii=False, indent=2)
        
        logger.info(f"Results JSON: {result_file}")
        logger.info("=" * 60)


async def main():
    tester = OvernightE2ETester()
    await tester.run()


if __name__ == "__main__":
    print("""
================================================================
        Sho Theory v6.0 - Overnight E2E Test Runner
                                                              
  This script runs E2E tests with Gemini API rate limiting.
  It will auto-retry on 429 errors.
                                                              
  Press Ctrl+C to stop.
================================================================
""")
    asyncio.run(main())
