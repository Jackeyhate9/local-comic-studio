param([Parameter(Mandatory=$true)][ValidateSet('export','restore')][string]$Action,[Parameter(Mandatory=$true)][string]$Source,[Parameter(Mandatory=$true)][string]$Target)
$ErrorActionPreference='Stop'
$studioPython=Join-Path (Split-Path -Parent $PSScriptRoot) '.venv/Scripts/python.exe'
& $studioPython -m services.api.workspace_transfer $Action $Source $Target
if ($LASTEXITCODE) { throw 'Workspace transfer failed; existing data was not overwritten.' }
