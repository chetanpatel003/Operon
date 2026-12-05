$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment..."
    python -m venv .venv
}

& ".venv\Scripts\pip.exe" install -r requirements.txt --quiet

# T1: the API needs a launch token. From source, the backend writes it to the
# app's data folder (api-token) so the desktop app started with
# OCULIZ_EXTERNAL_BACKEND=1 can read it; the browser gets it in the URL
# fragment, which never reaches the server or its logs.
$env:OCULIZ_API_TOKEN = & ".venv\Scripts\python.exe" -c "import secrets; print(secrets.token_urlsafe(32))"
$env:OCULIZ_EXTERNAL_BACKEND = "1"

Write-Host ""
Write-Host "Starting Oculiz on http://127.0.0.1:7842 ..."
Write-Host "Press Ctrl+C to stop."
Write-Host ""

Start-Process "http://127.0.0.1:7842/#token=$($env:OCULIZ_API_TOKEN)"
& ".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 127.0.0.1 --port 7842
