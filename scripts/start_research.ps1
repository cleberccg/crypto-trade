param([switch]$BackendOnly)
$ErrorActionPreference='Stop'
$researchRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $researchRoot
$researchPython=Join-Path $researchRoot '.venv-research/Scripts/python.exe'
if(-not(Test-Path -LiteralPath $researchPython)){throw 'Create the dedicated research venv from infra/research/requirements.txt first.'}
if(-not(Test-Path -LiteralPath (Join-Path $researchRoot 'secrets/research-local/config.json'))){throw 'Secure research provisioning is required; no default credentials are created.'}
& docker compose -f infra/research/compose.yaml up -d postgres
if($LASTEXITCODE -ne 0){throw 'Research PostgreSQL failed; other projects were not modified.'}
$researchApiListener=@(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8010 -State Listen -ErrorAction SilentlyContinue)
if(-not $researchApiListener.Count){
    $researchApi=Start-Process -FilePath $researchPython -ArgumentList @('-B','scripts/serve_research.py') -WorkingDirectory $researchRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $researchRoot '.research-local/backend.out') -RedirectStandardError (Join-Path $researchRoot '.research-local/backend.err') -PassThru
    $researchApi.Id | Set-Content -LiteralPath (Join-Path $researchRoot '.research-local/backend.pid')
} else {
    $researchHealth=Invoke-RestMethod 'http://127.0.0.1:8010/health' -TimeoutSec 5
    if($researchHealth.mode -ne 'RESEARCH_ONLY' -or $researchHealth.live_enabled -or $researchHealth.paper_operational_enabled){throw 'Port 8010 does not expose the expected research boundary.'}
}
if(-not $BackendOnly){
    $researchFrontListener=@(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue)
    if(-not $researchFrontListener.Count){
        $env:VITE_RESEARCH_MODE='1';$env:VITE_RESEARCH_API_URL='http://127.0.0.1:8010/api/v2';$env:NODE_OPTIONS='--max-old-space-size=384'
        $researchFront=Start-Process -FilePath (Get-Command node.exe).Source -ArgumentList @((Join-Path $researchRoot 'frontend/node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port','5173','--strictPort') -WorkingDirectory (Join-Path $researchRoot 'frontend') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $researchRoot '.research-local/frontend.out') -RedirectStandardError (Join-Path $researchRoot '.research-local/frontend.err') -PassThru
        $researchFront.Id | Set-Content -LiteralPath (Join-Path $researchRoot '.research-local/frontend.pid')
    } else {
        $researchOwner=Get-CimInstance Win32_Process -Filter "ProcessId=$($researchFrontListener[0].OwningProcess)"
        if($researchOwner.CommandLine -notmatch [regex]::Escape((Join-Path $researchRoot 'frontend/node_modules/vite/bin/vite.js')) -and $researchOwner.CommandLine -notmatch [regex]::Escape((Join-Path $researchRoot 'frontend/node_modules/vite/bin/vite.js').Replace('\','/'))){throw 'Port 5173 belongs to another project; no process stopped.'}
    }
}
Write-Output 'Research services requested: frontend http://127.0.0.1:5173 ; API http://127.0.0.1:8010 ; LIVE/paper blocked.'
