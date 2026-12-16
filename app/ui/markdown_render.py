"""XSS-safe Markdown-to-HTML renderer for Orbit Chat conversation views."""

from __future__ import annotations

import html
import re
from typing import Sequence

from app.settings.models import ThemeMode
from app.ui.themes import get_palette


_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+\-]*)\n([\s\S]*?)```", re.MULTILINE)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)")


def render_markdown_fragment(text: str, mode: ThemeMode) -> str:
    """Convert untrusted Markdown text to escaped HTML with styled code blocks."""
    p = get_palette(mode)
    parts: list[str] = []
    pos = 0
    for match in _FENCE_RE.finditer(text):
        before = text[pos : match.start()]
        if before:
            parts.append(_format_prose(before, p.bg_elevated, p.border))
        lang = html.escape(match.group(1).strip() or "code")
        code = html.escape(match.group(2).rstrip("\n"))
        parts.append(
            f'<div style="margin:6px 0; border:1px solid {p.border}; border-radius:8px; '
            f'background:{p.bg_elevated}; padding:8px 10px;">'
            f'<div style="font-size:10px; color:{p.text_muted}; margin-bottom:4px;">{lang}</div>'
            f'<pre style="margin:0; white-space:pre-wrap; font-family:Consolas, monospace; '
            f'font-size:12px; color:{p.text_primary};">{code}</pre></div>'
        )
        pos = match.end()

    tail = text[pos:]
    if tail:
        parts.append(_format_prose(tail, p.bg_elevated, p.border))
    return "".join(parts)


def _format_prose(raw: str, code_bg: str, border: str) -> str:
    escaped = html.escape(raw)
    lines = escaped.splitlines()
    out: list[str] = []
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("### "):
            content = _format_inline(stripped[4:], code_bg, border)
            out.append(f'<div style="font-weight:700; font-size:13px; margin:4px 0;">{content}</div>')
        elif stripped.startswith("## "):
            content = _format_inline(stripped[3:], code_bg, border)
            out.append(f'<div style="font-weight:700; font-size:14px; margin:5px 0;">{content}</div>')
        elif stripped.startswith("# "):
            content = _format_inline(stripped[2:], code_bg, border)
            out.append(f'<div style="font-weight:700; font-size:15px; margin:6px 0;">{content}</div>')
        elif stripped.startswith("- ") or stripped.startswith("* "):
            content = _format_inline(stripped[2:], code_bg, border)
            out.append(f'<div style="margin-left:12px;">• {content}</div>')
        else:
            out.append(_format_inline(line, code_bg, border) if line else "<br/>")
    return "<br/>".join(out).replace("</div><br/>", "</div>")


def _format_inline(escaped_line: str, code_bg: str, border: str) -> str:
    line = _INLINE_CODE_RE.sub(
        rf'<code style="background:{code_bg}; border:1px solid {border}; '
        rf'border-radius:4px; padding:1px 4px; font-family:Consolas, monospace; font-size:12px;">\1</code>',
        escaped_line,
    )
    line = _BOLD_RE.sub(r"<strong>\1</strong>", line)
    line = _ITALIC_RE.sub(r"<em>\1</em>", line)
    return line


def render_conversation_html(
    turns: Sequence[tuple[str, str]],
    *,
    mode: ThemeMode,
    streaming_text: str = "",
) -> str:
    """Render full chat conversation HTML safely for QTextBrowser."""
    p = get_palette(mode)
    blocks: list[str] = []

    if not turns and not streaming_text:
        blocks.append(
            f'<div style="color:{p.text_muted}; padding:8px 4px;">'
            "Ask Orbit anything. Responses stream here with Markdown and code formatting."
            "</div>"
        )
    else:
        for role, content in turns:
            if role == "user":
                blocks.append(
                    f'<div style="margin:6px 0 8px 28px; padding:8px 11px; border-radius:12px; '
                    f'background:{p.bg_elevated}; border:1px solid {p.border};">'
                    f'<div style="font-size:10px; font-weight:700; color:{p.accent}; margin-bottom:2px;">You</div>'
                    f'<div>{render_markdown_fragment(content, mode)}</div></div>'
                )
            elif role == "error":
                blocks.append(
                    f'<div style="margin:6px 0; padding:8px 11px; border-radius:12px; '
                    f'background:{p.danger_bg}; border:1px solid {p.danger}; color:{p.danger};">'
                    f'{html.escape(content)}</div>'
                )
            elif role == "system":
                blocks.append(
                    f'<div style="margin:4px 0; font-size:11px; color:{p.text_muted};">'
                    f'{html.escape(content)}</div>'
                )
            else:
                blocks.append(
                    f'<div style="margin:6px 28px 10px 0; padding:9px 12px; border-radius:12px; '
                    f'background:{p.bg_surface}; border:1px solid {p.border};">'
                    f'<div style="font-size:10px; font-weight:700; color:{p.safe}; margin-bottom:2px;">Orbit</div>'
                    f'<div>{render_markdown_fragment(content, mode)}</div></div>'
                )

        if streaming_text:
            blocks.append(
                f'<div style="margin:6px 28px 10px 0; padding:9px 12px; border-radius:12px; '
                f'background:{p.bg_surface}; border:1px solid {p.accent};">'
                f'<div style="font-size:10px; font-weight:700; color:{p.accent}; margin-bottom:2px;">Orbit · Streaming…</div>'
                f'<div>{render_markdown_fragment(streaming_text, mode)}</div></div>'
            )

    return (
        f'<html><body style="margin:0; padding:4px; color:{p.text_primary}; '
        f'font-family:\'Segoe UI Variable Text\', \'Segoe UI\', sans-serif; font-size:13px;">'
        + "".join(blocks)
        + "</body></html>"
    )
