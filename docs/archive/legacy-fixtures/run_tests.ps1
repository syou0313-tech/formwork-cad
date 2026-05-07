# Test Runner Script
Write-Host "🧪 Setting up Test Environment..."

# 1. Start Server in Background
$serverProcess = Start-Process -FilePath "python" -ArgumentList "-m uvicorn src.main:app --host 127.0.0.1 --port 8000" -PassThru -WindowStyle Hidden -RedirectStandardOutput "server.log" -RedirectStandardError "server.err"

Write-Host "⏳ Waiting for server to start (10s)..."
Start-Sleep -Seconds 10

try {
    # 2. Run Playwright Tests
    Write-Host "🏃 Running E2E Tests..."
    # pytest options: -v (verbose), -s (show stdout/stderr)
    pytest tests/e2e/test_main_flow.py -v -s -k "test_create_project"
}
finally {
    # 3. Cleanup Server
    Write-Host "🛑 Stopping Server..."
    Stop-Process -Id $serverProcess.Id -Force
    Write-Host "✅ Test run complete."
}
