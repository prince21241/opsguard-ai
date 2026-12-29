$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Create .venv and install the project first; see README.md.'
}
Push-Location -LiteralPath $projectRoot
try {
    $runName = 'demo-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
    $runRoot = Join-Path 'reports/incidents' $runName
    New-Item -ItemType Directory -Path $runRoot | Out-Null
    $baseline = Join-Path $runRoot 'baseline.json'
    $current = Join-Path $runRoot 'current.json'
    Write-Host 'OpsGuard Phase 4: local incident detection (no API calls)'
    & $pythonPath -m opsguard_eval --fixture healthy --output $baseline
    if ($LASTEXITCODE -ne 0) { throw 'Healthy baseline evaluation failed.' }
    & $pythonPath -m opsguard_eval --fixture broken --output $current
    if ($LASTEXITCODE -ne 1) { throw 'Broken evaluation did not produce the expected quality failure.' }
    $stableOutput = Join-Path $runRoot 'stable'
    & $pythonPath -m opsguard_incidents --baseline $baseline --current $baseline --baseline-predictions data/predictions/healthy.jsonl --current-predictions data/predictions/healthy.jsonl --output-dir $stableOutput
    if ($LASTEXITCODE -ne 0) { throw 'Stable comparison unexpectedly triggered or failed.' }
    Write-Host 'PASS: stable comparison created no incident.'
    $incidentOutput = Join-Path $runRoot 'regression'
    & $pythonPath -m opsguard_incidents --baseline $baseline --current $current --baseline-predictions data/predictions/healthy.jsonl --current-predictions data/predictions/broken.jsonl --output-dir $incidentOutput
    if ($LASTEXITCODE -ne 1) { throw 'Regression was not detected cleanly.' }
    $incident = Get-Content -LiteralPath (Join-Path $incidentOutput 'incident.json') -Raw | ConvertFrom-Json
    Write-Host ('PASS: incident detected; affected questions: ' + $incident.affected_question_ids.Count)
    Write-Host ('Investigation: ' + (Join-Path $incidentOutput 'investigation.md'))
    Write-Host ('Comparison JSON: ' + (Join-Path $incidentOutput 'comparison.json'))
    # The expected incident exit is 1; the complete demonstration succeeded.
    $global:LASTEXITCODE = 0
}
finally {
    Pop-Location
}
