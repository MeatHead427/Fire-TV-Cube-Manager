@echo off
setlocal
cd /d "%~dp0"

rem Prefer a user-installed Python 3, then the py launcher, then PATH.
set "PYEXE="
set "PYARGS="
if exist "%LOCALAPPDATA%\Programs\Python\Python315\python.exe" (
    set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python315\python.exe"
)
if not defined PYEXE (
    for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%~fd\python.exe" set "PYEXE=%%~fd\python.exe"
    )
)
if not defined PYEXE (
    where py >nul 2>&1
    if not errorlevel 1 (
        set "PYEXE=py"
        set "PYARGS=-3"
    )
)
if not defined PYEXE (
    where python >nul 2>&1
    if not errorlevel 1 set "PYEXE=python"
)
if not defined PYEXE (
    echo Python 3 could not be found on this computer.
    echo Install Python 3 from https://www.python.org/downloads/windows/ and run this file again.
    pause
    exit /b 1
)

echo Starting Fire TV Cube Manager...
"%PYEXE%" %PYARGS% main.py
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
    echo.
    echo The application closed with code %RC%.
    echo Details are written to %%LOCALAPPDATA%%\FireTVCubeManager\logs\firetv-manager.log
    pause
)
endlocal

