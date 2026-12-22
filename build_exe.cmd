@echo off
rem Builds a standalone Windows folder using PyInstaller.
rem Previous artefacts (dist\, dist-1.0.1\) are preserved: this build always writes a
rem versioned folder so a working release is never overwritten.
setlocal
cd /d "%~dp0"

set "PYEXE="
if exist "%LOCALAPPDATA%\Programs\Python\Python315\python.exe" (
    set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python315\python.exe"
)
if not defined PYEXE (
    for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%~fd\python.exe" set "PYEXE=%%~fd\python.exe"
    )
)
if not defined PYEXE (
    where py >nul 2>&1 && set "PYEXE=py -3"
)
if not defined PYEXE (
    where python >nul 2>&1 && set "PYEXE=python"
)

set "VERSION="
for /f "tokens=3" %%v in ('findstr /r /c:"^VERSION = " app\paths.py') do set "VERSION=%%v"
set "VERSION=%VERSION:"=%"
if not defined VERSION set "VERSION=0.0.0"
set "DISTDIR=dist-%VERSION%"
set "WORKDIR=%TEMP%\FireTVCubeManager-build-%VERSION%"
echo Building Fire TV Cube Manager %VERSION% into %DISTDIR%\

"%PYEXE%" -m PyInstaller --noconfirm --clean --windowed ^
    --name "Fire TV Cube Manager" ^
    --icon "%CD%\assets\app_icon.ico" ^
    --add-data "%CD%\assets\app_icon.ico;assets" ^
    --add-data "%CD%\assets\app_icon.png;assets" ^
    --add-data "%CD%\assets\app_icon_40.png;assets" ^
    --distpath "%DISTDIR%" --workpath "%WORKDIR%" --specpath "%WORKDIR%" ^
    main.py
set "RC=%ERRORLEVEL%"
echo Build finished with exit code %RC%.
if exist "%DISTDIR%\Fire TV Cube Manager\Fire TV Cube Manager.exe" (
    echo Executable: %CD%\%DISTDIR%\Fire TV Cube Manager\Fire TV Cube Manager.exe
)
endlocal
exit /b %RC%
