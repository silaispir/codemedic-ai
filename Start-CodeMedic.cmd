@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
docker info >nul 2>&1
if errorlevel 1 (
    echo Docker Desktop başlatılıyor...
    docker desktop start --timeout 90
    if errorlevel 1 goto :failed
)

echo CodeMedic AI başlatılıyor...
docker compose up --build --wait --wait-timeout 90
if errorlevel 1 goto :failed

set "CODEMEDIC_ADDRESS="
for /f "delims=" %%A in ('docker compose port api 8000') do set "CODEMEDIC_ADDRESS=%%A"
if not defined CODEMEDIC_ADDRESS goto :failed

if /i "%~1"=="demo" (
    docker compose exec -T api python -m scripts.demo --clinic http://127.0.0.1:8000 --service http://demo:8001 --dashboard-url "http://%CODEMEDIC_ADDRESS%/"
    if errorlevel 1 goto :failed
)
start "" "http://%CODEMEDIC_ADDRESS%/"
exit /b 0

:failed
echo.
echo CodeMedic AI başlatılamadı. Yukarıdaki Docker veya demo mesajını kontrol edin.
pause
exit /b 1
