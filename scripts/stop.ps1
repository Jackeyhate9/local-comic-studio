$ErrorActionPreference = 'Stop'
$studioRoot = Split-Path -Parent $PSScriptRoot
$studioManifest = Join-Path $studioRoot 'data\processes.json'
if ($env:STUDIO_DATA) { $studioManifest = Join-Path $env:STUDIO_DATA 'processes.json' }
if (!(Test-Path -LiteralPath $studioManifest)) { Write-Output 'No managed processes.'; exit }
foreach ($studioRecord in (Get-Content -LiteralPath $studioManifest -Raw | ConvertFrom-Json)) {
    $studioProcess = Get-Process -Id $studioRecord.Id -ErrorAction SilentlyContinue
    if ($studioProcess -and $studioProcess.StartTime.ToUniversalTime().Ticks -eq $studioRecord.Started) {
        # The Windows venv launcher owns a Python child; stop the verified tree.
        & taskkill.exe /PID $studioProcess.Id /T /F | Out-Null
    }
}
Remove-Item -LiteralPath $studioManifest
Write-Output 'Stopped this workspace only. Ollama and ComfyUI were not changed.'
