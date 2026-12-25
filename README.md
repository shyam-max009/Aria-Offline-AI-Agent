<div align="center">

# ARIA — Offline Local AI Workspace

**A privacy-first, 100% offline AI workspace powered by FastAPI and Ollama's native REST API.**

![Python](https://img.shields.io/badge/Python-3.10%2B-111114?style=flat-square)
![Ollama](https://img.shields.io/badge/Runtime-Ollama%20Local-111114?style=flat-square)
![Offline](https://img.shields.io/badge/Privacy-100%25%20Offline-111114?style=flat-square)
![License](https://img.shields.io/badge/License-MIT-111114?style=flat-square)

<br />

<img src="docs/screenshots/web-chat-dark.png" alt="ARIA Web Chat Workspace" width="100%" />

</div>

---

## Why This Project

- **Ephemeral-by-Default Privacy:** Conversations live strictly in volatile session memory (`Ephemeral Session`) and vanish automatically on refresh, lock, or restart—zero disk or `localStorage` traces unless **Persist All Chats Across Sessions** is explicitly enabled. Always includes 1-click **Save This Chat** (`.md`/`.json`), **Save All Chats** (`.json`/`.md`), and **Import/Restore (`.json`)**.
- **Offline Security, TOTP MFA & AES-256-GCM Encryption:** Optional local **App Lock** supporting salted PBKDF2-HMAC-SHA256 Master Password & 4–8 digit PIN, offline RFC 6238 TOTP authenticator MFA (local SVG QR code, zero external QR APIs), 8 single-use recovery codes, progressive brute-force rate limiting, idle auto-lock, and **AES-256-GCM** encryption at rest for saved chats and personalization profiles.
- **Native Ollama Engine (`127.0.0.1`):** Talks directly to Ollama's native endpoints (`POST /api/chat`, `GET /api/tags`, `GET /api/ps`, `POST /api/show`, `POST /api/pull`, `DELETE /api/delete`, `GET /api/version`) so `num_ctx`, `keep_alive`, `think`, and live `tok/s` telemetry work out of the box with loopback-only CORS.
- **Automatic New-Model Discovery & Dual UI:** Polls `/api/tags` on startup, focus, and every 15s to surface newly pulled local models via an **Add to Agent / Dismiss** prompt, paired with **Web Chat** (Markdown, syntax-highlighted code blocks, `.txt`/`.md`/`.pdf` document Q&A, Explain Modes, `Ctrl+K` Command Palette) and **Terminal** (`/?view=terminal` & standalone `chat.py`).

---

## Screenshots

| Web Chat (Dark Charcoal) | Monospace Terminal View | 7-Tab Workspace Preferences |
| :---: | :---: | :---: |
| ![Web Chat](docs/screenshots/web-chat-dark.png) | ![Terminal View](docs/screenshots/terminal-view.png) | ![Settings Panel](docs/screenshots/settings-panel.png) |

---

## Quick Start

### Prerequisites
- **Python 3.10+** (3.11 recommended)
- **Ollama** installed locally: <https://ollama.com/download> (pull at least one model, e.g. `ollama pull qwen3.5:4b` or `ollama pull llama3.2`)

### 1. Clone & Create a Virtual Environment
```bash
git clone https://github.com/<your-username>/aria-offline-ai-assistant.git
cd aria-offline-ai-assistant
python -m venv venv
```

### 2. Activate & Install Dependencies
```powershell
# Windows PowerShell
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
```bash
# macOS / Linux
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Launch ARIA
```bash
python run.py
```
Open **`http://127.0.0.1:8080`** in your browser (or **`http://127.0.0.1:8080/?view=terminal`** for Terminal mode).

> **Optional Launchers:** Run `python chat.py` for the standalone CLI while the server is running, double-click `start_AI.bat` (or `pythonw launcher_popup.pyw`) on Windows for the popup launcher, or run `docker compose up --build`.

---

## Architecture & Security Overview

- **Strict Loopback Isolation:** FastAPI binds to `127.0.0.1:8080` and proxies Ollama at `http://127.0.0.1:11434` with strict loopback CORS—no `0.0.0.0` binding, no wildcard `OLLAMA_ORIGINS="*"`, and zero external network calls.
- **Cryptographic Storage & Session Guard:** When App Lock is enabled, `GET /` locks the workspace on fresh load/refresh, unauthenticated API routes return `401`, credentials use `310,000`-iteration PBKDF2-HMAC-SHA256 key wrapping, and saved chats/personalization profiles are encrypted at rest with **AES-256-GCM** (`data/*.enc`).
- **Opt-In Personalization:** Disabled by default (`personalization_enabled=False`); only when opted in does the backend inject user preferences or extract style preferences locally via Ollama.
- **7-Tab Preferences (`Ctrl+,`):** General & Appearance, Engine & Inference, Model Manager, Agent & Prompts, Personalization & Memory, Security & Privacy, and Terminal/Data/Portable Config Export & Import.

---

## Project Structure

```text
aria-offline-ai-assistant/
├── app.py                   # FastAPI server, auth guard, Ollama proxy, chat/file/security routes
├── config.py                # Loopback URLs, 4 model presets, Explain Modes, prompt builder
├── models.py                # Pydantic schemas for settings, chats, benchmarks & traces
├── llm_engine.py            # Async native Ollama REST client (/api/chat, /api/tags, /api/ps, etc.)
├── memory.py                # Thread-safe bounded sliding-window conversation memory
├── security.py              # PBKDF2, RFC 6238 TOTP MFA, offline SVG QR, recovery codes, AES-256-GCM
├── personalization.py       # Opt-in local preference store & background extractor
├── guardrails.py            # Two-layer offline safety filter
├── explainability.py        # Prompt chain & guardrail decision tracer
├── benchmark.py             # Multi-model offline benchmark harness
├── run_benchmark_cli.py     # CLI benchmark runner
├── utils.py                 # Local hardware/OS telemetry helpers
├── run.py                   # Primary server entry point (auto-starts Ollama if installed)
├── chat.py                  # Standalone Rich monospace terminal CLI
├── start.py                 # Cross-platform combined launcher
├── launcher_popup.pyw       # Windows GUI popup launcher (Web Interface / Terminal Chat)
├── START.bat / start_AI.bat # Windows convenience batch launchers
├── Dockerfile               # Container build targeting port 8080
├── docker-compose.yml       # Loopback-mapped container setup (127.0.0.1:8080:8080)
├── requirements.txt         # Pinned Python dependencies
├── templates/index.html     # Single-page workspace UI & 7-tab Settings modal
├── static/css/style.css     # Matte charcoal / Light / System stylesheet
├── static/js/app.js         # Streaming Markdown, model discovery, lock screen & client state
├── docs/screenshots/        # Verified Web Chat, Terminal & Settings screenshots
└── tests/
    ├── test_aria.py         # Unit & FastAPI integration tests
    └── test_e2e_playwright.py # Automated browser E2E security & feature suite
```

---

## Troubleshooting

- **Ollama shows "Offline" on startup:** Make sure Ollama is installed and running (`ollama serve`), or check `http://127.0.0.1:11434/api/tags` in a terminal.
- **No models appear in the switcher:** Pull at least one model locally (for example `ollama pull qwen3.5:4b` or `ollama pull gemma4:e2b`); ARIA auto-detects installed models every 15s and on window focus.
- **Running the automated test suite:**
  ```bash
  python -m unittest discover -s tests -p "test_aria.py" -v
  ```

---

## License

This project is licensed under the [MIT License](LICENSE).
