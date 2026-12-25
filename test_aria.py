"""Automated regression & verification tests for ARIA Offline AI Workspace."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import app as aria_app  # noqa: E402
import config  # noqa: E402


class AriaWorkspaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(aria_app.app)
        cls._orig_settings = cls.client.get("/settings").json()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.post("/settings", json=cls._orig_settings)

    def test_index_renders_single_settings_button_and_clean_welcome(self) -> None:
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        html = resp.text
        self.assertEqual(html.count('id="sidebarSettingsBtn"'), 1)
        self.assertEqual(html.count("openSettingsModal()"), 1)
        self.assertIn('id="setDisplayName"', html)
        self.assertIn("/static/js/app.js", html)

    def test_frontend_static_assets_present_and_clean(self) -> None:
        js = (ROOT_DIR / "static" / "js" / "app.js").read_text(encoding="utf-8")
        css = (ROOT_DIR / "static" / "css" / "style.css").read_text(encoding="utf-8")
        self.assertIn("WELCOME_NEUTRAL", js)
        self.assertIn("WELCOME_NAMED", js)
        self.assertIn("nextWelcomeSentence", js)
        self.assertNotIn("starter-card", js)
        self.assertNotIn(".starter-card", css)

    def test_health_and_models_endpoints(self) -> None:
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "healthy")

        models = self.client.get("/models")
        self.assertEqual(models.status_code, 200)
        data = models.json()
        self.assertEqual(len(data["presets"]), 4)

    def test_settings_roundtrip_and_export_import(self) -> None:
        cur = self.client.get("/settings").json()
        cur["display_name"] = "TestUser"
        cur["temperature"] = 0.45
        cur["num_ctx"] = 4096
        save_resp = self.client.post("/settings", json=cur)
        self.assertEqual(save_resp.status_code, 200)
        saved = save_resp.json()["settings"]
        self.assertEqual(saved["display_name"], "TestUser")
        self.assertAlmostEqual(saved["temperature"], 0.45)
        self.assertEqual(saved["num_ctx"], 4096)

        exp = self.client.get("/settings/export")
        self.assertEqual(exp.status_code, 200)
        exported_json = json.loads(exp.text)
        self.assertEqual(exported_json["display_name"], "TestUser")

        reset_resp = self.client.post("/settings/reset")
        self.assertEqual(reset_resp.status_code, 200)
        self.assertEqual(reset_resp.json()["settings"]["display_name"], "")

    def test_chat_lifecycle_and_exports(self) -> None:
        cid = "unit_test_chat_01"
        payload = {
            "id": cid,
            "title": "Unit Test Chat",
            "pinned": False,
            "model": config.DEFAULT_CHAT_MODEL,
            "explain_mode": "normal",
            "messages": [
                {"role": "user", "content": "Hello offline"},
                {"role": "assistant", "content": "Hi there offline."},
            ],
        }
        try:
            put_r = self.client.put(f"/chats/{cid}", json=payload)
            self.assertEqual(put_r.status_code, 200)

            patch_r = self.client.patch(f"/chats/{cid}", json={"pinned": True})
            self.assertEqual(patch_r.status_code, 200)
            self.assertTrue(patch_r.json()["chat"]["pinned"])

            md_r = self.client.get(f"/chats/{cid}/export?format=md")
            self.assertEqual(md_r.status_code, 200)
            self.assertIn("Hello offline", md_r.text)

            all_json_r = self.client.get("/chats/export?format=json")
            self.assertEqual(all_json_r.status_code, 200)
            self.assertIn(cid, all_json_r.text)

            all_md_r = self.client.get("/chats/export?format=md")
            self.assertEqual(all_md_r.status_code, 200)
            self.assertIn("Unit Test Chat", all_md_r.text)
        finally:
            self.client.delete(f"/chats/{cid}")

    def test_personalization_opt_in_and_prompt_injection(self) -> None:
        # Personalization defaults to OFF
        cur = self.client.get("/settings").json()
        self.assertFalse(cur["personalization_enabled"])
        self.assertFalse(cur["persist_chats"])

        # Add manual preference and verify prompt builder only injects when enabled
        add_r = self.client.post("/personalization/items", json={"content": "Use concise TypeScript examples", "category": "tech"})
        self.assertEqual(add_r.status_code, 200)
        item_id = add_r.json()["item"]["id"]
        try:
            prompt_off = config.build_system_prompt("normal", "", None, None)
            self.assertNotIn("USER PERSONALIZATION PREFERENCES", prompt_off)
            prompt_on = config.build_system_prompt("normal", "", None, ["[tech] Use concise TypeScript examples"])
            self.assertIn("Use concise TypeScript examples", prompt_on)
        finally:
            self.client.delete(f"/personalization/items/{item_id}")

    def test_security_manager_totp_recovery_and_aes_gcm(self) -> None:
        import pyotp
        from security import SecurityManager

        sec_file = ROOT_DIR / "data" / "test_sec_unit.json"
        plain_file = ROOT_DIR / "data" / "test_plain_unit.json"
        enc_file = ROOT_DIR / "data" / "test_enc_unit.enc"
        try:
            mgr = SecurityManager(security_file=sec_file)
            res = mgr.setup_credentials(password="UnitPass!99", pin="1234", auto_lock_minutes=5)
            self.assertTrue(res["enabled"])
            self.assertEqual(len(res["recovery_codes"]), 8)

            totp_info = mgr.begin_totp_setup()
            code = pyotp.TOTP(totp_info["secret"]).now()
            self.assertTrue(mgr.verify_and_enable_totp(code, required=True))

            # Write encrypted JSON and verify plaintext is absent on disk
            mgr.write_protected_json(plain_file, enc_file, {"secret_note": "AES_GCM_VERIFIED"})
            self.assertTrue(enc_file.exists())
            self.assertFalse(plain_file.exists())
            self.assertNotIn("AES_GCM_VERIFIED", enc_file.read_text(encoding="utf-8"))

            # Lock and unlock with password + TOTP
            mgr.lock_now()
            ok_bad, _, _, _ = mgr.unlock(credential="Wrong", totp_code=code)
            self.assertFalse(ok_bad)
            ok_good, _, _, _ = mgr.unlock(credential="UnitPass!99", totp_code=pyotp.TOTP(totp_info["secret"]).now())
            self.assertTrue(ok_good)
            loaded = mgr.read_protected_json(plain_file, enc_file, {})
            self.assertEqual(loaded["secret_note"], "AES_GCM_VERIFIED")
        finally:
            for f in (sec_file, plain_file, enc_file):
                f.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
