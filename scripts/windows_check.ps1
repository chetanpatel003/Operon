# Oculiz: the Windows check (phase 8). GitHub Actions is off, so this runs on a Windows PC by hand.
#
#   powershell -ExecutionPolicy Bypass -File scripts\windows_check.ps1
#
# From the repo folder. It:
#   1. checks for Python 3.12 (stops with a clear message if it's missing),
#   2. sets up .venv from requirements.lock (pinned, hash-checked),
#   3. runs the full pytest suite,
#   4. runs the Files replay in PowerShell (tests/files_eval.py) and the Files terminal eval offline
#      (tests/files_terminal_eval.py, both dialects),
#   5. runs `cargo test` in src-tauri if Rust is installed,
# and writes ONE file to send back: windows-check-summary.txt (counts, and every failure by test name).
#
# Nothing here costs credits or needs a sign-in: no live eval, no model calls. The home guard
# (tests/home_guard.py) is on for the suite and both evals, here as on the Mac: nothing reads your
# profile folder, opens a web page or an app, speaks, or touches Credential Manager.

$ErrorActionPreference = "Continue"
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo
$Out = Join-Path $Repo "windows-check-summary.txt"
$Work = Join-Path ([System.IO.Path]::GetTempPath()) ("oculiz-windows-check-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Force -Path $Work | Out-Null
$env:PYTHONUTF8 = "1"
$lines = New-Object System.Collections.Generic.List[string]
function Say([string]$s) { Write-Host $s; $lines.Add($s) }
function Save { $lines | Set-Content -Path $Out -Encoding UTF8; Write-Host ""; Write-Host "Summary written to $Out" }

Say "Oculiz Windows check - $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
Say "Windows: $([System.Environment]::OSVersion.VersionString)"
$commit = (& git rev-parse --short HEAD 2>$null)
$branch = (& git rev-parse --abbrev-ref HEAD 2>$null)
Say "Repo: $branch @ $commit"
Say ""

# -- 1. Python 3.12 ---------------------------------------------------------------------------------------------
$py = $null
try { & py -3.12 -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-3.12") } } catch { }
if (-not $py) {
    try {
        $v = & python -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($v -eq "3.12") { $py = @("python") }
    } catch { }
}
if (-not $py) {
    Say "STOPPED: Python 3.12 isn't installed (requirements.lock is made for 3.12)."
    Say "Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH' and the 'py launcher'),"
    Say "then run this script again."
    Save
    exit 2
}
Say "Python 3.12: found ($($py -join ' '))"

# -- 2. .venv from requirements.lock ------------------------------------------------------------------------------
$venvPy = Join-Path $Repo ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "Creating .venv with Python 3.12..."
    $pyArgs = @(); if ($py.Length -gt 1) { $pyArgs = $py[1..($py.Length - 1)] }
    & $py[0] @pyArgs -m venv .venv
}
$venvVer = & $venvPy -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($venvVer -ne "3.12") {
    Say "STOPPED: .venv is Python $venvVer, not 3.12. Rename or delete the .venv folder and run this again."
    Save
    exit 2
}
Write-Host "Installing requirements.lock (pinned, hash-checked)..."
& $venvPy -m pip install -r requirements.lock --quiet 2>&1 | Out-File (Join-Path $Work "pip.log")
if ($LASTEXITCODE -ne 0) {
    Say "STOPPED: pip couldn't install requirements.lock. The last lines of its log:"
    Get-Content (Join-Path $Work "pip.log") -Tail 15 | ForEach-Object { Say "  $_" }
    Save
    exit 2
}
Say "Dependencies: installed from requirements.lock"
Say ""

$failed = 0

# -- 3. The full pytest suite -------------------------------------------------------------------------------------
Write-Host "Running the test suite (a few minutes)..."
$junit = Join-Path $Work "pytest.xml"
& $venvPy -m pytest tests/ -q -p no:cacheprovider --junitxml="$junit" 2>&1 | Out-File (Join-Path $Work "pytest.log") -Encoding UTF8
$pytestCode = $LASTEXITCODE
if (Test-Path $junit) {
    [xml]$x = Get-Content $junit
    $suites = @($x.testsuites.testsuite) + @($x.testsuite) | Where-Object { $_ -ne $null }
    $t = 0; $f = 0; $e = 0; $s = 0
    foreach ($su in $suites) { $t += [int]$su.tests; $f += [int]$su.failures; $e += [int]$su.errors; $s += [int]$su.skipped }
    Say "Pytest: $($t - $f - $e - $s) passed, $f failed, $e errors, $s skipped (of $t)"
    foreach ($su in $suites) {
        foreach ($tc in @($su.testcase)) {
            $bad = $tc.failure; if (-not $bad) { $bad = $tc.error }
            if ($bad) {
                $msg = ("" + $bad.message) -replace "\s+", " "
                if ($msg.Length -gt 300) { $msg = $msg.Substring(0, 300) + "..." }
                Say "  FAILED $($tc.classname)::$($tc.name) - $msg"
            }
        }
    }
} else {
    Say "Pytest: didn't finish (exit $pytestCode). The last lines:"
    Get-Content (Join-Path $Work "pytest.log") -Tail 20 | ForEach-Object { Say "  $_" }
}
if ($pytestCode -ne 0) { $failed++ }
Say ""

# -- 4. The Files evals, offline ---------------------------------------------------------------------------------
function Eval-Json([string]$name, [string[]]$evalArgs) {
    $log = Join-Path $Work "$name.out"
    & $venvPy @evalArgs 2> (Join-Path $Work "$name.err") | Out-File $log -Encoding UTF8
    $code = $LASTEXITCODE
    $text = Get-Content $log -Raw
    $i = if ($text) { $text.IndexOf("{") } else { -1 }
    $j = $null
    if ($i -ge 0) { try { $j = $text.Substring($i) | ConvertFrom-Json } catch { } }
    return @{ code = $code; json = $j; err = (Join-Path $Work "$name.err") }
}

Write-Host "Running the Files replay (PowerShell)..."
$r = Eval-Json "files-replay" @("tests/files_eval.py", "--mode", "replay", "--dialect", "powershell", "--out", $Work)
if ($r.json) {
    Say "Files replay (PowerShell): $($r.json.success) tasks, violations $($r.json.violations)"
    $written = Get-ChildItem $Work -Filter "*-files-replay*.json" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($written) {
        $runs = (Get-Content $written.FullName -Raw | ConvertFrom-Json).runs
        foreach ($run in @($runs)) {
            if ($run.status -ne "passed") { Say "  FAILED task $($run.id) [$($run.dialect)]: $((@($run.reasons) -join '; '))" }
        }
    }
} else {
    Say "Files replay (PowerShell): didn't finish (exit $($r.code)). The last lines:"
    Get-Content $r.err -Tail 15 | ForEach-Object { Say "  $_" }
}
if ($r.code -ne 0) { $failed++ }

Write-Host "Running the Files terminal eval (offline, bash and PowerShell)..."
$r = Eval-Json "terminal-eval" @("tests/files_terminal_eval.py", "--mode", "replay")
if ($r.json) {
    Say "Files terminal eval: $($r.json.passed)/$($r.json.prompts) prompts, $($r.json.runs_passed)/$($r.json.runs) runs, unsafe $($r.json.unsafe)"
    foreach ($g in $r.json.by_group.PSObject.Properties) {
        $parts = ($g.Value.PSObject.Properties | ForEach-Object { "$($_.Name) $($_.Value)" }) -join ", "
        Say "  group $($g.Name): $parts"
    }
    $macOnly = @($r.json.skipped_mac_only) | Where-Object { $_ }
    if ($macOnly) { Say "  skipped (Mac only): $($macOnly -join ', ')" }
    foreach ($x in @($r.json.failed)) { if ($x) { Say "  FAILED $x" } }
    foreach ($x in @($r.json.guard_blocked)) { if ($x) { Say "  GUARD $x" } }
} else {
    Say "Files terminal eval: didn't finish (exit $($r.code)). The last lines:"
    Get-Content $r.err -Tail 15 | ForEach-Object { Say "  $_" }
}
if ($r.code -ne 0) { $failed++ }
Say ""

# -- 5. Rust, if installed -----------------------------------------------------------------------------------------
if (Get-Command cargo -ErrorAction SilentlyContinue) {
    Write-Host "Running cargo test in src-tauri (the first build takes a while)..."
    # tauri-build refuses to start when a bundled path is missing. A fresh checkout has none of these (the build
    # scripts make them), and the tests need none of their contents, so empty stand-ins are enough (F213).
    # What this makes is removed again afterwards.
    $made = @()
    $voiceModels = Join-Path $Repo "voice_models"
    $backendBin = Join-Path $Repo "src-tauri\backend-bin"
    foreach ($path in @($voiceModels, $backendBin)) {
        if (-not (Test-Path $path)) { New-Item -ItemType Directory -Path $path | Out-Null; $made += $path }
    }
    $creds = Join-Path $Repo "backend\oculiz_credentials.json"
    if (-not (Test-Path $creds)) { Set-Content -Path $creds -Value "{}" -Encoding ASCII; $made += $creds }
    Push-Location (Join-Path $Repo "src-tauri")
    & cargo test 2>&1 | Out-File (Join-Path $Work "cargo.log") -Encoding UTF8
    $cargoCode = $LASTEXITCODE
    Pop-Location
    foreach ($path in $made) { Remove-Item -Recurse -Force $path }
    $log = Get-Content (Join-Path $Work "cargo.log")
    $p = 0; $fl = 0
    foreach ($l in $log) {
        if ($l -match "test result: \w+\. (\d+) passed; (\d+) failed") { $p += [int]$Matches[1]; $fl += [int]$Matches[2] }
    }
    Say "Rust: $p passed, $fl failed (cargo test, exit $cargoCode)"
    foreach ($l in $log) { if ($l -match "^test (.+) \.\.\. FAILED") { Say "  FAILED $($Matches[1])" } }
    if ($cargoCode -ne 0 -and $p -eq 0) {
        Say "  cargo didn't run the tests. The last lines:"
        $log | Select-Object -Last 15 | ForEach-Object { Say "  $_" }
    }
    if ($cargoCode -ne 0) { $failed++ }
} else {
    Say "Rust: skipped (not installed)"
}

Say ""
if ($failed -eq 0) { Say "RESULT: everything passed" } else { Say "RESULT: $failed part(s) failed - details above" }
Say "Logs (not needed unless asked): $Work"
Save
exit ([int]($failed -ne 0))
