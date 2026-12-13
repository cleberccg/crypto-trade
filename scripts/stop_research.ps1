$ErrorActionPreference='Stop'
$researchRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
foreach($researchService in @(@{Port=8010;Pattern='scripts[\\/]serve_research\.py'},@{Port=5173;Pattern=[regex]::Escape((Join-Path $researchRoot 'frontend/node_modules/vite/bin/vite.js').Replace('\','/'))})){
    $researchListeners=@(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $researchService.Port -State Listen -ErrorAction SilentlyContinue)
    foreach($researchListener in $researchListeners){
        $researchProcess=Get-CimInstance Win32_Process -Filter "ProcessId=$($researchListener.OwningProcess)"
        if($researchProcess.CommandLine -notmatch $researchService.Pattern){throw 'Unexpected process; refusing to stop it.'}
        Stop-Process -Id $researchProcess.ProcessId -ErrorAction Stop
    }
}
Set-Location $researchRoot
& docker compose -f infra/research/compose.yaml stop postgres
Write-Output 'Only CryptoTrade research services stopped. Volumes and original MariaDB preserved.'
