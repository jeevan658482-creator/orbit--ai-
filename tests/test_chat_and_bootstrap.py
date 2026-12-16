"""Tests for Orbit Chat isolation, bootstrap context, entry point, and Phase 1 assets."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import main as orbit_main
from app.chat.interface import ChatService, NullChatProvider
from app.core.bootstrap import create_application_context
from app.core.contracts import AssistantMode, Capability
from app.permissions.models import AutonomyLevel, PermissionLevel
from app.security.boundaries import TrustSource
from app.security.credentials import InMemoryCredentialStore

REPO_ROOT = Path(__file__).resolve().parent.parent


class ChatAndBootstrapTests(unittest.TestCase):
    def test_chat_service_is_isolated_and_tags_output_untrusted(self) -> None:
        chat = ChatService(provider=NullChatProvider())
        self.assertEqual(chat.mode, AssistantMode.CHAT)
        self.assertFalse(chat.has_computer_control)

        response = chat.send_message("Explain Orbit architecture.")
        self.assertEqual(response.untrusted_output.source, TrustSource.MODEL_OUTPUT)
        self.assertIn("No live AI provider", response.text)

    def test_bootstrap_context_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=InMemoryCredentialStore(),
            )
            try:
                summary = ctx.status_summary()
                self.assertEqual(summary["application"], "Orbit")
                self.assertEqual(summary["version"], "0.1.0")
                self.assertEqual(summary["autonomy_level"], AutonomyLevel.ASSISTED.value)
                self.assertEqual(summary["capabilities_denied_by_default"], len(Capability))
                self.assertFalse(summary["chat_has_computer_control"])
                self.assertFalse(summary["runtime_active"])
                for cap in Capability:
                    self.assertEqual(ctx.policy.get_level(cap), PermissionLevel.DENIED)
            finally:
                ctx.storage.close()

    def test_main_entry_point_json(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = orbit_main.main(["--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["application"], "Orbit")
        self.assertEqual(payload["agent"], "Pop")

    def test_phase1_structure_and_website_config(self) -> None:
        expected_paths = [
            "AGENTS.md",
            "ARCHITECTURE.md",
            "SECURITY.md",
            "PROJECT_PLAN.md",
            "CHANGELOG.md",
            "README.md",
            "wrangler.jsonc",
            "website/index.html",
            "website/404.html",
            "website/css/styles.css",
            "website/js/main.js",
            "website/assets/orbit-mark.svg",
            "docs/THREAT_MODEL.md",
            "docs/PERMISSIONS.md",
            "docs/UI_AND_INTERACTION.md",
            "docs/CLOUDFLARE_DEPLOYMENT.md",
            "docs/DEPENDENCIES.md",
            ".github/workflows",
        ]
        for rel in expected_paths:
            self.assertTrue((REPO_ROOT / rel).exists(), f"Missing required Phase 1 path: {rel}")

        wrangler = json.loads((REPO_ROOT / "wrangler.jsonc").read_text(encoding="utf-8"))
        self.assertEqual(wrangler["name"], "orbit--ai")
        self.assertEqual(wrangler["assets"]["directory"], "./website")
        self.assertEqual(wrangler["assets"]["not_found_handling"], "404-page")

        index_html = (REPO_ROOT / "website/index.html").read_text(encoding="utf-8")
        self.assertIn("Coming Soon", index_html)
        for filename in ("Orbit-Setup.exe", "Orbit-Portable.zip"):
            self.assertIn(f'<button disabled aria-label="{filename} coming soon">Coming Soon</button>', index_html)
        self.assertNotIn("/releases/download/", index_html)
        self.assertIn("Think with Orbit", index_html)
        self.assertIn("https://github.com/jeevan658482-creator/orbit--ai-", index_html)


if __name__ == "__main__":
    unittest.main()
