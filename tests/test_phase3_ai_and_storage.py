"""Phase 3 tests: AI providers, streaming, cancellation, SQLite, credentials, and Orbit Chat UI."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Iterator, Mapping
from unittest.mock import patch
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.agent.contracts import (
    Phase3PlanningFoundation,
    StructuredToolCall,
    detect_model_capabilities,
)
from app.core.bootstrap import create_application_context
from app.core.contracts import CancellationToken, Capability
from app.memory.storage import LocalStorage
from app.models.contracts import (
    AIProviderError,
    InferenceMessage,
    ModelDescriptor,
    ModelGenerationConfig,
    OfflineModeError,
    ProviderId,
    RequestCancelledError,
)
from app.models.providers import ProviderRegistry
from app.security.boundaries import SecurityBoundaryError
from app.security.credentials import (
    CredentialStoreError,
    InMemoryCredentialStore,
    WindowsCredentialManagerStore,
)
from app.settings.models import ThemeMode
from app.settings.store import SettingsStore
from app.ui.controller import OrbitDesktopApp
from app.ui.markdown_render import render_markdown_fragment


class MockHttpTransport:
    """Deterministic HTTP mock capturing requests and returning synthetic JSON/streams."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, str], dict[str, object] | None]] = []
        self.json_responses: dict[str, dict[str, object]] = {}
        self.stream_responses: dict[str, list[str]] = {}
        self.error_on_url: dict[str, Exception] = {}
        self.delay_per_line: float = 0.0

    def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        payload: Mapping[str, object] | None = None,
        timeout_seconds: float = 60.0,
        cancellation_token: CancellationToken | None = None,
    ) -> dict[str, object]:
        del timeout_seconds
        if cancellation_token is not None and cancellation_token.is_cancelled:
            raise RequestCancelledError("Cancelled")
        self.calls.append((method, url, dict(headers or {}), dict(payload) if payload else None))
        if url in self.error_on_url:
            raise self.error_on_url[url]
        return self.json_responses[url]

    def stream_lines(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        payload: Mapping[str, object] | None = None,
        timeout_seconds: float = 60.0,
        cancellation_token: CancellationToken | None = None,
    ) -> Iterator[str]:
        del timeout_seconds
        self.calls.append((method, url, dict(headers or {}), dict(payload) if payload else None))
        if url in self.error_on_url:
            raise self.error_on_url[url]
        for line in self.stream_responses.get(url, []):
            if cancellation_token is not None and cancellation_token.is_cancelled:
                raise RequestCancelledError("Cancelled mid-stream")
            if self.delay_per_line > 0:
                time.sleep(self.delay_per_line)
            yield line


class _StubHotkeyBackend:
    def register(self, hwnd: int, hotkey_id: int, modifiers: int, vk_code: int) -> tuple[bool, int]:
        del hwnd, hotkey_id, modifiers, vk_code
        return True, 0

    def unregister(self, hwnd: int, hotkey_id: int) -> None:
        del hwnd, hotkey_id


class ProviderRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.creds = InMemoryCredentialStore()
        self.transport = MockHttpTransport()
        self.registry = ProviderRegistry(credential_store=self.creds, transport=self.transport)

    def test_lm_studio_is_default_endpoint_and_streams(self) -> None:
        meta = self.registry.get_metadata(ProviderId.LM_STUDIO)
        self.assertEqual(meta.default_endpoint, "http://127.0.0.1:1234/v1")
        self.assertTrue(meta.is_local)

        self.transport.json_responses["http://127.0.0.1:1234/v1/models"] = {
            "data": [{"id": "qwen2.5-7b-instruct"}]
        }
        self.transport.stream_responses["http://127.0.0.1:1234/v1/chat/completions"] = [
            'data: {"choices":[{"delta":{"content":"Hi "}}]}',
            'data: {"choices":[{"delta":{"content":"there"}}]}',
            "data: [DONE]",
        ]

        cfg = ModelGenerationConfig(
            provider_id=ProviderId.LM_STUDIO,
            model="qwen2.5-7b-instruct",
            endpoint="http://127.0.0.1:1234/v1",
        )
        conn = self.registry.test_connection(cfg)
        self.assertTrue(conn.ok)
        self.assertEqual([m.model_id for m in conn.models], ["qwen2.5-7b-instruct"])

        chunks = list(
            self.registry.stream([InferenceMessage(role="user", content="Hello")], cfg)
        )
        self.assertEqual("".join(c.delta_text for c in chunks), "Hi there")

    def test_ollama_gemini_anthropic_and_openai_family_adapters(self) -> None:
        # Ollama
        self.transport.json_responses["http://127.0.0.1:11434/api/tags"] = {
            "models": [{"name": "llama3.2:latest"}]
        }
        self.transport.stream_responses["http://127.0.0.1:11434/api/chat"] = [
            '{"message":{"content":"Ola "},"done":false}',
            '{"message":{"content":"world"},"done":true,"done_reason":"stop"}',
        ]
        ollama_cfg = ModelGenerationConfig(
            provider_id=ProviderId.OLLAMA,
            model="llama3.2:latest",
            endpoint="http://127.0.0.1:11434",
        )
        self.assertEqual([m.model_id for m in self.registry.list_models(ollama_cfg)], ["llama3.2:latest"])
        self.assertEqual(
            "".join(c.delta_text for c in self.registry.stream([InferenceMessage("user", "hi")], ollama_cfg)),
            "Ola world",
        )

        # Google Gemini
        self.registry.set_api_key(ProviderId.GEMINI, "fake-gemini-key")
        self.transport.json_responses["https://generativelanguage.googleapis.com/v1beta/models"] = {
            "models": [
                {
                    "name": "models/gemini-2.5-flash",
                    "displayName": "Gemini 2.5 Flash",
                    "supportedGenerationMethods": ["generateContent"],
                }
            ]
        }
        self.transport.stream_responses[
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:streamGenerateContent?alt=sse"
        ] = [
            'data: {"candidates":[{"content":{"parts":[{"text":"Gem "}]}}]}',
            'data: {"candidates":[{"content":{"parts":[{"text":"ok"}]}}]}',
        ]
        gem_cfg = ModelGenerationConfig(
            provider_id=ProviderId.GEMINI,
            model="gemini-2.5-flash",
            endpoint="https://generativelanguage.googleapis.com/v1beta",
        )
        self.assertEqual([m.model_id for m in self.registry.list_models(gem_cfg)], ["gemini-2.5-flash"])
        self.assertEqual(
            "".join(
                c.delta_text
                for c in self.registry.stream(
                    [InferenceMessage("system", "Be brief"), InferenceMessage("user", "Hi")],
                    gem_cfg,
                )
            ),
            "Gem ok",
        )

        # Anthropic Claude
        self.registry.set_api_key(ProviderId.ANTHROPIC, "fake-claude-key")
        self.transport.stream_responses["https://api.anthropic.com/v1/messages"] = [
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Claude "}}',
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"ready"}}',
            'data: {"type":"message_stop"}',
        ]
        ant_cfg = ModelGenerationConfig(
            provider_id=ProviderId.ANTHROPIC,
            model="claude-sonnet-4-5",
            endpoint="https://api.anthropic.com/v1",
        )
        self.assertEqual(
            "".join(c.delta_text for c in self.registry.stream([InferenceMessage("user", "Hi")], ant_cfg)),
            "Claude ready",
        )

        # Groq / OpenRouter / OpenAI
        for pid, endpoint, model in (
            (ProviderId.OPENAI, "https://api.openai.com/v1", "gpt-4o-mini"),
            (ProviderId.GROQ, "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
            (ProviderId.OPENROUTER, "https://openrouter.ai/api/v1", "openrouter/auto"),
        ):
            self.registry.set_api_key(pid, "fake-cloud-key")
            self.transport.json_responses[f"{endpoint}/chat/completions"] = {
                "choices": [{"message": {"content": f"reply-{pid.value}"}}]
            }
            out = self.registry.generate(
                [InferenceMessage("user", "ping")],
                ModelGenerationConfig(provider_id=pid, model=model, endpoint=endpoint),
            )
            self.assertEqual(out, f"reply-{pid.value}")

    def test_offline_mode_blocks_cloud_but_allows_localhost(self) -> None:
        self.registry.set_api_key(ProviderId.OPENAI, "fake-openai-key")
        cloud_cfg = ModelGenerationConfig(
            provider_id=ProviderId.OPENAI,
            model="gpt-4o-mini",
            endpoint="https://api.openai.com/v1",
            offline_mode=True,
        )
        with self.assertRaises(OfflineModeError):
            self.registry.generate([InferenceMessage("user", "hi")], cloud_cfg)

        conn = self.registry.test_connection(cloud_cfg)
        self.assertFalse(conn.ok)
        self.assertIn("Offline Mode", conn.message)

        # Localhost LM Studio still works in offline mode
        self.transport.json_responses["http://127.0.0.1:1234/v1/models"] = {"data": []}
        local_cfg = ModelGenerationConfig(
            provider_id=ProviderId.LM_STUDIO,
            model="local",
            endpoint="http://127.0.0.1:1234/v1",
            offline_mode=True,
        )
        self.assertTrue(self.registry.test_connection(local_cfg).ok)

    def test_request_cancellation_and_connection_error(self) -> None:
        self.transport.stream_responses["http://127.0.0.1:1234/v1/chat/completions"] = [
            'data: {"choices":[{"delta":{"content":"Part 1"}}]}',
            'data: {"choices":[{"delta":{"content":"Part 2"}}]}',
        ]
        cfg = ModelGenerationConfig(
            provider_id=ProviderId.LM_STUDIO,
            model="local-model",
            endpoint="http://127.0.0.1:1234/v1",
        )
        token = CancellationToken("cancel_1")
        stream = self.registry.stream([InferenceMessage("user", "go")], cfg, cancellation_token=token)
        first = next(stream)
        self.assertEqual(first.delta_text, "Part 1")
        token.cancel("User stopped")
        with self.assertRaises(RequestCancelledError):
            next(stream)

        self.transport.error_on_url["http://127.0.0.1:1234/v1/models"] = AIProviderError(
            "Connection refused"
        )
        failed = self.registry.test_connection(cfg)
        self.assertFalse(failed.ok)
        self.assertIn("Connection refused", failed.message)


class CredentialsAndStorageTests(unittest.TestCase):
    def test_sqlite_conversation_crud_and_secret_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = LocalStorage(db_path=Path(tmp) / "orbit.db")
            try:
                c1 = db.create_conversation(
                    title="Architecture Q&A",
                    provider_id="lm_studio",
                    model_id="qwen2.5",
                )
                db.append_message(c1.conversation_id, "user", "Explain Orbit.")
                db.append_message(c1.conversation_id, "assistant", "Orbit separates Chat and Pop.")
                msgs = db.get_messages(c1.conversation_id)
                self.assertEqual(len(msgs), 2)
                self.assertTrue(db.delete_last_assistant_message(c1.conversation_id))
                self.assertEqual(len(db.get_messages(c1.conversation_id)), 1)

                c2 = db.create_conversation(title="Second Chat", provider_id="ollama", model_id="llama3")
                self.assertEqual(len(db.list_conversations()), 2)

                db.delete_conversation(c1.conversation_id)
                self.assertIsNone(db.get_conversation(c1.conversation_id))
                self.assertEqual(db.get_messages(c1.conversation_id), [])

                db.clear_all_conversations()
                self.assertEqual(db.list_conversations(), [])

                # Verify SQLite secure_delete is active and close() truncates WAL residue
                sec_del = db.execute_query("PRAGMA secure_delete;")
                self.assertEqual(sec_del[0][0], 1)

                from app.memory.storage import harden_private_directory_acl

                acl_dir = Path(tmp) / "acl_profile"
                acl_dir.mkdir()
                self.assertIsInstance(harden_private_directory_acl(acl_dir), bool)

                db.set_preference("theme", "dark")
                self.assertEqual(db.get_preference("theme"), "dark")
                with self.assertRaises(ValueError):
                    db.set_preference("openai_api_key", "never-store")
            finally:
                db.close()
                wal_file = Path(tmp) / "orbit.db-wal"
                self.assertTrue(not wal_file.exists() or wal_file.stat().st_size == 0)

    @unittest.skipUnless(sys.platform == "win32", "Windows Credential Manager test runs on Windows only.")
    def test_windows_credential_manager_roundtrip(self) -> None:
        store = WindowsCredentialManagerStore()
        target = f"Orbit/test/{uuid4().hex[:10]}"
        dummy_secret = "synthetic-cred-" + uuid4().hex[:8]
        try:
            store.set_secret(target, dummy_secret)
            self.assertTrue(store.has_secret(target))
            self.assertEqual(store.get_secret(target), dummy_secret)
        except CredentialStoreError as exc:
            if "Windows error 5" in str(exc):
                self.skipTest("Restricted sandbox denies write access to Windows Credential Manager.")
            raise
        finally:
            try:
                store.delete_secret(target)
            except CredentialStoreError:
                pass

    def test_windows_credential_manager_ctypes_logic_with_fake_vault(self) -> None:
        import ctypes
        from app.security.credentials import _CREDENTIALW

        vault: dict[str, bytes] = {}

        class _FakeAdvapi:
            def __init__(self) -> None:
                self.freed = 0
                self._keepalive: list[object] = []

            def CredWriteW(self, cred_ptr, flags):  # noqa: N802, ANN001
                del flags
                cred = ctypes.cast(cred_ptr, ctypes.POINTER(_CREDENTIALW)).contents
                vault[cred.TargetName] = ctypes.string_at(
                    cred.CredentialBlob, int(cred.CredentialBlobSize)
                )
                return 1

            def CredReadW(self, target, ctype, flags, out_ptr):  # noqa: N802, ANN001
                del ctype, flags
                if target not in vault:
                    ctypes.set_last_error(1168)
                    return 0
                raw = vault[target]
                buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
                cred = _CREDENTIALW()
                cred.TargetName = target
                cred.CredentialBlobSize = len(raw)
                cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
                ptr = ctypes.pointer(cred)
                self._keepalive.append((buf, cred, ptr))
                ctypes.memmove(out_ptr, ctypes.byref(ptr), ctypes.sizeof(ptr))
                return 1

            def CredDeleteW(self, target, ctype, flags):  # noqa: N802, ANN001
                del ctype, flags
                if target not in vault:
                    ctypes.set_last_error(1168)
                    return 0
                del vault[target]
                return 1

            def CredFree(self, ptr):  # noqa: N802, ANN001
                del ptr
                self.freed += 1

        fake_store = object.__new__(WindowsCredentialManagerStore)
        fake_adv = _FakeAdvapi()
        fake_store._advapi32 = fake_adv  # noqa: SLF001

        target = "Orbit/ai/openai"
        fake_store.set_secret(target, "synthetic-vault-secret")
        self.assertEqual(fake_store.get_secret(target), "synthetic-vault-secret")
        self.assertTrue(fake_store.has_secret(target))
        fake_store.delete_secret(target)
        self.assertIsNone(fake_store.get_secret(target))
        self.assertGreaterEqual(fake_adv.freed, 1)


class PopFoundationAndChatUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_pop_planning_foundation_and_tool_boundary(self) -> None:
        caps = detect_model_capabilities(
            ModelDescriptor(
                model_id="gpt-4o",
                provider_id=ProviderId.OPENAI,
                supports_tools=True,
                supports_vision=True,
            )
        )
        self.assertTrue(caps.supports_tools)
        self.assertTrue(caps.supports_vision)

        with self.assertRaises(SecurityBoundaryError):
            StructuredToolCall(
                tool_name="bad",
                required_capability=Capability.FILES_READ,
                arguments={"bypass_policy": True},
            )

        plan = Phase3PlanningFoundation().create_plan(
            "Inspect notes",
            available_tools=(),
            model_capabilities=caps,
        )
        self.assertFalse(plan.executable_in_current_phase)
        self.assertGreaterEqual(len(plan.steps), 1)

    def test_markdown_xss_escaping_and_code_blocks(self) -> None:
        html_out = render_markdown_fragment(
            "<script>alert(1)</script>\n```python\nprint('ok')\n```",
            ThemeMode.DARK,
        )
        self.assertNotIn("<script>", html_out)
        self.assertIn("&lt;script&gt;", html_out)
        self.assertIn("<pre", html_out)
        self.assertIn("print(&#x27;ok&#x27;)", html_out)

    def test_orbit_chat_streaming_stop_regenerate_copy_and_settings_probe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            transport = MockHttpTransport()
            transport.json_responses["http://127.0.0.1:1234/v1/models"] = {
                "data": [{"id": "qwen-local"}]
            }
            transport.stream_responses["http://127.0.0.1:1234/v1/chat/completions"] = [
                'data: {"choices":[{"delta":{"content":"First "}}]}',
                'data: {"choices":[{"delta":{"content":"reply"}}]}',
                "data: [DONE]",
            ]
            ctx = create_application_context(
                db_path=Path(tmp) / "orbit.db",
                credential_store=InMemoryCredentialStore(),
                transport=transport,
            )
            ctrl = OrbitDesktopApp(
                app=self.app,
                context=ctx,
                settings_store=SettingsStore(Path(tmp) / "settings.json"),
                hotkey_backend=_StubHotkeyBackend(),
                instance_name=f"orbit-p3-{uuid4().hex[:8]}",
                enable_tray=False,
            )
            try:
                ctrl.start(initial_mode="settings", show_on_start=True)

                # Test AI Provider settings: save API key, probe models asynchronously
                ctrl.settings_window.api_key_edit.setText("synthetic-key-test")
                ctrl.settings_window.save_api_key_for_selected_provider()
                self.assertTrue(ctx.provider_registry.has_api_key(ProviderId.LM_STUDIO))

                ctrl.settings_window.test_and_detect_models()
                ctrl.settings_window.wait_for_probe_idle(2000)
                QTest.qWait(100)
                self.assertEqual(ctrl.settings.selected_model, "qwen-local")
                self.assertIn("Connected", ctrl.settings_window.connection_status_badge.text())

                # Test streaming in Orbit Chat
                ctrl.show_chat()
                ctrl.chat_window.input_box.setPlainText("Say hi")
                ctrl.chat_window.send_btn.click()
                ctrl.chat_window.wait_for_idle(2000)
                QTest.qWait(100)
                self.assertEqual(
                    ctrl.chat_window.turns,
                    [("user", "Say hi"), ("assistant", "First reply")],
                )

                # Verify the exact write without touching the Windows user clipboard.
                with patch("app.ui.chat_window.QApplication.clipboard") as clipboard:
                    ctrl.chat_window.copy_last_response()
                    clipboard.return_value.setText.assert_called_once_with("First reply")
                self.assertIn("Copied", ctrl.chat_window.status_label.text())

                # Regenerate with new mocked response
                transport.stream_responses["http://127.0.0.1:1234/v1/chat/completions"] = [
                    'data: {"choices":[{"delta":{"content":"Regenerated reply"}}]}',
                    "data: [DONE]",
                ]
                ctrl.chat_window.regenerate_last_response()
                ctrl.chat_window.wait_for_idle(2000)
                QTest.qWait(100)
                self.assertEqual(
                    ctrl.chat_window.turns,
                    [("user", "Say hi"), ("assistant", "Regenerated reply")],
                )

                # Stop generation mid-stream
                transport.delay_per_line = 0.06
                transport.stream_responses["http://127.0.0.1:1234/v1/chat/completions"] = [
                    'data: {"choices":[{"delta":{"content":"Chunk 1 "}}]}',
                    'data: {"choices":[{"delta":{"content":"Chunk 2 "}}]}',
                    'data: {"choices":[{"delta":{"content":"Chunk 3"}}]}',
                ]
                ctrl.chat_window.input_box.setPlainText("Long answer")
                ctrl.chat_window.send_btn.click()
                QTest.qWait(50)
                ctrl.chat_window.stop_generation()
                ctrl.chat_window.wait_for_idle(2000)
                QTest.qWait(100)
                self.assertFalse(ctrl.chat_window.is_generating)

                # Clear & new chat
                ctrl.chat_window.start_new_chat()
                self.assertEqual(ctrl.chat_window.turns, [])
            finally:
                ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
