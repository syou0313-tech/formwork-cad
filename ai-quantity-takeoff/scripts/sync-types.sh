#!/bin/bash
# 型定義同期スクリプト
# バックエンドのPydanticスキーマからフロントエンドのTypeScript型を自動生成

set -e  # エラーが発生したら即座に終了

echo "🔄 Starting type synchronization..."

# Step 1: バックエンドでopenapi.jsonを生成
echo "📝 Generating OpenAPI schema..."
docker-compose exec api python scripts/generate_openapi.py

# Step 2: フロントエンドでTypeScript型を生成
echo "🔨 Generating TypeScript types..."
docker-compose exec web npm run generate-api

echo "✅ Type synchronization completed successfully!"
echo "📁 Generated files: frontend/src/api/generated/"
