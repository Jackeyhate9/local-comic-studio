param([switch]$EnableGeneration)
$ErrorActionPreference = 'Stop'
$studioRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $studioRoot
if (!(Test-Path -LiteralPath '.venv\Scripts\python.exe') -or !(Test-Path -LiteralPath '.next\BUILD_ID')) {
    throw 'Run scripts\setup.ps1 first.'
}
foreach ($studioPort in @(18765, 3000)) {
    $studioSocket = [Net.Sockets.TcpClient]::new()
    try {
        $studioSocket.Connect('127.0.0.1', $studioPort)
        throw "Port $studioPort is occupied; no existing process was stopped."
    } catch [Net.Sockets.SocketException] {
    } finally { $studioSocket.Dispose() }
}
$studioData = Join-Path $studioRoot 'data'
if ($env:STUDIO_DATA) { $studioData = $env:STUDIO_DATA }
New-Item -ItemType Directory -Path $studioData -Force | Out-Null
if ($EnableGeneration) {
    Remove-Item -LiteralPath (Join-Path $studioData '.information-only') -ErrorAction SilentlyContinue
    Remove-Item Env:STUDIO_INFORMATION_ONLY -ErrorAction SilentlyContinue
} else {
    Set-Content -LiteralPath (Join-Path $studioData '.information-only') -Value 'Information-only by default. Enable generation explicitly.'
}
$studioPython = Join-Path $studioRoot '.venv\Scripts\python.exe'
$studioNext = Join-Path $studioRoot 'node_modules\next\dist\bin\next'
$studioApi = Start-Process -FilePath $studioPython -ArgumentList @('-m','uvicorn','services.api.main:app','--host','127.0.0.1','--port','18765','--workers','1') -WorkingDirectory $studioRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $studioData 'api.log') -RedirectStandardError (Join-Path $studioData 'api-error.log') -PassThru
try {
    $studioWeb = Start-Process -FilePath 'node.exe' -ArgumentList @(('"'+$studioNext+'"'),'start','--hostname','127.0.0.1','--port','3000') -WorkingDirectory $studioRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $studioData 'web.log') -RedirectStandardError (Join-Path $studioData 'web-error.log') -PassThru
} catch { Stop-Process -Id $studioApi.Id; throw }
@(@{Id=$studioApi.Id;Started=$studioApi.StartTime.ToUniversalTime().Ticks},@{Id=$studioWeb.Id;Started=$studioWeb.StartTime.ToUniversalTime().Ticks}) | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $studioData 'processes.json')
$studioReady = $false
for ($studioAttempt=0; $studioAttempt -lt 20; $studioAttempt++) {
    Start-Sleep -Milliseconds 500
    try {
        $null = Invoke-RestMethod 'http://127.0.0.1:18765/api/health' -TimeoutSec 2
        $null = Invoke-WebRequest 'http://127.0.0.1:3000' -TimeoutSec 2
        $studioReady = $true
        break
    } catch {}
}
if (!$studioReady) { & (Join-Path $PSScriptRoot 'stop.ps1'); throw 'Startup failed. Inspect data/*error.log.' }
Write-Output 'Local Comic Studio: http://127.0.0.1:3000'
Write-Output 'API docs: http://127.0.0.1:18765/docs'
