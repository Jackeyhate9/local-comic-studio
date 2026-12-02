$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
Write-Output 'Local Comic Studio 0.1.0 - information-only diagnostics; no model calls'
node --version
python --version
if (Test-Path -LiteralPath '.venv/Scripts/python.exe') {
    & '.venv/Scripts/python.exe' -c "import importlib.metadata as m; print({n:m.version(n) for n in ['fastapi','Pillow','SQLAlchemy']})"
} else { Write-Output 'Missing .venv: run scripts/setup.ps1' }
Write-Output ('Frontend build: ' + (Test-Path -LiteralPath '.next/BUILD_ID'))
Write-Output ('Local model roots configured: ' + (Test-Path -LiteralPath 'data/style-engine-roots.json'))
Write-Output ('Persistent information-only flag: ' + (Test-Path -LiteralPath 'data/.information-only'))
Write-Output 'See docs/public/STATUS.md. No service or model was started.'
