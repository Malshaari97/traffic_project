@echo off
REM ============================================================
REM  launcher.bat
REM  Quick launcher for the Traffic Monitor GUI Control Panel.
REM ============================================================

setlocal
set PROJECT_DIR=%~dp0

REM ── Check for venv python ──────────────────────────────────
if exist "%PROJECT_DIR%venv\Scripts\python.exe" (
    echo [INFO] Starting GUI via Virtual Environment...
    start "" "%PROJECT_DIR%venv\Scripts\python.exe" "%PROJECT_DIR%gui_launcher.py"
) else (
    echo [WARN] Virtual environment not found.
    echo        Starting GUI via system Python...
    start "" python "%PROJECT_DIR%gui_launcher.py"
)

endlocal
