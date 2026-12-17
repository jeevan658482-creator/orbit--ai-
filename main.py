"""Desktop entry point for Orbit (Phase 2 UI, tray, and global shortcuts)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from app.core.bootstrap import create_application_context


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orbit",
        description="Orbit (0.1.0) — Think with Orbit. Act with Pop.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print current status summary as JSON without launching the desktop UI.",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Print human-readable status summary without launching the desktop UI.",
    )
    parser.add_argument(
        "--mode",
        choices=("chat", "pop", "settings", "tray"),
        default="chat",
        help="Initial surface to show on launch (default: chat).",
    )
    parser.add_argument(
        "--no-tray",
        action="store_true",
        help="Disable system tray integration (useful for automated diagnostics).",
    )
    return parser


def _print_status(as_json: bool) -> int:
    from pathlib import Path

    from app.security.credentials import InMemoryCredentialStore

    context = create_application_context(
        db_path=Path(":memory:"),
        credential_store=InMemoryCredentialStore(),
    )
    try:
        summary = context.status_summary()
    finally:
        context.storage.close()
    if as_json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"{summary['application']} {summary['version']} — {summary['tagline']}")
        print(f"Status: {summary['phase']}")
        print(
            f"Security posture: {summary['capabilities_denied_by_default']}/"
            f"{summary['capabilities_total']} capabilities denied by default; "
            f"autonomy={summary['autonomy_level']}; "
            f"chat_computer_control={summary['chat_has_computer_control']}"
        )
        print("Desktop UI & global shortcuts enabled; AI adapters and computer control remain off.")
    return 0


def launch_desktop_app(*, mode: str = "chat", enable_tray: bool = True) -> int:
    """Launch the single-instance PySide6 desktop shell."""
    from PySide6.QtWidgets import QApplication

    from app.ui.controller import OrbitDesktopApp

    qt_app = QApplication.instance()
    owns_app = qt_app is None
    if qt_app is None:
        qt_app = QApplication(sys.argv)
    qt_app.setApplicationName("Orbit")
    qt_app.setApplicationVersion("0.1.0")

    controller = OrbitDesktopApp(app=qt_app, enable_tray=enable_tray)
    command_map = {
        "chat": "show_chat",
        "pop": "show_pop",
        "settings": "show_settings",
        "tray": "show_chat",
    }
    if not controller.acquire_single_instance(command_map.get(mode, "show_chat")):
        return 0

    needs_onboarding = mode != "tray" and not controller.settings.selected_model
    controller.start(initial_mode=mode, show_on_start=(mode != "tray" and not needs_onboarding))
    if needs_onboarding:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

        welcome = QDialog()
        welcome.setObjectName("OnboardingDialog")
        welcome.setWindowTitle("Welcome to Orbit")
        welcome.setMinimumWidth(460)
        welcome.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

        outer = QVBoxLayout(welcome)
        outer.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("PanelBox")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(10)

        heading = QLabel("Welcome to Orbit")
        heading.setObjectName("TitleLabel")
        subtitle = QLabel("Choose how Orbit connects to AI. No model is bundled.")
        subtitle.setObjectName("SubtitleLabel")
        subtitle.setWordWrap(True)

        body = QLabel(
            f"Chat: {controller.settings.chat_shortcut} · Pop: {controller.settings.pop_shortcut}\n"
            f"Emergency stop: {controller.settings.emergency_stop_shortcut}\n\n"
            "Local model: LM Studio or Ollama on your PC.\n"
            "Cloud model: bring your own API key; usage may cost money.\n\n"
            "Test connection → Ask your first question. All sensitive capabilities start denied."
        )
        body.setWordWrap(True)

        btn_row = QHBoxLayout()
        skip_btn = QPushButton("Continue to Orbit")
        open_btn = QPushButton("Local model")
        cloud_btn = QPushButton("Cloud model")
        open_btn.setObjectName("PrimaryButton")

        def _finish_to_mode() -> None:
            welcome.accept()
            if mode == "pop":
                controller.show_pop()
            elif mode == "settings":
                controller.show_settings()
            else:
                controller.show_chat()

        def _open_settings(provider: str) -> None:
            welcome.accept()
            controller.show_settings()
            settings = controller.settings_window
            settings.tabs.setCurrentIndex(2)
            idx = settings.provider_combo.findData(provider)
            if idx >= 0:
                settings.provider_combo.setCurrentIndex(idx)

        skip_btn.clicked.connect(_finish_to_mode)
        open_btn.clicked.connect(lambda: _open_settings("lm_studio"))
        cloud_btn.clicked.connect(lambda: _open_settings("openai"))
        welcome.rejected.connect(
            lambda: controller.show_pop() if mode == "pop" else controller.show_chat()
        )
        btn_row.addStretch(1)
        btn_row.addWidget(skip_btn)
        btn_row.addWidget(open_btn)
        btn_row.addWidget(cloud_btn)

        card_layout.addWidget(heading)
        card_layout.addWidget(subtitle)
        card_layout.addWidget(body)
        card_layout.addLayout(btn_row)
        outer.addWidget(card)
        controller._onboarding_dialog = welcome  # noqa: SLF001
        welcome.show()
        welcome.raise_()
        welcome.activateWindow()
    qt_app.aboutToQuit.connect(controller.hotkey_manager.unregister_all)
    qt_app.aboutToQuit.connect(controller.single_instance.release)
    qt_app.aboutToQuit.connect(controller.context.storage.close)
    if owns_app:
        return qt_app.exec()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.json or args.status:
        return _print_status(as_json=args.json)
    return launch_desktop_app(mode=args.mode, enable_tray=not args.no_tray)


if __name__ == "__main__":
    sys.exit(main())
