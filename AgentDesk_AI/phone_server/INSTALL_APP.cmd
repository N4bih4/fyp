@echo off
setlocal
title App build aur install
set "ANDROID_HOME=D:\Android\Sdk"
set "GRADLE_USER_HOME=D:\Android\gradle"
set "PUB_CACHE=D:\Android\pub-cache"
set "ADB=%ANDROID_HOME%\platform-tools\adb.exe"
cd /d "%~dp0neurodesk_mobile"
echo App build ho rahi hai (laptop wale server ke sath)...
call D:\flutter\bin\flutter.bat build apk --debug --target-platform android-arm64 --dart-define=BACKEND_URL=http://127.0.0.1:8001
if errorlevel 1 goto failed
findstr /m /c:"http://127.0.0.1:8001" build\app\intermediates\flutter\debug\flutter_assets\kernel_blob.bin >nul
if errorlevel 1 (
  echo App mein laptop wale server ka pata nahi mila. Android Studio ka Run band karein, phir dobara chalayein.
  goto failed
)
echo.
echo Phone ka lock kholein aur "Install via USB?" par INSTALL dabayein...
"%ADB%" install -r build\app\outputs\flutter-apk\app-debug.apk
if errorlevel 1 goto failed
"%ADB%" shell monkey -p com.neurodes.ai -c android.intent.category.LAUNCHER 1 >nul 2>&1
echo.
echo HO GAYA. App phone par khul gayi hai.
pause
exit /b 0
:failed
echo.
echo Masla aaya. Is window ka screenshot bhejein.
pause
