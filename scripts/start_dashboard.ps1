param([int]$Port = 8765)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Create .venv and install the project first; see README.md.'
}
Push-Location -LiteralPath $projectRoot
try {
    & $pythonPath -m opsguard_dashboard --port $Port
}
finally {
    Pop-Location
}
