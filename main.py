"""Minimal Phase 1 entry point for Orbit."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from app.core.bootstrap import create_application_context


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orbit",
        description="Orbit (0.1.0) — Think with Orbit. Act with Pop. [Phase 1 Scaffold]",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print Phase 1 status summary as JSON.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    context = create_application_context()
    summary = context.status_summary()

    if args.json:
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
        print("Runtime UI, hotkeys, AI adapters, and computer control are not active in Phase 1.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
