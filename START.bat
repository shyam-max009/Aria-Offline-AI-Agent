@echo off
chcp 65001 >nul
title ARIA — Launching...
color 0B
cls

echo.
echo  ╔══════════════════════════════════════════════════════╗
echo  ║          ARIA — Offline AI Assistant                ║
echo  ║      Starting Web + Terminal + Browser...           ║
echo  ╚══════════════════════════════════════════════════════╝
echo.

pushd "%~dp0"

set "PY_CMD=python"
if exist "venv\Scripts\python.exe" set "PY_CMD=venv\Scripts\python.exe"

:: ── STEP 1: Start Ollama if not running ──────────────────────────────────────
echo  [1/4]  Checking Ollama engine...
curl -sf --max-time 2 http://127.0.0.1:11434/api/tags >nul 2>&1
if %errorlevel% neq 0 (
    echo         Ollama not running — starting it now...
    where ollama >nul 2>&1
    if %errorlevel% equ 0 (
        start "Ollama Engine" /min ollama serve
    ) else (
        start "Ollama Engine" /min "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" serve
    )
    echo         Waiting for Ollama HTTP API to become ready...
    set /a otries=0
:wait_ollama
    timeout /t 1 /nobreak >nul
    curl -sf --max-time 2 http://127.0.0.1:11434/api/tags >nul 2>&1
    if %errorlevel% equ 0 goto ollama_ready
    set /a otries+=1
    if %otries% lss 20 goto wait_ollama
    echo.
    echo  [ERROR] Ollama failed to start. Make sure Ollama is installed.
    echo          Download: https://ollama.com
    echo.
    pause
    exit /b 1
:ollama_ready
    echo  [OK]   Ollama is running.
) else (
    echo  [OK]   Ollama already running on port 11434.
)

echo.

:: ── STEP 2: Install dependencies silently ────────────────────────────────────
echo  [2/4]  Checking Python dependencies...
"%PY_CMD%" -m pip install -r requirements.txt --quiet --disable-pip-version-check
echo  [OK]   Dependencies ready.
echo.

:: ── STEP 3: Start ARIA web server in a NEW window ────────────────────────────
echo  [3/4]  Starting ARIA web server (port 8080)...
start "ARIA Web Server" /min "%PY_CMD%" run.py --no-browser
echo         Waiting for server to come online...

:: Poll until server responds (up to 15 seconds)
set /a tries=0
:waitloop
timeout /t 1 /nobreak >nul
curl -s http://127.0.0.1:8080/health >nul 2>&1
if %errorlevel% equ 0 goto server_ready
set /a tries+=1
if %tries% lss 15 goto waitloop
echo  [WARN] Server taking longer than expected — continuing anyway...
goto open_browser

:server_ready
echo  [OK]   ARIA server is online at http://127.0.0.1:8080

:open_browser
echo.

:: ── STEP 4: Open browser ─────────────────────────────────────────────────────
echo  [4/4]  Opening browser...
start "" "http://127.0.0.1:8080"
timeout /t 1 /nobreak >nul

:: ── STEP 5: Launch Terminal Chat in THIS window ───────────────────────────────
color 0A
cls
echo.
echo  ╔══════════════════════════════════════════════════════╗
echo  ║          ARIA — Terminal Chat Mode                  ║
echo  ║   Web UI also open at http://127.0.0.1:8080        ║
echo  ║   Type /exit to quit — Ctrl+C to force stop        ║
echo  ╚══════════════════════════════════════════════════════╝
echo.

"%PY_CMD%" chat.py

:: ── Cleanup on exit ──────────────────────────────────────────────────────────
echo.
echo  Shutting down ARIA web server...
taskkill /fi "WindowTitle eq ARIA Web Server" /f >nul 2>&1
echo  Goodbye!
popd
timeout /t 2 /nobreak >nul
