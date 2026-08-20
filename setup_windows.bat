@echo off
REM ============================================================
REM  setup_windows.bat
REM  One-click environment setup for Windows
REM  Run once after extracting the project:
REM    setup_windows.bat
REM ============================================================

setlocal

set PROJECT_DIR=%~dp0
set VENV_DIR=%PROJECT_DIR%venv

echo.
echo ============================================================
echo   Real-Time Traffic Congestion Detection – Windows Setup
echo ============================================================
echo.

REM ── Check Python version ──────────────────────────────────────
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH.
    echo         Download Python 3.11+ from https://python.org
    pause & exit /b 1
)
for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do set PY_VER=%%v
echo [OK] Python %PY_VER%

REM ── Create virtual environment ────────────────────────────────
if not exist "%VENV_DIR%\Scripts\activate.bat" (
    echo [INFO] Creating virtual environment ...
    python -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo [ERROR] Failed to create venv.
        pause & exit /b 1
    )
    echo [OK] Virtual environment created.
) else (
    echo [OK] Virtual environment already exists.
)

REM ── Activate and install deps ─────────────────────────────────
call "%VENV_DIR%\Scripts\activate.bat"

echo.
echo [INFO] Upgrading pip ...
python -m pip install --upgrade pip --quiet

echo [INFO] Installing dependencies from requirements.txt ...
pip install -r "%PROJECT_DIR%requirements.txt"
if errorlevel 1 (
    echo [WARN] Some packages may have failed to install.
    echo        See errors above. GPU packages are optional.
)

REM ── Create missing directories ────────────────────────────────
if not exist "%PROJECT_DIR%videos"  mkdir "%PROJECT_DIR%videos"
if not exist "%PROJECT_DIR%logs"    mkdir "%PROJECT_DIR%logs"
if not exist "%PROJECT_DIR%models"  mkdir "%PROJECT_DIR%models"

REM ── Run self-test ─────────────────────────────────────────────
echo.
echo [INFO] Running system self-test (skipping camera) ...
python "%PROJECT_DIR%test_system.py" --skip-camera --skip-yolo
echo.

REM ── SUMO check ───────────────────────────────────────────────
echo [INFO] Checking SUMO ...
sumo --version >nul 2>&1
if errorlevel 1 (
    echo [WARN] SUMO not found. If you need SUMO integration:
    echo        Download from https://sumo.dlr.de/docs/Downloads.php
    echo        Then set SUMO_HOME and add %%SUMO_HOME%%\tools to PYTHONPATH.
) else (
    for /f "tokens=3 delims= " %%v in ('sumo --version 2^>^&1 ^| findstr "SUMO"') do set SUMO_VER=%%v
    echo [OK] SUMO found.
)

echo.
echo ============================================================
echo   Setup complete!
echo.
echo   Activate environment:   venv\Scripts\activate
echo   Run the system:         python main.py --no-sumo --no-esp32
echo   Run tests:              python test_system.py --skip-camera
echo   View help:              python main.py --help
echo ============================================================
echo.
pause
endlocal
