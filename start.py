"""
start.py — Single-command launcher for ARIA
Run this from any terminal:  python start.py

What it does:
  1. Checks if Ollama is running — starts it if not
  2. Starts the ARIA FastAPI web server on port 8080
  3. Opens the browser at http://127.0.0.1:8080
  4. Launches the terminal chat in the same window
  5. Shuts down the server cleanly when you type /exit
"""

from __future__ import annotations

import os
import sys
import time
import signal
import socket
import subprocess
import threading
import urllib.request
import webbrowser
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR    = Path(__file__).resolve().parent
VENV_PYTHON = BASE_DIR / "venv" / "Scripts" / "python.exe"
PYTHON      = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
OLLAMA_EXE  = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
OLLAMA_PORT = 11434
ARIA_PORT   = 8080

os.environ.setdefault("PYTHONIOENCODING", "utf-8")

# ── Colour helpers (Windows ANSI) ─────────────────────────────────────────────
os.system("")   # enable ANSI on Windows terminal
CYAN   = "\033[96m"
GREEN  = "\033[92m"
YELLOW = "\033[93m"
RED    = "\033[91m"
DIM    = "\033[2m"
BOLD   = "\033[1m"
RESET  = "\033[0m"

def log(step: str, msg: str, color: str = CYAN):
    print(f"  {color}{BOLD}[{step}]{RESET}  {msg}")

# ── Port check ────────────────────────────────────────────────────────────────
def port_open(port: int, host: str = "127.0.0.1", timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False

def ollama_http_ready(timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{OLLAMA_PORT}/api/tags", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False

# ── Step 1 — Ollama ───────────────────────────────────────────────────────────
def ensure_ollama():
    if ollama_http_ready():
        log("OK", "Ollama already running and responding on port 11434.", GREEN)
        return

    log("..", "Ollama not running — starting it now...", YELLOW)

    if not OLLAMA_EXE.exists():
        print(f"\n  {RED}[ERROR]{RESET} Ollama not found at:\n    {OLLAMA_EXE}")
        print(f"  Download from: https://ollama.com\n")
        sys.exit(1)

    subprocess.Popen(
        [str(OLLAMA_EXE), "serve"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )

    # Wait up to 20 seconds for Ollama HTTP /api/tags (including cold GPU initialization)
    for i in range(20):
        if ollama_http_ready(timeout=2.0):
            log("OK", f"Ollama ready and responding. ({i+1}s)", GREEN)
            return
        print(f"  {DIM}     initializing GPU & models... ({i+1}s){RESET}", end="\r")
        time.sleep(1)

    print()
    log("WARN", "Ollama is taking longer than expected — continuing anyway.", YELLOW)

# ── Step 2 — Start ARIA server ────────────────────────────────────────────────
server_proc: subprocess.Popen | None = None

def start_server() -> subprocess.Popen:
    global server_proc
    log("..", "Starting ARIA web server on port 8080...", CYAN)
    proc = subprocess.Popen(
        [PYTHON, "run.py", "--no-browser"],
        cwd=str(BASE_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    server_proc = proc

    # Poll until ARIA responds — up to 15 seconds
    for i in range(15):
        time.sleep(1)
        if port_open(ARIA_PORT):
            log("OK", f"ARIA server online at http://127.0.0.1:{ARIA_PORT}  ({i+1}s)", GREEN)
            return proc
        print(f"  {DIM}     waiting for server... ({i+1}s){RESET}", end="\r")

    print()
    log("WARN", "Server taking longer than expected — opening browser anyway.", YELLOW)
    return proc

# ── Step 3 — Open browser ─────────────────────────────────────────────────────
def open_browser():
    url = f"http://127.0.0.1:{ARIA_PORT}"
    log("..", f"Opening browser at {url}", CYAN)
    time.sleep(0.5)
    webbrowser.open(url)
    log("OK", "Browser opened.", GREEN)

# ── Step 4 — Run terminal chat ────────────────────────────────────────────────
def run_terminal_chat():
    """Launch chat.py in the current terminal window (foreground)."""
    # Small banner before handing over to chat.py
    print()
    print(f"  {CYAN}{'═'*54}{RESET}")
    print(f"  {BOLD}  ARIA Terminal Chat  {DIM}│  Web UI: http://127.0.0.1:{ARIA_PORT}{RESET}")
    print(f"  {DIM}  Type /exit to quit  │  /help for commands{RESET}")
    print(f"  {CYAN}{'═'*54}{RESET}")
    print()

    try:
        result = subprocess.run(
            [PYTHON, "chat.py"],
            cwd=str(BASE_DIR),
        )
    except KeyboardInterrupt:
        pass

# ── Cleanup ────────────────────────────────────────────────────────────────────
def shutdown(sig=None, frame=None):
    global server_proc
    print(f"\n\n  {YELLOW}Shutting down ARIA...{RESET}")
    if server_proc and server_proc.poll() is None:
        server_proc.terminate()
        try:
            server_proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            server_proc.kill()
    print(f"  {GREEN}ARIA stopped. Goodbye!{RESET}\n")
    sys.exit(0)

signal.signal(signal.SIGINT,  shutdown)
signal.signal(signal.SIGTERM, shutdown)

# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    os.system("cls" if sys.platform == "win32" else "clear")

    print(f"""
  {CYAN}{BOLD}╔══════════════════════════════════════════════════════╗
  ║          ARIA — Offline AI Assistant                ║
  ║      Starting everything with one command...        ║
  ╚══════════════════════════════════════════════════════╝{RESET}
""")

    # 1. Ollama
    print(f"  {BOLD}[1/4]{RESET}  Checking Ollama...")
    ensure_ollama()
    print()

    # 2. ARIA server
    print(f"  {BOLD}[2/4]{RESET}  Launching ARIA web server...")
    start_server()
    print()

    # 3. Browser
    print(f"  {BOLD}[3/4]{RESET}  Opening browser...")
    open_browser()
    print()

    # 4. Terminal chat (foreground — blocks until user types /exit)
    print(f"  {BOLD}[4/4]{RESET}  Launching terminal chat...")
    run_terminal_chat()

    # When chat exits, clean up
    shutdown()


if __name__ == "__main__":
    main()
