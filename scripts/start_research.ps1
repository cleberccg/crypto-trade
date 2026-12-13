param([switch]$BackendOnly,[switch]$Rebuild)
$ErrorActionPreference='Stop'
$researchRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $researchRoot
$researchPython=Join-Path $researchRoot '.venv-research/Scripts/python.exe'
& $researchPython -B scripts/prepare_research_docker.py
if($LASTEXITCODE -ne 0){throw 'Private provisioning failed; existing credentials preserved.'}
$env:RESEARCH_CODE_REVISION=(& git rev-parse HEAD).Trim()
& docker compose -f compose.research.yaml config --quiet
if($LASTEXITCODE -ne 0){throw 'Invalid dedicated research Compose configuration.'}
if($Rebuild){
    & docker compose -f compose.research.yaml build crypto-trade-backend crypto-trade-frontend
    if($LASTEXITCODE -ne 0){throw 'Research image build failed; existing services preserved.'}
}
if($BackendOnly){
    & docker compose -f compose.research.yaml up -d --wait --wait-timeout 180 crypto-trade-postgres crypto-trade-backend crypto-trade-research-worker crypto-trade-market-data
}else{
    & docker compose -f compose.research.yaml up -d --wait --wait-timeout 180
}
if($LASTEXITCODE -ne 0){throw 'Some research services are not healthy. Inspect only project crypto-trade.'}
Write-Output 'CryptoTrade research: http://127.0.0.1:5173 ; API http://127.0.0.1:8010 . Financial execution blocked.'
