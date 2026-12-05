@echo off
setlocal
cd /d "%~dp0"
set "OUT=%~dp0restart_out.txt"
echo Agent X restart ho raha hai...
> "%OUT%" echo === %date% %time% ===
for /f "tokens=5" %%p in ('netstat -ano ^| findstr "LISTENING" ^| findstr /c:"127.0.0.1:18000 " /c:"127.0.0.1:8000 "') do (
  >> "%OUT%" echo stopping %%p
  taskkill /PID %%p /F >> "%OUT%" 2>&1
)
timeout /t 3 /nobreak >nul
"%~dp0AgentDesk_AI\backend\.venv\Scripts\python.exe" "%~dp0AgentDesk_AI\launch.py" >> "%OUT%" 2>&1
>> "%OUT%" echo launcher exit code: %errorlevel%
netstat -ano | findstr "LISTENING" | findstr /c:"127.0.0.1:8000 " >> "%OUT%" 2>&1
