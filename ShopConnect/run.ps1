$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$launcher = $null
foreach ($candidate in @("python", "py")) {
    if (Get-Command $candidate -ErrorAction SilentlyContinue) {
        $launcher = $candidate
        break
    }
}
if (-not $launcher) {
    throw "Install Python 3.10 or newer, then run this script again."
}

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
    & $launcher -m venv .venv
}

.\.venv\Scripts\python -m pip install -r requirements.txt
if (-not (Test-Path ".\.env")) {
    Copy-Item ".\.env.example" ".\.env"
}

Write-Host "ShopConnect is starting at http://127.0.0.1:8000"
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
