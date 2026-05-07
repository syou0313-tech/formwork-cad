# Formwork System Reproduction Script for Windows (PowerShell)
# -------------------------------------------------------------
Write-Host "🚧 Starting Reproduction Process for Formwork Estimation System..." -ForegroundColor Cyan

# 1. Check Python
$pythonParams = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonParams) {
    Write-Error "Python is not installed. Please install Python 3.10+ from python.org or Microsoft Store."
    exit 1
}
Write-Host "✅ Python found."

# 2. Setup Virtual Environment (venv)
$venvPath = ".\venv"
if (-not (Test-Path $venvPath)) {
    Write-Host "📦 Creating virtual environment..."
    python -m venv venv
} else {
    Write-Host "ℹ️  Virtual environment already exists."
}

# 3. Activate venv & Install dependencies
Write-Host "⬇️  Installing dependencies..."
# Activation syntax for PowerShell
& .\venv\Scripts\Activate.ps1

if (Test-Path "requirements.txt") {
    pip install -r requirements.txt
    Write-Host "✅ Dependencies installed."
} else {
    Write-Warning "requirements.txt not found. Skipping dependency installation."
}

# 4. Initialize Database
Write-Host "🗄️  Checking Database..."
if (-not (Test-Path "formwork.db")) {
    Write-Host "   Database not found. It will be auto-created on first run via SQLAlchemy."
}

# 5. Create .env file if missing
if (-not (Test-Path ".env")) {
    Write-Host "🔑 Creating .env template..."
    Set-Content -Path ".env" -Value "OPENAI_API_KEY=your_api_key_here"
    Write-Warning "⚠️  Please update .env with your actual OpenAI API Key!"
}

# 6. Launch Application
Write-Host "🚀 Launching System..."
Write-Host "   Frontend: http://localhost:8000"
Write-Host "   Docs:     http://localhost:8000/docs"
Write-Host "---------------------------------------------------"

# Run FastAPI using uvicorn directly
# Use Start-Process to open in new window if preferred, or run blocking
python -m uvicorn src.main:app --reload --host 0.0.0.0 --port 8000

# Deactivate on exit (rarely reached in run mode)
# deactivate
