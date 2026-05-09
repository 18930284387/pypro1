$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir

$env:PYTHONPATH = $scriptDir
$env:PYTHONDONTWRITEBYTECODE = "1"
New-Item -ItemType Directory -Path "test-reports" -Force | Out-Null

Write-Host "[tests] integration"
python -m pytest -m "not e2e" --junitxml "test-reports/integration.xml"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[tests] e2e"
python -m pytest -m e2e --junitxml "test-reports/e2e.xml"
exit $LASTEXITCODE
