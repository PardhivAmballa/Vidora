@echo off
rem Vidora evaluator demo menu. Reports are written to logs\ (git-ignored).
setlocal
cd /d "%~dp0"
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=.venv\Scripts\python.exe"

:menu
echo.
echo Vidora demo
echo   1. Offline pytest suite
echo   2. Live video and channel discovery
echo   3. Live OAuth, library, recommendation and playlist-preview checks
echo   4. Full demo
echo   5. Full demo with browser OAuth authorisation
echo   6. Two-step playlist creation (writes only after you type yes)
echo   0. Exit
set "CHOICE="
set /p "CHOICE=Select an option: "
if not defined CHOICE exit /b 0
set "FLAGS="
if "%CHOICE%"=="0" exit /b 0
if "%CHOICE%"=="1" set "FLAGS=--offline"
if "%CHOICE%"=="2" set "FLAGS=--links"
if "%CHOICE%"=="3" set "FLAGS=--oauth-checks"
if "%CHOICE%"=="4" set "FLAGS=--all"
if "%CHOICE%"=="5" set "FLAGS=--all --authorize"
if "%CHOICE%"=="6" set "FLAGS=--oauth-checks --confirm-playlist"
if not defined FLAGS (
    echo Unknown option.
    goto menu
)
"%PYTHON%" -m src.demo_runner %FLAGS%
goto menu
