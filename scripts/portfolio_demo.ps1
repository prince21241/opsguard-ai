param([int]$Port = 8766)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Run the installation commands in README.md first.'
}
Push-Location -LiteralPath $projectRoot
try {
    & $pythonPath -m opsguard_dashboard.showcase --port $Port
}
finally {
    Pop-Location
}
