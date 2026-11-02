param(
    [ValidateSet('Init','Start','Serve','Stop','Status')][string]$Action = 'Status',
    [string]$MySqlBin = 'D:\xampp\mysql\bin'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$labRoot = Join-Path $projectRoot 'optimization\results\legacy_close_lab'
$labData = Join-Path $labRoot 'mysql_clean'
$labConfig = Join-Path $labData 'my.ini'
$labPid = Join-Path $labData 'lab.pid'
# No production settings/.env, no Windows service and no worker is used.
if ($Action -eq 'Init') {
    if (Test-Path -LiteralPath $labData) { throw 'Lab datadir already exists; preserving it. Use Start.' }
    New-Item -ItemType Directory -Force -Path $labRoot | Out-Null
    & (Join-Path $MySqlBin 'mysql_install_db.exe') "--datadir=$labData" '--port=13317' '--password=offline-fixture-only'
    if ($LASTEXITCODE -ne 0) { throw 'Lab initialization failed' }
    return
}
if (-not (Test-Path -LiteralPath $labConfig)) { throw 'Run -Action Init first' }
if ($Action -eq 'Start') {
    if (Get-NetTCPConnection -LocalPort 13317 -State Listen -ErrorAction SilentlyContinue) { throw 'Port 13317 already in use; inspect Status' }
    # Separate external PowerShell host; never a VS Code integrated terminal.
    Start-Process powershell.exe -WindowStyle Hidden -WorkingDirectory $projectRoot -ArgumentList '-NoProfile','-File',('"' + $PSCommandPath + '"'),'-Action','Serve','-MySqlBin',('"' + $MySqlBin + '"')
    Write-Output 'Lab launch requested on 127.0.0.1:13317. Verify Status before tests.'
    return
}
if ($Action -eq 'Serve') {
    Push-Location -LiteralPath $labData
    try {
        & (Join-Path $MySqlBin 'mysqld.exe') "--defaults-file=$labConfig" "--basedir=$(Split-Path -Parent $MySqlBin)" '--bind-address=127.0.0.1' '--innodb-use-native-aio=0' '--innodb-flush-method=normal' "--pid-file=$labPid" "--log-error=$(Join-Path $labData 'lab.err')"
        if ($LASTEXITCODE -ne 0) { throw 'Lab server failed; inspect lab.err' }
    } finally { Pop-Location }
    return
}
$labProcesses = @(Get-CimInstance Win32_Process -Filter "Name='mysqld.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.Contains("--defaults-file=$labConfig") })
if ($Action -eq 'Status') {
    $labProcesses | Select-Object ProcessId, CommandLine | Format-List
    Get-NetTCPConnection -LocalPort 13317 -State Listen -ErrorAction SilentlyContinue | Select-Object LocalAddress,LocalPort,OwningProcess | Format-List
    return
}
if ($Action -eq 'Stop') {
    if ($labProcesses.Count -ne 1) { throw 'Expected exactly one lab process; refusing shutdown' }
    $listener = Get-NetTCPConnection -LocalPort 13317 -State Listen -ErrorAction Stop
    if ($listener.OwningProcess -ne $labProcesses[0].ProcessId) { throw 'Port owner is not the lab process; refusing shutdown' }
    & (Join-Path $MySqlBin 'mysqladmin.exe') '--no-defaults' '--host=127.0.0.1' '--port=13317' '--user=root' '--password=offline-fixture-only' 'shutdown'
    if ($LASTEXITCODE -ne 0) { throw 'Lab shutdown failed; no other process was stopped' }
}
