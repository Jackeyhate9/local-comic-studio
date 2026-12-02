$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (!(Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    python -m venv .venv
    if ($LASTEXITCODE) { throw 'Virtual environment creation failed.' }
}
& '.\.venv\Scripts\python.exe' -m pip --isolated install -r requirements.txt --index-url https://pypi.org/simple
if ($LASTEXITCODE) { throw 'Python dependency installation failed.' }
npm.cmd ci --no-audit --no-fund
if ($LASTEXITCODE) { throw 'Frontend dependency installation failed.' }
npm.cmd run build
if ($LASTEXITCODE) { throw 'Frontend build failed.' }
Write-Output 'Ready. Run scripts\start.ps1.'
