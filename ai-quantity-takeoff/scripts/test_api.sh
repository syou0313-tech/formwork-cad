#!/bin/bash
set -e

echo "=== Testing Column Creation API ==="

# 1. Create Project
echo "1. Creating project..."
PROJECT_RESPONSE=$(curl -s -X POST "http://localhost:8085/api/projects/" \
  -H "Content-Type: application/json" \
  -d '{"name":"Test Project","description":"API Test"}')

PROJECT_ID=$(echo $PROJECT_RESPONSE | grep -oP '"id":"\K[^"]+' | head -1)
echo "Project ID: $PROJECT_ID"

# 2. Create Column
echo ""
echo "2. Creating column..."
COLUMN_RESPONSE=$(curl -s -w "\nHTTP_STATUS:%{http_code}" -X POST "http://localhost:8085/api/spatial/columns" \
  -H "Content-Type: application/json" \
  -d "{
    \"project_id\": \"$PROJECT_ID\",
    \"geometry\": \"POLYGON((0 0, 0.5 0, 0.5 0.5, 0 0.5, 0 0))\",
    \"width_mm\": 500,
    \"depth_mm\": 500,
    \"height_mm\": 3000,
    \"column_type_name\": \"C1\"
  }")

echo "Response:"
echo "$COLUMN_RESPONSE"
