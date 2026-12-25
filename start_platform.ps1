# start_platform.ps1 — One-click launcher for Autonomous Cable Tender & Bid Platform v2.0
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host " Autonomous Cable Tender & Bid Engineering Platform v2.0" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# Ensure SQLite Parametric PIM & Tender Feed DB is initialized
& "$Root\.venv\Scripts\python.exe" "$Root\setup_sql.py"

Write-Host "`nStarting FastAPI Backend on http://127.0.0.1:9571 ..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root'; .\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 9571 --reload"

Write-Host "Starting React 19 Bid Workbench on http://localhost:9572 ..." -ForegroundColor Green
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$Root\frontend'; npm run dev"

Write-Host "`nPlatform launching! Open http://localhost:9572 in your browser." -ForegroundColor Yellow
