"""
launcher_popup.pyw — Centered GUI popup launcher for ARIA (start_AI shortcut).
Matches the matte charcoal theme (#0E0E11 / #141418 / #ECECEF / #FFFFFF).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
VENV_PY = BASE_DIR / "venv" / "Scripts" / "python.exe"
PYTHON_EXE = str(VENV_PY) if VENV_PY.exists() else sys.executable
OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
ARIA_HEALTH_URL = "http://127.0.0.1:8080/health"
ARIA_WEB_URL = "http://127.0.0.1:8080"

CANVAS = "#0e0e11"
SURFACE = "#141418"
SURFACE_HOVER = "#1d1d23"
BORDER = "#26262e"
BORDER_HI = "#3f3f4a"
TEXT_HI = "#ececef"
TEXT_MUTED = "#8e8e98"
WHITE_BTN = "#ffffff"
WHITE_FG = "#0e0e11"
ERR_RED = "#ef4444"


def _http_ok(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _find_ollama_exe() -> str | None:
    cmd = shutil.which("ollama")
    if cmd:
        return cmd
    candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(candidate) if candidate.exists() else None


def _ensure_ollama(status_cb) -> bool:
    if _http_ok(OLLAMA_TAGS_URL):
        return True
    ollama_cmd = _find_ollama_exe()
    if not ollama_cmd:
        return False
    status_cb("Starting Ollama...")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        subprocess.Popen(
            [ollama_cmd, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
    except Exception:
        return False
    for _ in range(15):
        if _http_ok(OLLAMA_TAGS_URL, timeout=1.5):
            return True
        time.sleep(1)
    env = os.environ.copy()
    env["CUDA_VISIBLE_DEVICES"] = "-1"
    try:
        subprocess.Popen(
            [ollama_cmd, "serve"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
    except Exception:
        return False
    for _ in range(15):
        if _http_ok(OLLAMA_TAGS_URL, timeout=1.5):
            return True
        time.sleep(1)
    return False


def _ensure_aria_server(status_cb) -> bool:
    if _http_ok(ARIA_HEALTH_URL):
        return True
    status_cb("ARIA is starting...")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        subprocess.Popen(
            [PYTHON_EXE, str(BASE_DIR / "run.py"), "--no-browser"],
            cwd=str(BASE_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )
    except Exception:
        return False
    for _ in range(25):
        if _http_ok(ARIA_HEALTH_URL, timeout=1.5):
            return True
        time.sleep(0.8)
    return False


class AriaLauncherPopup:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("ARIA Launcher")
        self.root.overrideredirect(True)
        self.root.configure(bg=BORDER_HI)
        self.root.attributes("-topmost", True)

        width, height = 400, 260
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - width) // 2)
        y = max(0, (sh - height) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

        self._busy = False
        self._build_ui()
        self._bind_drag()
        self.root.bind("<Escape>", lambda _e: self.root.destroy())
        self.root.bind("1", lambda _e: self.launch("web"))
        self.root.bind("2", lambda _e: self.launch("terminal"))

        threading.Thread(target=self._probe_initial_status, daemon=True).start()

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=CANVAS, padx=18, pady=16)
        outer.pack(fill="both", expand=True, padx=1, pady=1)

        top = tk.Frame(outer, bg=CANVAS)
        top.pack(fill="x")

        title_col = tk.Frame(top, bg=CANVAS)
        title_col.pack(side="left")
        tk.Label(
            title_col, text="ARIA", bg=CANVAS, fg=TEXT_HI,
            font=("Segoe UI", 12, "bold"), anchor="w",
        ).pack(anchor="w")
        tk.Label(
            title_col, text="Offline AI Assistant", bg=CANVAS, fg=TEXT_MUTED,
            font=("Segoe UI", 8), anchor="w",
        ).pack(anchor="w")

        close_btn = tk.Label(
            top, text="✕", bg=CANVAS, fg=TEXT_MUTED,
            font=("Segoe UI", 10, "bold"), cursor="hand2", padx=6, pady=2,
        )
        close_btn.pack(side="right", anchor="n")
        close_btn.bind("<Button-1>", lambda _e: self.root.destroy())
        close_btn.bind("<Enter>", lambda _e: close_btn.config(fg=TEXT_HI))
        close_btn.bind("<Leave>", lambda _e: close_btn.config(fg=TEXT_MUTED))

        tk.Label(
            outer, text="Select launch mode:",
            bg=CANVAS, fg=TEXT_MUTED, font=("Segoe UI", 9), anchor="w",
        ).pack(fill="x", pady=(14, 10))

        self.web_card = self._make_option(
            outer,
            title="Web Interface",
            subtitle="Open workspace in browser  (127.0.0.1:8080)",
            tag="1",
            primary=True,
            command=lambda: self.launch("web"),
        )
        self.web_card.pack(fill="x", pady=(0, 8))

        self.term_card = self._make_option(
            outer,
            title="Terminal Chat",
            subtitle="Open CLI console in terminal window",
            tag="2",
            primary=False,
            command=lambda: self.launch("terminal"),
        )
        self.term_card.pack(fill="x")

        self.status_var = tk.StringVar(value="Checking local runtime...")
        self.status_lbl = tk.Label(
            outer, textvariable=self.status_var, bg=CANVAS, fg=TEXT_MUTED,
            font=("Segoe UI", 8), anchor="w",
        )
        self.status_lbl.pack(fill="x", pady=(14, 0))

    def _make_option(self, parent, title: str, subtitle: str, tag: str, primary: bool, command):
        card = tk.Frame(
            parent, bg=SURFACE, padx=12, pady=10, cursor="hand2",
            highlightthickness=1, highlightbackground=BORDER,
        )
        left = tk.Frame(card, bg=SURFACE)
        left.pack(side="left", fill="x", expand=True)
        title_lbl = tk.Label(
            left, text=title, bg=SURFACE, fg=TEXT_HI,
            font=("Segoe UI", 10, "bold"), anchor="w",
        )
        title_lbl.pack(anchor="w")
        sub_lbl = tk.Label(
            left, text=subtitle, bg=SURFACE, fg=TEXT_MUTED,
            font=("Segoe UI", 8), anchor="w",
        )
        sub_lbl.pack(anchor="w")

        pill = tk.Label(
            card, text=tag,
            bg=WHITE_BTN if primary else SURFACE_HOVER,
            fg=WHITE_FG if primary else TEXT_HI,
            font=("Segoe UI", 8, "bold"), width=3, pady=3,
        )
        pill.pack(side="right", padx=(8, 0))

        widgets = [card, left, title_lbl, sub_lbl, pill]

        def on_enter(_e):
            if self._busy:
                return
            for w in (card, left, title_lbl, sub_lbl):
                w.config(bg=SURFACE_HOVER)
            card.config(highlightbackground=BORDER_HI)

        def on_leave(_e):
            if self._busy:
                return
            for w in (card, left, title_lbl, sub_lbl):
                w.config(bg=SURFACE)
            card.config(highlightbackground=BORDER)

        for w in widgets:
            w.bind("<Enter>", on_enter)
            w.bind("<Leave>", on_leave)
            w.bind("<Button-1>", lambda _e: command())
        return card

    def _bind_drag(self) -> None:
        self._drag_x = 0
        self._drag_y = 0

        def start(e):
            self._drag_x = e.x
            self._drag_y = e.y

        def move(e):
            x = self.root.winfo_x() + (e.x - self._drag_x)
            y = self.root.winfo_y() + (e.y - self._drag_y)
            self.root.geometry(f"+{x}+{y}")

        self.root.bind("<ButtonPress-1>", start)
        self.root.bind("<B1-Motion>", move)

    def _set_status(self, text: str, color: str = TEXT_MUTED) -> None:
        self.root.after(0, lambda: (self.status_var.set(text), self.status_lbl.config(fg=color)))

    def _probe_initial_status(self) -> None:
        ollama_up = _http_ok(OLLAMA_TAGS_URL, timeout=1.0)
        aria_up = _http_ok(ARIA_HEALTH_URL, timeout=1.0)
        if ollama_up and aria_up:
            self._set_status("Ready  •  Ollama & ARIA online", TEXT_HI)
        elif ollama_up:
            self._set_status("Ready  •  Ollama online", TEXT_HI)
        else:
            self._set_status("Select Web Interface or Terminal Chat to start", TEXT_MUTED)

    def launch(self, mode: str) -> None:
        if self._busy:
            return
        self._busy = True
        self._set_status("ARIA is starting...", TEXT_HI)
        threading.Thread(target=self._launch_worker, args=(mode,), daemon=True).start()

    def _launch_worker(self, mode: str) -> None:
        if not _ensure_ollama(self._set_status):
            self._set_status("Error: Ollama could not start.", ERR_RED)
            self._busy = False
            return
        if not _ensure_aria_server(self._set_status):
            self._set_status("Error: ARIA server did not respond.", ERR_RED)
            self._busy = False
            return
        if mode == "web":
            webbrowser.open(ARIA_WEB_URL)
            time.sleep(0.35)
            self.root.after(0, self.root.destroy)
            return
        if sys.platform == "win32":
            subprocess.Popen(
                [PYTHON_EXE, str(BASE_DIR / "chat.py")],
                cwd=str(BASE_DIR),
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
        else:
            subprocess.Popen([PYTHON_EXE, str(BASE_DIR / "chat.py")], cwd=str(BASE_DIR))
        time.sleep(0.2)
        self.root.after(0, self.root.destroy)

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    AriaLauncherPopup().run()
