$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv")) {
    # requirements.lock is made for Python 3.12 (T5): use it when the py launcher has it.
    $hasPy312 = $false
    try { & py -3.12 -c "import sys" 2>$null; $hasPy312 = ($LASTEXITCODE -eq 0) } catch { }  # no py launcher: fine
    if ($hasPy312) {
        Write-Host "Creating Python virtual environment with Python 3.12..."
        & py -3.12 -m venv .venv
    } else {
        Write-Host "Creating Python virtual environment..."
        python -m venv .venv
    }
}
$pyVer = & ".venv\Scripts\python.exe" -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($pyVer -ne "3.12") { Write-Warning ".venv is Python $pyVer; requirements.lock is made for 3.12." }

& ".venv\Scripts\python.exe" -m pip install -r requirements.lock --quiet  # pinned, hash-checked (T5)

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
