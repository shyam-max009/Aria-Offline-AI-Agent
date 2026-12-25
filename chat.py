"""
chat.py - Monospace Terminal CLI for ARIA Offline AI Assistant
Supports: /help, /model, /mode, /status, /unload, /save, /saveall, /clear, /exit
"""

import asyncio
import ctypes
import os
import random
import sys
import time
from datetime import datetime
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    from rich.console import Console
    from rich.live import Live
    from rich.markdown import Markdown
    from rich.panel import Panel
    from rich.prompt import Prompt
    from rich.spinner import Spinner
    from rich.table import Table
    from rich.text import Text
    from rich import box
except ImportError:
    print("ERROR: 'rich' library not found. Run: pip install -r requirements.txt")
    sys.exit(1)

import httpx

console = Console(highlight=False)
BASE_URL = "http://127.0.0.1:8080"
SESSION = "term_" + datetime.now().strftime("%H%M%S")

EXPLAIN_MODES = ["normal", "simple", "step_by_step", "technical"]
available_models: list[str] = []
current_model = "llama3.2:latest"
current_mode = "normal"
display_name = ""

WELCOME_NEUTRAL = [
    "How can I help you today?",
    "Ready when you are.",
    "What's on your mind?",
    "Where should we start?",
    "Ask anything — running offline.",
    "Good to see you. Ready to begin?",
]
_greeting_idx = random.randrange(len(WELCOME_NEUTRAL))


def next_greeting() -> str:
    global _greeting_idx
    _greeting_idx = (_greeting_idx + 1) % len(WELCOME_NEUTRAL)
    if display_name:
        named = [
            f"How can I help today, {display_name}?",
            f"Ready when you are, {display_name}.",
            f"Good to see you, {display_name}.",
            f"Where should we start, {display_name}?",
            f"What are we building today, {display_name}?",
            f"Ask anything offline, {display_name}.",
        ]
        return named[_greeting_idx]
    return WELCOME_NEUTRAL[_greeting_idx]


def print_header(health: dict | None = None):
    console.clear()
    if health is None:
        console.print("[bold white]ARIA is starting...[/]")
        return
    ollama_state = "Ollama connected" if health.get("ollama_online") else "Ollama offline"
    console.print(
        f"[bold white]ARIA[/] [dim]|[/] {current_model} [dim]|[/] {current_mode} [dim]| {ollama_state}[/]"
    )
    console.print(f"\n[bold white]{next_greeting()}[/]")
    console.print("[dim]Commands: /help  /model  /mode  /status  /unload  /save  /saveall  /clear  /exit[/]\n")


async def load_user_settings():
    global current_mode, display_name
    try:
        async with httpx.AsyncClient(timeout=4) as c:
            r = await c.get(f"{BASE_URL}/settings")
            if r.status_code == 200:
                d = r.json()
                display_name = (d.get("display_name") or "").strip()
                if d.get("default_explain_mode") in EXPLAIN_MODES:
                    current_mode = d["default_explain_mode"]
    except Exception:
        pass


async def check_server():
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{BASE_URL}/health")
            d = r.json()
            return d.get("status") == "healthy", d
    except Exception:
        return False, {}


async def refresh_models():
    global available_models, current_model
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.get(f"{BASE_URL}/models")
            d = r.json()
            available_models = d.get("available_models", [])
            if d.get("default_model") and (not available_models or current_model not in available_models):
                current_model = d["default_model"]
    except Exception:
        pass


async def stream_chat(message: str):
    async with httpx.AsyncClient(timeout=120) as c:
        async with c.stream(
            "POST",
            f"{BASE_URL}/chat",
            json={
                "message": message,
                "session_id": SESSION,
                "model_name": current_model,
                "explain_mode": current_mode,
                "stream_events": False,
            },
        ) as resp:
            if resp.status_code >= 400:
                body = await resp.aread()
                raise RuntimeError(body.decode("utf-8", errors="replace"))
            async for chunk in resp.aiter_text():
                yield chunk


def cmd_help():
    console.print(
        "\n[bold]Commands[/]\n"
        "  /help     Show this menu\n"
        "  /model    List or switch installed Ollama model\n"
        "  /mode     Switch Explain Mode (normal, simple, step_by_step, technical)\n"
        "  /status   Show live Ollama, /api/ps memory & hardware status\n"
        "  /unload   Unload active model from GPU/RAM memory\n"
        "  /save     Save current conversation to Markdown (.md)\n"
        "  /saveall  Save all conversations to JSON backup archive\n"
        "  /clear    Clear screen and reset session memory\n"
        "  /exit     Quit ARIA\n"
    )


async def cmd_status():
    ok, health = await check_server()
    if not ok:
        console.print("[red]ARIA server or Ollama is unreachable.[/]")
        return
    hw = health.get("hardware", {})
    t = Table(show_header=False, box=box.SIMPLE, padding=(0, 2))
    t.add_column("k", style="dim", width=14)
    t.add_column("v", style="bold white")
    t.add_row("Server", "Online (127.0.0.1:8080)")
    t.add_row("Ollama", health.get("ollama_url", "127.0.0.1:11434"))
    t.add_row("Model", current_model)
    t.add_row("Explain Mode", current_mode)
    t.add_row("RAM Free", f"{hw.get('ram_available_mb', 0):.0f} MB")
    t.add_row("Session", SESSION)
    console.print(Panel(t, title="[bold]Status[/]", border_style="bright_black"))


async def cmd_unload():
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(f"{BASE_URL}/ollama/unload", json={"name": current_model})
            d = r.json()
            console.print(f"[dim]Unloaded: {d.get('models') or [current_model]}[/]\n")
    except Exception as exc:
        console.print(f"[red]Unload failed: {exc}[/]\n")


async def cmd_save():
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"{BASE_URL}/chats/{SESSION}/export?format=md")
            r.raise_for_status()
            out_path = Path(f"aria_{SESSION}.md")
            out_path.write_text(r.text, encoding="utf-8")
            console.print(f"[dim]Saved current chat to {out_path.resolve()}[/]\n")
    except Exception as exc:
        console.print(f"[red]Save failed: {exc}[/]\n")


async def cmd_saveall():
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"{BASE_URL}/chats/export?format=json")
            r.raise_for_status()
            out_path = Path("aria_all_chats.json")
            out_path.write_text(r.text, encoding="utf-8")
            console.print(f"[dim]Saved all chats to {out_path.resolve()}[/]\n")
    except Exception as exc:
        console.print(f"[red]Save all failed: {exc}[/]\n")


async def cmd_model():
    global current_model
    await refresh_models()
    models = available_models or [current_model]
    console.print("\n[bold]Installed Ollama models:[/]")
    for i, m in enumerate(models, 1):
        mark = "*" if m == current_model else " "
        console.print(f"  {mark} {i}. {m}")
    choice = Prompt.ask("[dim]Model number[/]", default="")
    if choice.isdigit() and 1 <= int(choice) <= len(models):
        current_model = models[int(choice) - 1]
        console.print(f"Active model: [bold]{current_model}[/]\n")


def cmd_mode():
    global current_mode
    console.print("\n[bold]Explain modes:[/]")
    for i, m in enumerate(EXPLAIN_MODES, 1):
        mark = "*" if m == current_mode else " "
        console.print(f"  {mark} {i}. {m}")
    choice = Prompt.ask("[dim]Mode number[/]", default="")
    if choice.isdigit() and 1 <= int(choice) <= len(EXPLAIN_MODES):
        current_mode = EXPLAIN_MODES[int(choice) - 1]
        console.print(f"Explain mode: [bold]{current_mode}[/]\n")


async def main():
    global SESSION
    if sys.platform == "win32":
        try:
            ctypes.windll.kernel32.SetConsoleTitleW("ARIA Terminal")
        except Exception:
            pass
    print_header(None)

    ok, health = await check_server()
    if not ok:
        console.print("[red]ARIA server is not running. Start it with: python run.py[/]")
        input("\nPress Enter to exit...")
        return

    await asyncio.gather(refresh_models(), load_user_settings())
    print_header(health)

    while True:
        try:
            user_in = Prompt.ask("[bold]You[/]", console=console).strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]ARIA closed.[/]")
            break

        if not user_in:
            continue

        cmd = user_in.lower()
        if cmd == "/exit":
            console.print("[dim]ARIA closed.[/]")
            break
        elif cmd == "/help":
            cmd_help(); continue
        elif cmd == "/clear":
            SESSION = "term_" + datetime.now().strftime("%H%M%S")
            _, h = await check_server()
            print_header(h or health); continue
        elif cmd == "/status":
            await cmd_status(); continue
        elif cmd == "/unload":
            await cmd_unload(); continue
        elif cmd in {"/save", "/export"}:
            await cmd_save(); continue
        elif cmd == "/saveall":
            await cmd_saveall(); continue
        elif cmd == "/model":
            await cmd_model(); continue
        elif cmd == "/mode":
            cmd_mode(); continue

        full = ""
        t_start = time.perf_counter()

        with Live(console=console, refresh_per_second=20) as live:
            live.update(Panel(
                Spinner("dots", text=" Thinking..."),
                title="[bold]ARIA[/]",
                border_style="bright_black",
            ))
            try:
                async for chunk in stream_chat(user_in):
                    full += chunk
                    display = Markdown(full) if len(full) > 24 else Text(full, style="white")
                    live.update(Panel(
                        display,
                        title=f"[bold]ARIA[/] [dim]({current_model} · {current_mode})[/]",
                        border_style="bright_black",
                    ))
            except Exception as e:
                live.update(Panel(f"[red]Error: {e}[/]", border_style="red"))

        elapsed = time.perf_counter() - t_start
        console.print(f"[dim]  {current_model} · {elapsed:.2f}s[/]\n")


if __name__ == "__main__":
    asyncio.run(main())
