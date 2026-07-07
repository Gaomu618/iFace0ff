@echo off
REM 从 Windows 用户环境变量注册表读取 MINIMAX_API_KEY 并启动 Daphne
for /f "tokens=2*" %%a in ('reg query "HKCU\Environment" /v MINIMAX_API_KEY ^| findstr REG_SZ') do set "MINIMAX_API_KEY=%%b"
if "%MINIMAX_API_KEY%"=="" (
    echo [ERROR] MINIMAX_API_KEY is empty. Run: setx MINIMAX_API_KEY "your-key"
    exit /b 1
)
echo [OK] MINIMAX_API_KEY loaded: prefix=%MINIMAX_API_KEY:~0,10%...
cd /d "%~dp0ai_interview_backend"
py -m daphne -b 127.0.0.1 -p 8000 ai_interview_backend.asgi:application