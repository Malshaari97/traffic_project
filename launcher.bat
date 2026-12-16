@echo off
REM ============================================================
REM  launcher.bat
REM  Quick launcher for the Traffic Monitor GUI Control Panel.
REM ============================================================

setlocal
set PROJECT_DIR=%~dp0

cd /d "%PROJECT_DIR%"
set "PYTHON_BIN=python"
if exist "%PROJECT_DIR%venv\Scripts\python.exe" set "PYTHON_BIN=%PROJECT_DIR%venv\Scripts\python.exe"
"%PYTHON_BIN%" -X utf8 "%PROJECT_DIR%control_panel.py"
if errorlevel 1 (
    echo Control panel could not start. Check the error above and run setup_windows.bat.
    pause
)
endlocal
