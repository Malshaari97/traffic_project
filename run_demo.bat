@echo off
REM ============================================================
REM  run_demo.bat
REM  Quick launcher for the Traffic Monitor demo.
REM  Runs with detection only (no SUMO, no ESP32).
REM  Edit options below as needed.
REM ============================================================

setlocal
set PROJECT_DIR=%~dp0

REM ── Activate virtual environment ──────────────────────────────
if exist "%PROJECT_DIR%venv\Scripts\activate.bat" (
    call "%PROJECT_DIR%venv\Scripts\activate.bat"
) else (
    echo [WARN] venv not found – using system Python.
    echo        Run setup_windows.bat first for a clean environment.
)

REM ── Launch options ────────────────────────────────────────────
REM Change --source to:  webcam | esp32 | file
REM Remove --no-sumo if SUMO is installed and configured
REM Remove --no-esp32 if ESP32 receiver is connected

echo.
echo Starting Traffic Monitor (detection only) ...
echo Press Q in the video window to quit.
echo.

python "%PROJECT_DIR%main.py" ^
    --source   file ^
    --no-sumo  ^
    --no-esp32 ^
    --log-level INFO

echo.
echo Traffic Monitor stopped.
pause
endlocal
