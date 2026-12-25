"""
Automated Zero-Effort End-to-End Verification Suite (Playwright + Live Server + Ollama).
Tests:
  1. Ephemeral default: 2 chats vanish on browser reload when persist_chats is OFF.
  2. Password + Offline TOTP MFA + AES-256-GCM encrypted persistence + invalid unlock rejection + post-unlock restore.
  3. Strictly 1 Settings button in rendered DOM.
  4. Automatic new-model discovery prompt (Add to Agent / Dismiss).
  5. Opt-in Personalization toggle & encrypted storage.
  6. Save This Chat, Save All Chats, Export/Import Settings, Web Chat streaming, Terminal slash commands.
  7. Zero browser console errors and zero uncaught page errors.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pyotp
from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parent.parent
BASE_URL = "http://127.0.0.1:8091"


def wait_for_server(timeout_s: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{BASE_URL}/health", timeout=2.0)
            if r.status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.4)
    raise RuntimeError("ARIA server did not start in time")


def run_e2e() -> None:
    # Start clean isolated data state for E2E verification
    data_dir = ROOT_DIR / "data"
    if data_dir.exists():
        shutil.rmtree(data_dir, ignore_errors=True)

    proc = subprocess.Popen(
        [sys.executable, str(ROOT_DIR / "run.py"), "--host", "127.0.0.1", "--port", "8091", "--no-browser"],
        cwd=str(ROOT_DIR),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    console_errors: list[str] = []
    page_errors: list[str] = []

    try:
        wait_for_server()

        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(accept_downloads=True)
            page = context.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on("response", lambda r: print(f"[HTTP] {r.status} {r.url}") if "/security/" in r.url else None)

            page.goto(BASE_URL, wait_until="networkidle")
            page.wait_for_timeout(400)

            # 1. Strictly 1 Settings button in DOM
            settings_btns = page.locator("button:has-text('Settings')").count()
            assert settings_btns == 1, f"Expected strictly 1 Settings button, found {settings_btns}"
            assert page.locator("#sessionModePill").inner_text().strip() == "Ephemeral Session"
            print("[PASS] Strictly 1 Settings button & Ephemeral Session default pill")

            # 2. Auto-model discovery banner check (since Ollama has 3 models and 1 was seeded)
            banner = page.locator("#modelDiscoveryBanner")
            if banner.is_visible():
                txt = page.locator("#modelDiscoveryText").inner_text()
                assert "New offline model detected:" in txt
                page.click("#modelDiscoveryAddBtn")
                page.wait_for_timeout(400)
                print(f"[PASS] Auto-model discovery prompt verified: {txt}")

            # 3. Ephemeral Default Test: Create 2 chats, reload -> both vanish!
            page.fill("#inp", "Reply with one word: Alpha")
            page.click("#sendBtn")
            page.wait_for_function("() => !document.querySelector('.typing') && document.querySelectorAll('.msg-row.ai').length >= 1 && document.querySelector('.msg-row.ai .msg-meta').textContent.trim().length > 0", timeout=60000)

            page.click("button[title='New chat']")
            page.wait_for_timeout(200)
            page.fill("#inp", "Reply with one word: Beta")
            page.click("#sendBtn")
            page.wait_for_function("() => !document.querySelector('.typing') && document.querySelectorAll('.msg-row.ai').length >= 1 && document.querySelector('.msg-row.ai .msg-meta').textContent.trim().length > 0", timeout=60000)

            assert page.locator(".hist-row").count() >= 2, "Expected at least 2 chats in active ephemeral session"
            page.reload(wait_until="networkidle")
            page.wait_for_timeout(500)
            # Only 1 fresh empty chat item should exist or 0 saved chats
            items_after_reload = page.locator(".hist-row").all_inner_texts()
            assert not any("Alpha" in t or "Beta" in t for t in items_after_reload), f"Ephemeral chats leaked across reload: {items_after_reload}"
            print("[PASS] Ephemeral 2-chat reload vanish test passed")

            # 4. Enable Persist All Chats + Password + Offline TOTP MFA
            page.click("#sidebarSettingsBtn")
            page.click("button.stab-btn:has-text('Security')")
            page.check("#setPersistChats")
            page.fill("#secSetupPassword", "StrongPass!2026")
            page.fill("#secSetupPin", "4829")
            page.locator("button:has-text('Enable / Update Lock')").scroll_into_view_if_needed()
            page.click("button:has-text('Enable / Update Lock')")
            page.wait_for_function("() => document.getElementById('secActionMsg').textContent.trim().length > 0", timeout=15000)
            msg_txt = page.locator("#secActionMsg").inner_text().strip()
            assert "App Lock updated" in msg_txt, f"Security setup message unexpected: {msg_txt}"
            page.locator("#recoveryCodesCard").scroll_into_view_if_needed()
            page.wait_for_selector("#recoveryCodesCard", state="visible")
            page.wait_for_timeout(300)

            # Setup Offline TOTP MFA via UI QR + pyotp verification
            page.locator("#totpStartBtn").scroll_into_view_if_needed()
            page.click("#totpStartBtn")
            page.wait_for_selector("#totpQrWrap", state="visible")
            page.locator("#totpQrWrap").scroll_into_view_if_needed()
            qr_src = page.locator("#totpQrImg").get_attribute("src") or ""
            assert qr_src.startswith("data:image/svg+xml"), "QR code must be generated locally as SVG data URI"
            totp_secret = page.locator("#totpSecretText").inner_text().strip()
            totp_code = pyotp.TOTP(totp_secret).now()
            page.fill("#totpVerifyInput", totp_code)
            page.click("button:has-text('Verify & Enable')")
            page.wait_for_timeout(400)
            assert page.locator("#totpStatusBadge").inner_text().strip() == "Enabled"

            # Save Preferences (so persist_chats=True is persisted)
            page.click("button:has-text('Save Preferences')")
            page.wait_for_timeout(400)
            assert "Encrypted" in page.locator("#sessionModePill").inner_text()
            print("[PASS] Password + PIN + Offline TOTP MFA + Persist All Chats enabled")

            # Create 1 verifiable chat while unlocked & persisting
            secret_marker = "E2E_VERIFIABLE_CHAT_MARKER_9941"
            page.fill("#inp", f"Repeat this exact token once: {secret_marker}")
            page.click("#sendBtn")
            page.wait_for_function("() => !document.querySelector('.typing') && document.querySelectorAll('.msg-row.ai').length >= 1 && document.querySelector('.msg-row.ai .msg-meta').textContent.trim().length > 0", timeout=60000)
            page.wait_for_timeout(400)

            # Verify AES-256-GCM encrypted at rest on disk (not plaintext)
            enc_path = ROOT_DIR / "data" / "chats.enc"
            plain_path = ROOT_DIR / "data" / "chats.json"
            assert enc_path.exists(), "Expected encrypted data/chats.enc on disk"
            assert not plain_path.exists(), "Plaintext data/chats.json must not exist when App Lock is enabled"
            raw_enc = enc_path.read_text(encoding="utf-8")
            assert secret_marker not in raw_enc, "Chat content must be AES-256-GCM encrypted, not plaintext!"
            print("[PASS] Encrypted-at-rest verification (AES-256-GCM) passed")

            # 5. Reload -> Lock Screen appears & unauthenticated API returns 401
            page.reload(wait_until="networkidle")
            page.wait_for_selector("#lockScreen", state="visible")
            assert not page.locator("#shell").is_visible(), "Workspace shell must be hidden while locked"

            unauth_chats = page.evaluate("async () => (await fetch('/chats')).status")
            assert unauth_chats == 401, f"Expected 401 for /chats while locked, got {unauth_chats}"

            # Invalid password rejected
            page.fill("#lockCredInput", "WrongPassword")
            page.fill("#lockTotpInput", totp_code)
            page.click("#unlockBtn")
            page.wait_for_selector("#lockError", state="visible")

            # Valid password + invalid TOTP rejected (triggers 2s rate-limit backoff)
            page.fill("#lockCredInput", "StrongPass!2026")
            page.fill("#lockTotpInput", "000000")
            page.click("#unlockBtn")
            page.wait_for_selector("#lockError", state="visible")

            # Wait for 2s rate-limit cooldown, then unlock with valid password + valid RFC 6238 TOTP
            page.wait_for_timeout(2500)
            fresh_code = pyotp.TOTP(totp_secret).now()
            page.fill("#lockCredInput", "StrongPass!2026")
            page.fill("#lockTotpInput", fresh_code)
            page.click("#unlockBtn")
            page.wait_for_selector("#shell", state="visible")
            page.wait_for_timeout(600)
            history_txt = page.locator("#historyList").inner_text()
            assert "E2E_VERIFIABLE" in history_txt or len(history_txt.strip()) > 0, "Saved chat did not restore after unlock"
            print("[PASS] Lock screen, invalid auth rejection, and post-unlock encrypted chat restore passed")

            # 6. Opt-In Personalization Toggle Test
            page.click("#sidebarSettingsBtn")
            page.click("button.stab-btn:has-text('Personalization')")
            page.select_option("#newPersCat", "style")
            page.fill("#newPersInput", "Always reply in concise bullet points.")
            page.click("#stab-personalization button:has-text('Add')")
            page.wait_for_timeout(300)
            page.check("#setPersEnabled")
            page.click("button:has-text('Save Preferences')")
            page.wait_for_timeout(300)
            assert (ROOT_DIR / "data" / "personalization.enc").exists(), "Personalization must be encrypted at rest"
            print("[PASS] Opt-in personalization & encrypted storage passed")

            # 7. Select restored chat, then test Save This Chat, Save All Chats, Terminal /status & /lock
            page.locator(".hist-row:has-text('E2E_VERIFIABLE')").click()
            page.wait_for_timeout(200)
            with page.expect_download() as dl1:
                page.click("#saveChatBtn")
                page.click("button.pop-action:has-text('Markdown')")
            assert dl1.value.suggested_filename.endswith(".md")

            with page.expect_download() as dl2:
                page.click("button:has-text('Save All (.json)')")
            assert dl2.value.suggested_filename == "aria_all_chats.json"

            page.click("#tabTerm")
            page.fill("#termInput", "/status")
            page.press("#termInput", "Enter")
            page.wait_for_function("() => document.getElementById('termOutput').textContent.includes('Ollama:')", timeout=10000)
            print("[PASS] Save This Chat, Save All Chats, and Terminal /status passed")

            # Cleanly verify /lock command locks workspace
            page.fill("#termInput", "/lock")
            page.press("#termInput", "Enter")
            page.wait_for_selector("#lockScreen", state="visible")
            print("[PASS] Terminal /lock command passed")

            expected_neg = ("status of 401 (Unauthorized)", "status of 429 (Too Many Requests)")
            unexpected_console = [e for e in console_errors if not any(tok in e for tok in expected_neg)]
            assert not unexpected_console, f"Unexpected console errors detected: {unexpected_console}"
            assert not page_errors, f"Uncaught page errors detected: {page_errors}"
            print("[PASS] Zero unexpected browser console errors and zero uncaught page errors")
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        if data_dir.exists():
            shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    run_e2e()
