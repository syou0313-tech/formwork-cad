"""
beamsエンドポイントのエラー詳細を取得
"""
import requests

response = requests.get("http://localhost:8085/api/spatial/beams/test-project-id")
print(f"Status: {response.status_code}")
print(f"Headers: {response.headers}")
print(f"Body: {response.text}")
