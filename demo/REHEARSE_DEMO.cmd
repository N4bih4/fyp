@echo off
set "LOG=%~dp0rehearsal_log.txt"
> "%LOG%" echo === rehearsal %date% %time% ===
echo Agent X rehearsal (bina recording) chal rahi hai, 3-4 minute...
setlocal
set "DEMO=%~dp0"
set "ROOT=%~dp0.."
set "PY=%ROOT%\AgentDesk_AI\backend\.venv\Scripts\python.exe"
set "DOCS=%USERPROFILE%\Documents"
cd /d "%ROOT%"
set "NODE=node"
where node >nul 2>&1
if errorlevel 1 set "NODE=%ProgramFiles%\nodejs\node.exe"
rem remove what an earlier demo run created, so "create folder" and "write" start clean
if exist "%DOCS%\Agent X Demo" rmdir /s /q "%DOCS%\Agent X Demo"
if exist "%DOCS%\Agent X Demo.zip" del /q "%DOCS%\Agent X Demo.zip"
if exist "%DOCS%\agentx_todo.txt" del /q "%DOCS%\agentx_todo.txt"
"%PY%" "%ROOT%\AgentDesk_AI\launch.py" --no-browser >> "%LOG%" 2>&1
if errorlevel 1 (
  >> "%LOG%" echo ERROR: backend did not start
  exit /b 1
)
set "DEMO_REHEARSAL=1"
"%NODE%" "%DEMO%agentx_demo.mjs" >> "%LOG%" 2>&1
>> "%LOG%" echo === done %date% %time% ===
