"""Testable HTTP/HTTPS transport layer with timeouts, streaming, and cancellation."""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Iterator, Mapping, Protocol

from app.core.contracts import CancellationToken
from app.models.contracts import (
    AIProviderError,
    OfflineModeError,
    RequestCancelledError,
)


def is_loopback_url(url: str) -> bool:
    """Return True if url targets localhost or loopback IP."""
    parsed = urllib.parse.urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def validate_http_url(url: str, *, offline_mode: bool = False) -> str:
    """Validate HTTP(S) scheme and enforce offline-mode loopback restrictions."""
    clean = url.strip().rstrip("/")
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise AIProviderError(f"Invalid AI endpoint URL: '{url}'. Must start with http:// or https://.")
    if offline_mode and not is_loopback_url(clean):
        raise OfflineModeError(
            "Offline Mode is enabled. Non-local cloud endpoints are blocked."
        )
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
        detail = ""
        try:
            raw = exc.read(4096).decode("utf-8", errors="replace").strip()
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    err_obj = parsed.get("error")
                    if isinstance(err_obj, dict) and err_obj.get("message"):
                        detail = str(err_obj["message"])
                    elif parsed.get("message"):
                        detail = str(parsed["message"])
                    else:
                        detail = raw[:240]
        except Exception:
            detail = ""

        if status in (401, 403):
            msg = "Authentication failed (check API key in Settings -> AI Providers)."
        elif status == 404:
            msg = f"Endpoint or model not found at {url}."
        elif status == 429:
            msg = "Provider rate limit or quota exceeded (HTTP 429)."
        else:
            msg = f"Provider returned HTTP {status}."
        if detail:
            msg = f"{msg} {detail}"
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
            with urllib.request.urlopen(req, timeout=max(1.0, float(timeout_seconds))) as resp:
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
            resp = urllib.request.urlopen(req, timeout=max(1.0, float(timeout_seconds)))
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
