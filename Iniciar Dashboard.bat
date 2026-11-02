@echo off
setlocal
cd /d "D:\xampp\htdocs\crypto"
if errorlevel 1 (
    echo Nao foi possivel acessar a pasta do projeto.
    pause
    exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "D:\xampp\htdocs\crypto\scripts\start_live_dashboard.ps1"
if errorlevel 1 (
    echo.
    echo Nao foi possivel iniciar o dashboard. Confira o erro acima.
    pause
    exit /b 1
)
endlocal
