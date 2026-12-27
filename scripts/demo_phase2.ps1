param([switch]$WithGeneration)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    throw 'Create .venv and install the project first; see README.md.'
}
Push-Location -LiteralPath $projectRoot
try {
    $runName = 'demo-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
    $runRoot = Join-Path 'reports/phase2' $runName
    $mode = 'retrieval-benchmark'
    if ($WithGeneration) { $mode = 'benchmark' }
    Write-Host 'OpsGuard AI: synthetic policy retrieval and quality regression demo'
    Write-Host "Mode: $mode"
    & $pythonPath -m opsguard_rag retrieve --question 'How old must an applicant be?'
    if ($LASTEXITCODE -ne 0) { throw 'Retrieval demo failed.' }
    $results = foreach ($scenario in @('healthy', 'broken')) {
        $runOutput = Join-Path $runRoot $scenario
        & $pythonPath -m opsguard_rag $mode --config "configs/rag_$scenario.json" --output-dir $runOutput
        $runExit = $LASTEXITCODE
        if ($runExit -gt 1) {
            throw "Run failed before quality scoring. Review the error above. Output: $runOutput"
        }
        $report = Get-Content -LiteralPath (Join-Path $runOutput 'report.json') -Raw | ConvertFrom-Json
        [pscustomobject]@{
            Scenario = $scenario
            Pass = $report.passed
            Recall = [math]::Round(100 * $report.aggregate_scores.retrieval_recall, 2)
            Precision = [math]::Round(100 * $report.aggregate_scores.retrieval_precision, 2)
            HitRate = [math]::Round(100 * $report.aggregate_scores.chunk_hit_rate, 2)
            ExitCode = $runExit
        }
    }
    $results | Format-Table -AutoSize
    Write-Host "Reports: $runRoot"
    if (-not $WithGeneration) {
        Write-Host 'This run measured retrieval only. Add -WithGeneration to call OpenAI and evaluate generated answers.'
    }
}
finally {
    Pop-Location
}
