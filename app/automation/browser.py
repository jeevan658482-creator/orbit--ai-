"""Isolated Playwright browser automation without accessing user profile credentials."""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field
from threading import Lock
from typing import Protocol

from app.security.boundaries import SecurityBoundaryError, TrustSource, UntrustedContent


class BrowserAutomationError(RuntimeError):
    """Raised when browser session startup or navigation fails."""


@dataclass(frozen=True, slots=True)
class BrowserPageSnapshot:
    """Structured browser observation with webpage content marked untrusted."""

    url: str
    title: str
    text_excerpt: UntrustedContent
    links: list[dict[str, str]] = field(default_factory=list)
    inputs: list[dict[str, str]] = field(default_factory=list)
    buttons: list[str] = field(default_factory=list)


def validate_browser_url(url: str) -> str:
    """Allow only http:// and https:// URLs; block file://, javascript:, and internal URIs."""
    clean = url.strip()
    if not clean:
        raise SecurityBoundaryError("Browser URL must not be empty.")
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise SecurityBoundaryError(
            f"Rejected unsafe browser URL '{url}'. Only http:// and https:// URLs are permitted."
        )
    return clean


class BrowserBackend(Protocol):
    """Pluggable isolated browser session backend."""

    @property
    def is_open(self) -> bool:
        """Return True if a browser page is currently open."""

    def open_url(self, url: str, *, timeout_ms: int = 15000) -> BrowserPageSnapshot:
        """Navigate to url in an isolated ephemeral session."""

    def get_page_info(self) -> BrowserPageSnapshot:
        """Extract structured title, links, inputs, buttons, and text excerpt."""

    def click_element(self, selector: str, *, timeout_ms: int = 5000) -> BrowserPageSnapshot:
        """Click an element matching selector on the current page."""

    def fill_input(self, selector: str, value: str, *, timeout_ms: int = 5000) -> BrowserPageSnapshot:
        """Fill an input matching selector on the current page."""

    def close(self) -> None:
        """Close the isolated browser session and release resources."""


class PlaywrightBrowserBackend:
    """Playwright-backed ephemeral Chromium/Edge/Chrome browser session."""

    def __init__(self, *, headless: bool = False) -> None:
        self._headless = headless
        self._lock = Lock()
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self._page is not None

    def _ensure_page(self):
        if self._page is not None:
            return self._page
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserAutomationError("Playwright package is not installed.") from exc

        pw = sync_playwright().start()
        browser = None
        last_err: Exception | None = None
        for launch_kwargs in (
            {"channel": "msedge", "headless": self._headless},
            {"channel": "chrome", "headless": self._headless},
            {"headless": self._headless},
        ):
            try:
                browser = pw.chromium.launch(**launch_kwargs)
                break
            except Exception as exc:
                last_err = exc
        if browser is None:
            pw.stop()
            raise BrowserAutomationError(
                f"Could not launch an isolated browser (Edge/Chrome/Chromium): {last_err}"
            )
        # Fresh incognito-like context: zero saved cookies, passwords, or history.
        context = browser.new_context()
        page = context.new_page()
        self._pw = pw
        self._browser = browser
        self._context = context
        self._page = page
        return page

    def _snapshot(self, page) -> BrowserPageSnapshot:  # noqa: ANN001
        url = str(page.url or "")
        title = str(page.title() or "")
        raw_text = str(page.evaluate("() => (document.body ? document.body.innerText : '')") or "")
        links = page.evaluate(
            """() => Array.from(document.querySelectorAll('a[href]')).slice(0, 20).map(a => ({
                text: (a.innerText || '').trim().slice(0, 80),
                href: (a.getAttribute('href') || '').slice(0, 240)
            }))"""
        )
        inputs = page.evaluate(
            """() => Array.from(document.querySelectorAll('input, textarea')).slice(0, 20).map(el => ({
                tag: el.tagName.toLowerCase(),
                type: el.getAttribute('type') || 'text',
                name: el.getAttribute('name') || el.getAttribute('id') || el.getAttribute('placeholder') || ''
            }))"""
        )
        buttons = page.evaluate(
            """() => Array.from(document.querySelectorAll('button, input[type=submit]')).slice(0, 20)
                .map(b => (b.innerText || b.getAttribute('value') || '').trim().slice(0, 60))
                .filter(Boolean)"""
        )
        return BrowserPageSnapshot(
            url=url,
            title=title,
            text_excerpt=UntrustedContent(
                source=TrustSource.WEBPAGE,
                content=raw_text[:2500],
                origin=url or "browser",
            ),
            links=list(links or []),
            inputs=list(inputs or []),
            buttons=list(buttons or []),
        )

    def open_url(self, url: str, *, timeout_ms: int = 15000) -> BrowserPageSnapshot:
        clean_url = validate_browser_url(url)
        with self._lock:
            page = self._ensure_page()
            page.goto(clean_url, wait_until="domcontentloaded", timeout=timeout_ms)
            return self._snapshot(page)

    def get_page_info(self) -> BrowserPageSnapshot:
        with self._lock:
            if self._page is None:
                raise BrowserAutomationError("No active browser session is open.")
            return self._snapshot(self._page)

    def click_element(self, selector: str, *, timeout_ms: int = 5000) -> BrowserPageSnapshot:
        clean_sel = selector.strip()
        if not clean_sel:
            raise SecurityBoundaryError("Selector must not be empty.")
        with self._lock:
            if self._page is None:
                raise BrowserAutomationError("No active browser session is open.")
            self._page.locator(clean_sel).first.click(timeout=timeout_ms)
            return self._snapshot(self._page)

    def fill_input(self, selector: str, value: str, *, timeout_ms: int = 5000) -> BrowserPageSnapshot:
        clean_sel = selector.strip()
        if not clean_sel:
            raise SecurityBoundaryError("Selector must not be empty.")
        if len(value) > 1000:
            raise SecurityBoundaryError("Browser input value exceeds maximum length (1000).")
        with self._lock:
            if self._page is None:
                raise BrowserAutomationError("No active browser session is open.")
            self._page.locator(clean_sel).first.fill(value, timeout=timeout_ms)
            return self._snapshot(self._page)

    def close(self) -> None:
        with self._lock:
            for obj, method in (
                (self._context, "close"),
                (self._browser, "close"),
                (self._pw, "stop"),
            ):
                if obj is not None:
                    try:
                        getattr(obj, method)()
                    except Exception:
                        pass
            self._page = None
            self._context = None
            self._browser = None
            self._pw = None


class BrowserService:
    """High-level permission-gated browser service delegating to an isolated backend."""

    def __init__(self, backend: BrowserBackend | None = None) -> None:
        self._backend: BrowserBackend = backend or PlaywrightBrowserBackend(headless=False)

    @property
    def is_open(self) -> bool:
        return self._backend.is_open

    def open_url(self, url: str) -> BrowserPageSnapshot:
        clean = validate_browser_url(url)
        return self._backend.open_url(clean)

    def get_page_info(self) -> BrowserPageSnapshot:
        return self._backend.get_page_info()

    def click_element(self, selector: str) -> BrowserPageSnapshot:
        return self._backend.click_element(selector)

    def fill_input(self, selector: str, value: str) -> BrowserPageSnapshot:
        return self._backend.fill_input(selector, value)

    def close(self) -> str:
        self._backend.close()
        return "closed"
