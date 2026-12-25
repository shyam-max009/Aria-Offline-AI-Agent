"""
run.py - Startup script for ARIA AI Assistant Web Server
Run: python run.py
Then open: http://127.0.0.1:8080
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def open_browser_delayed(url: str):
    time.sleep(1.6)
    try:
        webbrowser.open(url)
    except Exception:
        pass


def print_startup(host: str, port: int):
    display_host = "127.0.0.1" if host == "0.0.0.0" else host
    print()
    print("  ARIA is starting...")
    print(f"  Web UI   : http://{display_host}:{port}")
    print("  Runtime  : Ollama (local)")
    print("  Press Ctrl+C to stop.")
    print()


def parse_args():
    parser = argparse.ArgumentParser(description="ARIA Offline AI Server")
    parser.add_argument("--host", type=str, default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--reload", action="store_true", default=False)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        default=False,
        help="Skip auto-opening the browser.",
    )
    return parser.parse_args()


def free_port_if_busy(port: int):
    """Ensure port is not blocked before binding."""
    try:
        import psutil
        cur_pid = os.getpid()
        for proc in psutil.process_iter(["pid", "name"]):
            if proc.pid == cur_pid:
                continue
            try:
                for conn in proc.net_connections(kind="inet"):
                    if conn.laddr and conn.laddr.port == port:
                        proc.kill()
                        time.sleep(0.5)
            except Exception:
                pass
    except Exception:
        pass


def _ollama_http_ready(url: str = "http://127.0.0.1:11434/api/tags", timeout: float = 1.5) -> bool:
    """Return True when Ollama's HTTP /api/tags endpoint returns 200 OK."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def ensure_ollama_running(wait_seconds: int = 20) -> bool:
    """Start Ollama automatically in the background and wait until /api/tags responds."""
    if _ollama_http_ready():
        return True

    ollama_cmd = shutil.which("ollama")
    if not ollama_cmd:
        candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
        if candidate.exists():
            ollama_cmd = str(candidate)

    if not ollama_cmd:
        return False

    try:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        subprocess.Popen(
            [ollama_cmd, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
    except Exception:
        return False

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if _ollama_http_ready(timeout=2.0):
            return True
        time.sleep(0.5)
    return False


def main():
    args = parse_args()
    free_port_if_busy(args.port)
    ensure_ollama_running()
    print_startup(args.host, args.port)
    url = f"http://{args.host if args.host != '0.0.0.0' else '127.0.0.1'}:{args.port}"
    if not getattr(args, "no_browser", False):
        threading.Thread(target=open_browser_delayed, args=(url,), daemon=True).start()
    uvicorn.run(
        "app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
