"""
security.py — 100% offline App Lock, PBKDF2-HMAC-SHA256 credential hashing,
RFC 6238 TOTP MFA (with offline SVG QR generation), single-use recovery codes,
brute-force backoff, idle auto-lock, and AES-256-GCM encryption at rest.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from threading import Lock
from typing import Any

import pyotp
import segno
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import config

PBKDF2_ITERS = 310_000
SESSION_COOKIE_NAME = "aria_lock_session"
BACKOFF_SCHEDULE = (0, 0, 2, 5, 15, 30, 60)


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _b64d(txt: str) -> bytes:
    return base64.urlsafe_b64decode(txt.encode("ascii"))


def _derive_key(secret: str, salt: bytes, iterations: int = PBKDF2_ITERS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, iterations, dklen=32)


def _hash_credential(secret: str) -> tuple[str, bytes]:
    salt = os.urandom(16)
    dk = _derive_key(secret, salt)
    # Use a distinct domain-separated verifier hash so verifier != wrapping KEK
    verifier = hashlib.sha256(b"verify:" + dk).digest()
    encoded = f"pbkdf2_sha256${PBKDF2_ITERS}${_b64e(salt)}${_b64e(verifier)}"
    kek = hashlib.sha256(b"wrap:" + dk).digest()
    return encoded, kek


def _verify_credential(secret: str, stored: str | None) -> bytes | None:
    if not stored or not secret:
        return None
    try:
        alg, iters_s, salt_b64, ver_b64 = stored.split("$", 3)
        if alg != "pbkdf2_sha256":
            return None
        salt = _b64d(salt_b64)
        dk = _derive_key(secret, salt, int(iters_s))
        expected = _b64d(ver_b64)
        actual = hashlib.sha256(b"verify:" + dk).digest()
        if hmac.compare_digest(actual, expected):
            return hashlib.sha256(b"wrap:" + dk).digest()
    except Exception:
        return None
    return None


def _wrap_data_key(data_key: bytes, kek: bytes) -> dict[str, str]:
    nonce = os.urandom(12)
    ct = AESGCM(kek).encrypt(nonce, data_key, b"aria-dk-wrap-v1")
    return {"nonce": _b64e(nonce), "ct": _b64e(ct)}


def _unwrap_data_key(wrapped: dict[str, str] | None, kek: bytes) -> bytes | None:
    if not wrapped:
        return None
    try:
        return AESGCM(kek).decrypt(_b64d(wrapped["nonce"]), _b64d(wrapped["ct"]), b"aria-dk-wrap-v1")
    except Exception:
        return None


def _encrypt_with_key(data_key: bytes, obj: Any, aad: bytes = b"aria-at-rest-v1") -> dict[str, Any]:
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    nonce = os.urandom(12)
    ct = AESGCM(data_key).encrypt(nonce, raw, aad)
    return {"v": 1, "alg": "AES-256-GCM", "nonce": _b64e(nonce), "ct": _b64e(ct)}


def _decrypt_with_key(data_key: bytes, envelope: dict[str, Any], aad: bytes = b"aria-at-rest-v1") -> Any:
    raw = AESGCM(data_key).decrypt(_b64d(envelope["nonce"]), _b64d(envelope["ct"]), aad)
    return json.loads(raw.decode("utf-8"))


class SecurityManager:
    """Manages local App Lock, Password/PIN/TOTP MFA, Recovery Codes, and AES-256-GCM encryption."""

    def __init__(self, security_file: Path | None = None) -> None:
        self._lock = Lock()
        self.security_file = security_file or config.SECURITY_FILE
        self._state: dict[str, Any] = self._load_state()
        self._data_key: bytes | None = None
        self._session_tokens: set[str] = set()
        self._pending_totp_secret: str | None = None
        self._failed_attempts: int = 0
        self._locked_until: float = 0.0
        self._last_activity: float = time.monotonic()

    def _default_state(self) -> dict[str, Any]:
        return {
            "enabled": False,
            "password_hash": None,
            "password_wrap": None,
            "pin_hash": None,
            "pin_wrap": None,
            "totp_enabled": False,
            "totp_required": True,
            "totp_secret_enc": None,
            "recovery_codes": [],  # list of {"hash": str, "wrap": dict}
            "auto_lock_minutes": 0,
        }

    def _load_state(self) -> dict[str, Any]:
        if self.security_file.exists():
            try:
                raw = json.loads(self.security_file.read_text(encoding="utf-8"))
                base = self._default_state()
                base.update(raw)
                return base
            except Exception:
                pass
        return self._default_state()

    def _save_state(self) -> None:
        self.security_file.parent.mkdir(parents=True, exist_ok=True)
        self.security_file.write_text(json.dumps(self._state, indent=2), encoding="utf-8")

    # ── Status & Idle Auto-Lock ───────────────────────────

    @property
    def is_enabled(self) -> bool:
        with self._lock:
            return bool(self._state.get("enabled"))

    def touch_activity(self) -> None:
        with self._lock:
            self._last_activity = time.monotonic()

    def _check_auto_lock_locked(self) -> None:
        if not self._state.get("enabled") or self._data_key is None:
            return
        mins = int(self._state.get("auto_lock_minutes") or 0)
        if mins > 0 and (time.monotonic() - self._last_activity) >= (mins * 60):
            self._lock_now_locked()

    def _lock_now_locked(self) -> None:
        self._data_key = None
        self._session_tokens.clear()

    def is_request_authorized(self, cookie_token: str | None) -> bool:
        with self._lock:
            self._check_auto_lock_locked()
            if not self._state.get("enabled"):
                return True
            if self._data_key is None or not cookie_token:
                return False
            ok = cookie_token in self._session_tokens
            if ok:
                self._last_activity = time.monotonic()
            return ok

    def get_public_status(self, cookie_token: str | None = None) -> dict[str, Any]:
        with self._lock:
            self._check_auto_lock_locked()
            enabled = bool(self._state.get("enabled"))
            unlocked = (not enabled) or (self._data_key is not None and bool(cookie_token) and cookie_token in self._session_tokens)
            return {
                "enabled": enabled,
                "unlocked": unlocked,
                "has_password": bool(self._state.get("password_hash")),
                "has_pin": bool(self._state.get("pin_hash")),
                "totp_enabled": bool(self._state.get("totp_enabled")),
                "totp_required": bool(self._state.get("totp_required", True)),
                "recovery_codes_remaining": len(self._state.get("recovery_codes") or []),
                "auto_lock_minutes": int(self._state.get("auto_lock_minutes") or 0),
                "retry_after": max(0, int(round(self._locked_until - time.monotonic()))),
            }

    # ── Setup & Credential Management ─────────────────────

    def _ensure_data_key_locked(self) -> bytes:
        if self._data_key is None:
            self._data_key = os.urandom(32)
        return self._data_key

    def _generate_recovery_codes_locked(self, data_key: bytes) -> list[str]:
        plain_codes: list[str] = []
        stored: list[dict[str, Any]] = []
        for _ in range(8):
            code = f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
            h, kek = _hash_credential(code)
            stored.append({"hash": h, "wrap": _wrap_data_key(data_key, kek)})
            plain_codes.append(code)
        self._state["recovery_codes"] = stored
        return plain_codes

    def setup_credentials(
        self,
        password: str | None = None,
        pin: str | None = None,
        auto_lock_minutes: int | None = None,
        totp_required: bool | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if not password and not pin and not (self._state.get("password_hash") or self._state.get("pin_hash")):
                raise ValueError("Provide a Master Password or a 4-8 digit PIN to enable App Lock.")

            if pin is not None and pin != "":
                if not pin.isdigit() or not (4 <= len(pin) <= 8):
                    raise ValueError("PIN must be 4 to 8 digits.")
            if password is not None and password != "" and len(password) < 6:
                raise ValueError("Master Password must be at least 6 characters.")

            dk = self._ensure_data_key_locked()
            recovery_codes: list[str] | None = None
            was_enabled = bool(self._state.get("enabled"))

            if password:
                ph, pkek = _hash_credential(password)
                self._state["password_hash"] = ph
                self._state["password_wrap"] = _wrap_data_key(dk, pkek)

            if pin:
                pih, pikek = _hash_credential(pin)
                self._state["pin_hash"] = pih
                self._state["pin_wrap"] = _wrap_data_key(dk, pikek)

            if auto_lock_minutes is not None:
                self._state["auto_lock_minutes"] = max(0, int(auto_lock_minutes))
            if totp_required is not None:
                self._state["totp_required"] = bool(totp_required)

            if not self._state.get("recovery_codes"):
                recovery_codes = self._generate_recovery_codes_locked(dk)

            self._state["enabled"] = True
            self._save_state()

            token = secrets.token_urlsafe(32)
            self._session_tokens.add(token)
            self._last_activity = time.monotonic()
            return {
                "enabled": True,
                "first_setup": not was_enabled,
                "recovery_codes": recovery_codes,
                "session_token": token,
            }

    def regenerate_recovery_codes(self) -> list[str]:
        with self._lock:
            dk = self._ensure_data_key_locked()
            codes = self._generate_recovery_codes_locked(dk)
            self._save_state()
            return codes

    def begin_totp_setup(self, issuer: str = "ARIA Offline AI", account: str = "local-user") -> dict[str, str]:
        with self._lock:
            secret = pyotp.random_base32()
            self._pending_totp_secret = secret
            uri = pyotp.TOTP(secret).provisioning_uri(name=account, issuer_name=issuer)
            qr_uri = segno.make(uri).svg_data_uri(scale=5, dark="#111111", light="#ffffff")
            return {"secret": secret, "provisioning_uri": uri, "qr_data_uri": qr_uri}

    def verify_and_enable_totp(self, code: str, required: bool = True) -> bool:
        with self._lock:
            if not self._state.get("enabled"):
                raise ValueError("Enable Master Password or PIN before enabling TOTP MFA.")
            secret = self._pending_totp_secret
            if not secret:
                raise ValueError("No pending TOTP setup. Generate a QR code first.")
            totp = pyotp.TOTP(secret)
            if not totp.verify((code or "").strip().replace(" ", ""), valid_window=1):
                return False
            dk = self._ensure_data_key_locked()
            self._state["totp_secret_enc"] = _encrypt_with_key(dk, {"secret": secret}, b"aria-totp-v1")
            self._state["totp_enabled"] = True
            self._state["totp_required"] = bool(required)
            self._pending_totp_secret = None
            self._save_state()
            return True

    def disable_totp(self) -> None:
        with self._lock:
            self._state["totp_enabled"] = False
            self._state["totp_secret_enc"] = None
            self._pending_totp_secret = None
            self._save_state()

    def unlock(
        self,
        credential: str = "",
        totp_code: str = "",
        recovery_code: str = "",
    ) -> tuple[bool, str | None, int, str]:
        """Returns (ok, session_token, retry_after_sec, error_message)."""
        with self._lock:
            now = time.monotonic()
            if now < self._locked_until:
                wait = max(1, int(round(self._locked_until - now)))
                return False, None, wait, f"Too many failed attempts. Try again in {wait}s."

            if not self._state.get("enabled"):
                token = secrets.token_urlsafe(32)
                self._session_tokens.add(token)
                return True, token, 0, ""

            dk: bytes | None = None
            used_recovery = False

            rec_clean = (recovery_code or "").strip().upper()
            if rec_clean:
                remaining: list[dict[str, Any]] = []
                for entry in self._state.get("recovery_codes") or []:
                    rkek = _verify_credential(rec_clean, entry.get("hash"))
                    if rkek and dk is None:
                        dk = _unwrap_data_key(entry.get("wrap"), rkek)
                        used_recovery = dk is not None
                    else:
                        remaining.append(entry)
                if used_recovery:
                    self._state["recovery_codes"] = remaining
            else:
                cred = credential or ""
                if self._state.get("password_hash"):
                    pkek = _verify_credential(cred, self._state["password_hash"])
                    if pkek:
                        dk = _unwrap_data_key(self._state.get("password_wrap"), pkek)
                if dk is None and self._state.get("pin_hash"):
                    pikek = _verify_credential(cred, self._state["pin_hash"])
                    if pikek:
                        dk = _unwrap_data_key(self._state.get("pin_wrap"), pikek)

                if dk is not None and self._state.get("totp_enabled") and self._state.get("totp_required", True):
                    code_clean = (totp_code or "").strip().replace(" ", "")
                    if not code_clean:
                        return False, None, 0, "6-digit authenticator code required."
                    try:
                        sec_obj = _decrypt_with_key(dk, self._state["totp_secret_enc"], b"aria-totp-v1")
                        if not pyotp.TOTP(sec_obj["secret"]).verify(code_clean, valid_window=1):
                            dk = None
                    except Exception:
                        dk = None

            if dk is None:
                self._failed_attempts += 1
                idx = min(self._failed_attempts, len(BACKOFF_SCHEDULE) - 1)
                cooldown = BACKOFF_SCHEDULE[idx]
                if cooldown > 0:
                    self._locked_until = time.monotonic() + cooldown
                return False, None, cooldown, "Invalid credentials or authenticator code."

            self._failed_attempts = 0
            self._locked_until = 0.0
            self._data_key = dk
            self._last_activity = time.monotonic()
            token = secrets.token_urlsafe(32)
            self._session_tokens.add(token)
            if used_recovery:
                self._save_state()
            return True, token, 0, ""

    def lock_now(self) -> None:
        with self._lock:
            self._lock_now_locked()

    def disable_security(self) -> None:
        with self._lock:
            self._state = self._default_state()
            self._data_key = None
            self._session_tokens.clear()
            self._pending_totp_secret = None
            self._failed_attempts = 0
            self._locked_until = 0.0
            self._save_state()

    # ── AES-256-GCM Encrypted-at-Rest Storage Helpers ─────

    def write_protected_json(self, plain_path: Path, enc_path: Path, obj: Any) -> None:
        """Write encrypted JSON when App Lock is enabled; otherwise plaintext JSON."""
        with self._lock:
            if self._state.get("enabled"):
                if self._data_key is None:
                    raise RuntimeError("Cannot write encrypted data while locked.")
                envelope = _encrypt_with_key(self._data_key, obj)
                enc_path.parent.mkdir(parents=True, exist_ok=True)
                enc_path.write_text(json.dumps(envelope), encoding="utf-8")
                if plain_path.exists():
                    plain_path.unlink(missing_ok=True)
            else:
                plain_path.parent.mkdir(parents=True, exist_ok=True)
                plain_path.write_text(json.dumps(obj, indent=2), encoding="utf-8")
                if enc_path.exists():
                    enc_path.unlink(missing_ok=True)

    def read_protected_json(self, plain_path: Path, enc_path: Path, default: Any) -> Any:
        with self._lock:
            if self._state.get("enabled"):
                if self._data_key is None:
                    return default
                if enc_path.exists():
                    try:
                        env = json.loads(enc_path.read_text(encoding="utf-8"))
                        return _decrypt_with_key(self._data_key, env)
                    except Exception:
                        return default
                if plain_path.exists():
                    try:
                        data = json.loads(plain_path.read_text(encoding="utf-8"))
                        # Migrate plaintext file to encrypted at rest automatically
                        env = _encrypt_with_key(self._data_key, data)
                        enc_path.write_text(json.dumps(env), encoding="utf-8")
                        plain_path.unlink(missing_ok=True)
                        return data
                    except Exception:
                        return default
                return default
            if plain_path.exists():
                try:
                    return json.loads(plain_path.read_text(encoding="utf-8"))
                except Exception:
                    return default
            return default

    def migrate_files_to_encrypted(self, pairs: list[tuple[Path, Path]]) -> None:
        with self._lock:
            if not self._state.get("enabled") or self._data_key is None:
                return
            for plain_path, enc_path in pairs:
                if plain_path.exists() and not enc_path.exists():
                    try:
                        data = json.loads(plain_path.read_text(encoding="utf-8"))
                        env = _encrypt_with_key(self._data_key, data)
                        enc_path.write_text(json.dumps(env), encoding="utf-8")
                        plain_path.unlink(missing_ok=True)
                    except Exception:
                        pass

    def migrate_files_to_plaintext(self, pairs: list[tuple[Path, Path]], data_key: bytes | None = None) -> None:
        with self._lock:
            dk = data_key or self._data_key
            if not dk:
                return
            for plain_path, enc_path in pairs:
                if enc_path.exists():
                    try:
                        env = json.loads(enc_path.read_text(encoding="utf-8"))
                        data = _decrypt_with_key(dk, env)
                        plain_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
                        enc_path.unlink(missing_ok=True)
                    except Exception:
                        pass
