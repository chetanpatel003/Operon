$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment..."
    python -m venv .venv
}

& ".venv\Scripts\pip.exe" install -r requirements.txt --quiet

Write-Host ""
Write-Host "Starting Operon on http://127.0.0.1:7842 ..."
Write-Host "Press Ctrl+C to stop."
Write-Host ""

Start-Process "http://127.0.0.1:7842"
& ".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 7842
