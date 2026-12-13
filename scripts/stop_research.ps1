$ErrorActionPreference='Stop'
$researchRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $researchRoot
$env:RESEARCH_CODE_REVISION=(& git rev-parse HEAD).Trim()
& docker compose -f compose.research.yaml stop
if($LASTEXITCODE -ne 0){throw 'Research Compose stop failed.'}
Write-Output 'Only project crypto-trade stopped; volumes, datasets, MariaDB and other projects preserved.'
