param([ValidatePattern('^[a-z][a-z0-9_]{2,39}$')][string]$Username='researcher')
$ErrorActionPreference='Stop'
$researchRoot=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$researchPrivate=Join-Path $researchRoot 'secrets/research-local'
if(Test-Path -LiteralPath (Join-Path $researchPrivate 'config.json')){throw 'Existing private configuration preserved. Provisioning never overwrites credentials.'}
New-Item -ItemType Directory -Path $researchPrivate -Force | Out-Null
$researchIdentity=[System.Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $researchPrivate /inheritance:r /grant:r "${researchIdentity}:(OI)(CI)F" | Out-Null
if($LASTEXITCODE -ne 0){throw 'Private ACL failed; no credentials written.'}
function New-ResearchSecret {
    $researchBytes=New-Object byte[] 32
    $researchRng=[System.Security.Cryptography.RandomNumberGenerator]::Create()
    try{$researchRng.GetBytes($researchBytes)}finally{$researchRng.Dispose()}
    return ([BitConverter]::ToString($researchBytes)).Replace('-','').ToLowerInvariant()
}
$researchConfig=@{username=$Username;app_password=(New-ResearchSecret);migrator_password=(New-ResearchSecret);jwt_secret=(New-ResearchSecret);login_password=(New-ResearchSecret)}
$researchUtf8=New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $researchPrivate 'postgres-admin.key'),(New-ResearchSecret),$researchUtf8)
[System.IO.File]::WriteAllText((Join-Path $researchPrivate 'config.json'),($researchConfig | ConvertTo-Json),$researchUtf8)
[System.IO.File]::WriteAllText((Join-Path $researchPrivate 'ACESSO_LOCAL.txt'),("URL: http://127.0.0.1:5173`r`nUsuario: $Username`r`nSenha: $($researchConfig.login_password)`r`nPesquisa somente. Preserve este arquivo privado."),$researchUtf8)
New-Item -ItemType Directory -Path (Join-Path $researchRoot '.research-local') -Force | Out-Null
Write-Output 'Research credentials provisioned privately. No database or financial service was accessed.'
