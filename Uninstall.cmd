@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" -Uninstall %*
set "RC=%ERRORLEVEL%"
echo.
pause
endlocal
exit /b %RC%
