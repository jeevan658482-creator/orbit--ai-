"""Testable HTTP/HTTPS transport layer with timeouts, streaming, and cancellation."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPResponse
from typing import Iterator, Mapping, Protocol

from app.core.contracts import CancellationToken
from app.models.contracts import (
    AIProviderError,
    OfflineModeError,
    RequestCancelledError,
)


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    """Never forward credentials, user content or offline requests to a redirect."""

    def redirect_request(
        self, req: urllib.request.Request, fp: HTTPResponse, code: int, msg: str,
        headers: object, newurl: str,
    ) -> None:
        return None


def open_endpoint(request: urllib.request.Request, *, timeout: float) -> HTTPResponse:
    handlers: list[urllib.request.BaseHandler] = [_RejectRedirects()]
    if is_loopback_url(request.full_url):
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers).open(request, timeout=timeout)


def is_loopback_url(url: str) -> bool:
    """Return True if url targets localhost or loopback IP."""
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def validate_http_url(url: str, *, offline_mode: bool = False) -> str:
    """Validate HTTP(S) scheme and enforce offline-mode loopback restrictions."""
    clean = url.strip().rstrip("/")
    try:
        parsed = urllib.parse.urlsplit(clean)
        _ = parsed.port
    except ValueError as exc:
        raise AIProviderError("Invalid endpoint host or port.") from exc
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.query or parsed.fragment
            or "%" in parsed.netloc or "\\" in clean or any(ord(c) <= 32 for c in clean)):
        raise AIProviderError("Use a server URL without credentials, query or fragment. Use Save Key for keys.")
    if offline_mode and not is_loopback_url(clean):
        raise OfflineModeError(
            "Offline Mode is enabled. Non-local cloud endpoints are blocked."
        )
    if parsed.scheme != "https" and not is_loopback_url(clean):
        raise AIProviderError("Remote servers require HTTPS. HTTP is limited to loopback.")
    return clean


class HttpTransport(Protocol):
    """Protocol for JSON and line-streamed HTTP requests."""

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
        """Perform an HTTP request and parse a JSON object response."""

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
        """Stream UTF-8 decoded response lines incrementally."""


class UrllibHttpTransport:
    """Standard-library HTTP/HTTPS transport supporting streaming and cancellation."""

    def _build_request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str] | None,
        payload: Mapping[str, object] | None,
    ) -> urllib.request.Request:
        req_headers = {"Accept": "application/json", **(dict(headers) if headers else {})}
        data: bytes | None = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        return urllib.request.Request(url=url, data=data, headers=req_headers, method=method.upper())

    @staticmethod
    def _format_http_error(exc: urllib.error.HTTPError, url: str) -> AIProviderError:
        status = exc.code
        exc.close()
        if status in (401, 403):
            msg = "Authentication failed (check API key in Settings -> AI Providers)."
        elif status == 404:
            msg = f"Endpoint or model not found at {url}."
        elif status == 429:
            msg = "Provider rate limit or quota exceeded (HTTP 429)."
        else:
            msg = f"Provider returned HTTP {status}."
        return AIProviderError(msg)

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
        if cancellation_token is not None and cancellation_token.is_cancelled:
            raise RequestCancelledError(cancellation_token.reason or "Request cancelled.")

        req = self._build_request(method, url, headers, payload)
        try:
            with open_endpoint(req, timeout=max(1.0, float(timeout_seconds))) as resp:
                if cancellation_token is not None:
                    cancellation_token.register_callback(lambda _r: resp.close())
                    if cancellation_token.is_cancelled:
                        raise RequestCancelledError(cancellation_token.reason or "Request cancelled.")
                raw = resp.read().decode("utf-8", errors="replace")
        except RequestCancelledError:
            raise
        except urllib.error.HTTPError as exc:
            raise self._format_http_error(exc, url) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                raise RequestCancelledError(cancellation_token.reason or "Request cancelled.") from exc
            raise AIProviderError(f"Could not connect to {url}: {exc}") from exc

        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AIProviderError(f"Invalid JSON response from provider: {exc}") from exc
        if not isinstance(parsed, dict):
            raise AIProviderError("Unexpected non-object JSON response from provider.")
        return parsed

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
        if cancellation_token is not None and cancellation_token.is_cancelled:
            raise RequestCancelledError(cancellation_token.reason or "Request cancelled.")

        req = self._build_request(method, url, headers, payload)
        try:
            resp = open_endpoint(req, timeout=max(1.0, float(timeout_seconds)))
        except urllib.error.HTTPError as exc:
            raise self._format_http_error(exc, url) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            raise AIProviderError(f"Could not connect to {url}: {exc}") from exc

        if cancellation_token is not None:
            cancellation_token.register_callback(lambda _r: resp.close())

        try:
            while True:
                if cancellation_token is not None and cancellation_token.is_cancelled:
                    raise RequestCancelledError(cancellation_token.reason or "Request cancelled.")
                raw_line = resp.readline()
                if not raw_line:
                    break
                yield raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
        except RequestCancelledError:
            raise
        except (OSError, ValueError, TimeoutError, socket.timeout) as exc:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                raise RequestCancelledError(cancellation_token.reason or "Request cancelled.") from exc
            raise AIProviderError(f"Stream interrupted from {url}: {exc}") from exc
        finally:
            try:
                resp.close()
            except Exception:
                pass
