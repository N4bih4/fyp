@echo off
set "LOG=%~dp0run_log.txt"
> "%LOG%" echo === start %date% %time% ===
echo Agent X demo record ho raha hai. 5-6 minute PC ko haath na lagayein.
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
if exist "%DEMO%frames" rmdir /s /q "%DEMO%frames"
if exist "%DEMO%stop.flag" del "%DEMO%stop.flag"
if exist "%DEMO%demo_capture.zip" del "%DEMO%demo_capture.zip"
start "" /b "%PY%" "%DEMO%recorder.py" >> "%DEMO%recorder_log.txt" 2>&1
timeout /t 2 /nobreak >nul
"%NODE%" "%DEMO%agentx_demo.mjs" >> "%LOG%" 2>&1
>> "%LOG%" echo demo exit code: %errorlevel%
type nul > "%DEMO%stop.flag"
timeout /t 4 /nobreak >nul
"%PY%" -c "import zipfile,pathlib; d=pathlib.Path(r'%DEMO%.'); z=zipfile.ZipFile(d/'demo_capture.zip','w',zipfile.ZIP_STORED); [z.write(p, p.relative_to(d)) for p in sorted((d/'frames').iterdir())]; [z.write(d/n, n) for n in ('timeline.json','run_log.txt') if (d/n).exists()]; z.close(); print('zip ok')" >> "%LOG%" 2>&1
>> "%LOG%" echo === done %date% %time% ===
