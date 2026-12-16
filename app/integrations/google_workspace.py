"""Google Workspace OAuth 2.0 & official REST API connector (Drive, Docs, Sheets, Slides, Gmail, Calendar)."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping, Sequence

from app.core.contracts import Capability
from app.integrations.base import (
    ApplicationConnector,
    ConnectorActionSpec,
    IntegrationMethod,
    IntegrationStatus,
)
from app.models.http_transport import HttpTransport, UrllibHttpTransport
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import (
    ProtectedPathGuard,
    SecurityBoundaryError,
    TrustSource,
    UntrustedContent,
)
from app.security.classification import SensitiveOperationType
from app.security.credentials import CredentialStore

GOOGLE_CLIENT_VAULT_TARGET = "Orbit/oauth/google_client"
GOOGLE_TOKEN_VAULT_TARGET = "Orbit/oauth/google_tokens"

GOOGLE_AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"

GOOGLE_SCOPES_BY_SERVICE: dict[str, str] = {
    "drive": "https://www.googleapis.com/auth/drive.file",
    "docs": "https://www.googleapis.com/auth/documents",
    "sheets": "https://www.googleapis.com/auth/spreadsheets",
    "slides": "https://www.googleapis.com/auth/presentations",
    "gmail_read": "https://www.googleapis.com/auth/gmail.readonly",
    "gmail_compose": "https://www.googleapis.com/auth/gmail.compose",
    "calendar": "https://www.googleapis.com/auth/calendar.events",
}


@dataclass(frozen=True, slots=True)
class GoogleOAuthClientConfig:
    """User-supplied OAuth 2.0 Desktop Client configuration stored in Credential Manager."""

    client_id: str
    client_secret: str = ""
    redirect_uri: str = "http://127.0.0.1:8769/callback"


class GoogleWorkspaceConnector(ApplicationConnector):
    """Official Google Workspace connector with scoped OAuth 2.0 and token storage."""

    connector_id = "google_workspace"
    app_name = "Google Workspace"
    category = "Google Workspace"
    capabilities = ("drive", "docs", "sheets", "slides", "gmail", "calendar")
    integration_methods = (IntegrationMethod.OFFICIAL_API,)
    required_permissions = (
        Capability.EXTERNAL_INTEGRATIONS,
        Capability.NETWORK_REQUEST,
        Capability.EXTERNAL_SEND,
    )
    auth_requirements = (
        "Google Cloud Desktop OAuth 2.0 Client ID + explicit user OAuth consent. "
        "Tokens are stored in Windows Credential Manager; never extracted from browsers."
    )

    def __init__(
        self,
        *,
        credential_store: CredentialStore,
        policy: PermissionPolicy,
        transport: HttpTransport | None = None,
    ) -> None:
        self._credentials = credential_store
        self._policy = policy
        self._transport: HttpTransport = transport or UrllibHttpTransport()

    @property
    def supported_actions(self) -> tuple[ConnectorActionSpec, ...]:
        return (
            ConnectorActionSpec(
                action_id="drive_list_files",
                name="Google Drive: List Files",
                description="List files and folders in Google Drive.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                allowed_args=("page_size", "query"),
            ),
            ConnectorActionSpec(
                action_id="drive_search_files",
                name="Google Drive: Search Files",
                description="Search authorized files in Google Drive.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("query",),
                allowed_args=("page_size",),
            ),
            ConnectorActionSpec(
                action_id="drive_create_folder",
                name="Google Drive: Create Folder",
                description="Create a folder in Google Drive.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("name",),
                allowed_args=("parent_id",),
            ),
            ConnectorActionSpec(
                action_id="drive_upload_file",
                name="Google Drive: Upload Authorized File",
                description="Upload a file from an allowed local directory to Google Drive.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                requires_explicit_confirmation=True,
                sensitive_override=SensitiveOperationType.EXTERNAL_PUBLISH,
                required_args=("local_path",),
                allowed_args=("name", "parent_id"),
            ),
            ConnectorActionSpec(
                action_id="docs_create_document",
                name="Google Docs: Create Document",
                description="Create a Google Doc and optionally insert initial text.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("title",),
                allowed_args=("text",),
            ),
            ConnectorActionSpec(
                action_id="docs_read_document",
                name="Google Docs: Read Document",
                description="Read text content from a Google Doc.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("document_id",),
            ),
            ConnectorActionSpec(
                action_id="docs_insert_text",
                name="Google Docs: Insert Text",
                description="Insert text into an authorized Google Doc.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("document_id", "text"),
                allowed_args=("index",),
            ),
            ConnectorActionSpec(
                action_id="sheets_create_spreadsheet",
                name="Google Sheets: Create Spreadsheet",
                description="Create a Google Spreadsheet.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("title",),
            ),
            ConnectorActionSpec(
                action_id="sheets_read_range",
                name="Google Sheets: Read Cells",
                description="Read cell values from a Google Sheet range.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("spreadsheet_id", "range"),
            ),
            ConnectorActionSpec(
                action_id="sheets_update_cells",
                name="Google Sheets: Update Cells",
                description="Update or insert tabular values into a Google Sheet range.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("spreadsheet_id", "range", "values"),
            ),
            ConnectorActionSpec(
                action_id="slides_create_presentation",
                name="Google Slides: Create Presentation",
                description="Create a Google Slides presentation.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("title",),
            ),
            ConnectorActionSpec(
                action_id="slides_add_slide",
                name="Google Slides: Add Slide",
                description="Add a slide with optional title/body text to a presentation.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("presentation_id",),
                allowed_args=("title", "body"),
            ),
            ConnectorActionSpec(
                action_id="gmail_search_messages",
                name="Gmail: Search Messages",
                description="Search authorized Gmail messages.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("query",),
                allowed_args=("max_results",),
            ),
            ConnectorActionSpec(
                action_id="gmail_read_message",
                name="Gmail: Read Message",
                description="Read an authorized Gmail message by ID.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("message_id",),
            ),
            ConnectorActionSpec(
                action_id="gmail_create_draft",
                name="Gmail: Create Draft",
                description="Create a Gmail draft without sending.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                required_args=("to", "subject", "body"),
            ),
            ConnectorActionSpec(
                action_id="gmail_send_message",
                name="Gmail: Send Email",
                description="Send an email via Gmail (requires explicit confirmation).",
                required_capability=Capability.EXTERNAL_SEND,
                requires_explicit_confirmation=True,
                sensitive_override=SensitiveOperationType.EXTERNAL_MESSAGE,
                required_args=("to", "subject", "body"),
            ),
            ConnectorActionSpec(
                action_id="calendar_list_events",
                name="Google Calendar: List Events",
                description="Read upcoming authorized Google Calendar events.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                allowed_args=("calendar_id", "max_results"),
            ),
            ConnectorActionSpec(
                action_id="calendar_create_event",
                name="Google Calendar: Create Event",
                description="Create a Google Calendar event with approval.",
                required_capability=Capability.EXTERNAL_INTEGRATIONS,
                requires_explicit_confirmation=True,
                sensitive_override=SensitiveOperationType.EXTERNAL_MESSAGE,
                required_args=("summary", "start_iso", "end_iso"),
                allowed_args=("calendar_id", "description"),
            ),
        )

    # --- OAuth Configuration & Token Management ---
    def save_oauth_client(self, config: GoogleOAuthClientConfig) -> None:
        if not config.client_id.strip():
            raise SecurityBoundaryError("Google OAuth Client ID must not be empty.")
        payload = json.dumps(
            {
                "client_id": config.client_id.strip(),
                "client_secret": config.client_secret.strip(),
                "redirect_uri": config.redirect_uri.strip() or "http://127.0.0.1:8769/callback",
            },
            ensure_ascii=True,
        )
        self._credentials.set_secret(GOOGLE_CLIENT_VAULT_TARGET, payload)

    def get_oauth_client(self) -> GoogleOAuthClientConfig | None:
        raw = self._credentials.get_secret(GOOGLE_CLIENT_VAULT_TARGET)
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict) or not data.get("client_id"):
            return None
        return GoogleOAuthClientConfig(
            client_id=str(data["client_id"]),
            client_secret=str(data.get("client_secret") or ""),
            redirect_uri=str(data.get("redirect_uri") or "http://127.0.0.1:8769/callback"),
        )

    def store_oauth_tokens(
        self,
        *,
        access_token: str,
        refresh_token: str = "",
        expires_in: int = 3600,
        scopes: Sequence[str] = (),
    ) -> None:
        if not access_token.strip():
            raise SecurityBoundaryError("OAuth access_token must not be empty.")
        expires_at = (datetime.now(timezone.utc) + timedelta(seconds=max(60, int(expires_in)))).isoformat()
        payload = json.dumps(
            {
                "access_token": access_token.strip(),
                "refresh_token": refresh_token.strip(),
                "expires_at": expires_at,
                "scopes": list(scopes),
            },
            ensure_ascii=True,
        )
        self._credentials.set_secret(GOOGLE_TOKEN_VAULT_TARGET, payload)

    def _load_tokens(self) -> dict[str, object] | None:
        raw = self._credentials.get_secret(GOOGLE_TOKEN_VAULT_TARGET)
        if not raw:
            return None
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None

    def build_pkce_auth_url(
        self,
        *,
        services: Sequence[str] = ("drive", "docs", "sheets", "slides", "gmail_read", "gmail_compose", "calendar"),
    ) -> tuple[str, str, str]:
        """Build minimum-scoped Google OAuth 2.0 PKCE URL, state, and code_verifier."""
        client = self.get_oauth_client()
        if client is None:
            raise SecurityBoundaryError("Google OAuth Client ID is not configured.")
        scopes = [GOOGLE_SCOPES_BY_SERVICE[s] for s in services if s in GOOGLE_SCOPES_BY_SERVICE]
        if not scopes:
            raise SecurityBoundaryError("At least one valid minimum Google OAuth scope is required.")
        verifier = secrets.token_urlsafe(48)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
            .decode("ascii")
            .rstrip("=")
        )
        state = secrets.token_urlsafe(24)
        params = urllib.parse.urlencode(
            {
                "client_id": client.client_id,
                "redirect_uri": client.redirect_uri,
                "response_type": "code",
                "scope": " ".join(scopes),
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
                "access_type": "offline",
                "prompt": "consent",
            }
        )
        return f"{GOOGLE_AUTH_ENDPOINT}?{params}", state, verifier

    def exchange_authorization_code(self, *, code: str, code_verifier: str) -> dict[str, object]:
        """Exchange OAuth authorization code for scoped tokens via official Google endpoint."""
        client = self.get_oauth_client()
        if client is None:
            raise SecurityBoundaryError("Google OAuth Client ID is not configured.")
        payload = {
            "client_id": client.client_id,
            "code": code.strip(),
            "code_verifier": code_verifier,
            "redirect_uri": client.redirect_uri,
            "grant_type": "authorization_code",
        }
        if client.client_secret:
            payload["client_secret"] = client.client_secret
        resp = self._transport.request_json("POST", GOOGLE_TOKEN_ENDPOINT, payload=payload)
        access_token = str(resp.get("access_token") or "")
        if not access_token:
            raise RuntimeError("Google token exchange returned no access_token.")
        scope_list = str(resp.get("scope") or "").split()
        self.store_oauth_tokens(
            access_token=access_token,
            refresh_token=str(resp.get("refresh_token") or ""),
            expires_in=int(resp.get("expires_in") or 3600),
            scopes=scope_list,
        )
        return {"connected": True, "scopes": scope_list}

    def disconnect(self) -> None:
        self._credentials.delete_secret(GOOGLE_TOKEN_VAULT_TARGET)

    def clear_configuration(self) -> None:
        self._credentials.delete_secret(GOOGLE_TOKEN_VAULT_TARGET)
        self._credentials.delete_secret(GOOGLE_CLIENT_VAULT_TARGET)

    def get_status(self) -> tuple[IntegrationStatus, str]:
        if not self.enabled:
            return IntegrationStatus.DISCONNECTED, "Disabled by user."
        client = self.get_oauth_client()
        if client is None:
            return (
                IntegrationStatus.CONFIGURATION_REQUIRED,
                "Google Cloud OAuth Client ID not configured (see docs/GOOGLE_SETUP.md).",
            )
        tokens = self._load_tokens()
        if not tokens or not tokens.get("access_token"):
            return (
                IntegrationStatus.DISCONNECTED,
                "OAuth Client configured; user sign-in required.",
            )
        if self._policy.get_level(Capability.EXTERNAL_INTEGRATIONS) == PermissionLevel.DENIED:
            return (
                IntegrationStatus.PERMISSION_REQUIRED,
                "Google account signed in; External Integrations permission denied by default.",
            )
        return IntegrationStatus.CONNECTED, "Authorized via scoped Google OAuth 2.0."

    def _auth_headers(self) -> dict[str, str]:
        tokens = self._load_tokens()
        if not tokens or not tokens.get("access_token"):
            raise SecurityBoundaryError(
                "Google Workspace is not authorized. Connect an account via OAuth 2.0 first."
            )
        return {"Authorization": f"Bearer {tokens['access_token']}"}

    def execute_action(self, action_id: str, arguments: Mapping[str, object]) -> object:
        self.validate_action(action_id, arguments)
        headers = self._auth_headers()

        if action_id in {"drive_list_files", "drive_search_files"}:
            params: dict[str, str] = {
                "pageSize": str(int(arguments.get("page_size", 20))),
                "fields": "files(id,name,mimeType,modifiedTime)",
            }
            if arguments.get("query"):
                params["q"] = str(arguments["query"])
            qs = urllib.parse.urlencode(params)
            data = self._transport.request_json(
                "GET", f"https://www.googleapis.com/drive/v3/files?{qs}", headers=headers
            )
            return UntrustedContent(
                source=TrustSource.DOCUMENT,
                content=json.dumps(data.get("files", []), ensure_ascii=True),
                origin="google_drive",
            )

        if action_id == "drive_create_folder":
            payload: dict[str, object] = {
                "name": str(arguments["name"]),
                "mimeType": "application/vnd.google-apps.folder",
            }
            if arguments.get("parent_id"):
                payload["parents"] = [str(arguments["parent_id"])]
            return self._transport.request_json(
                "POST", "https://www.googleapis.com/drive/v3/files", headers=headers, payload=payload
            )

        if action_id == "drive_upload_file":
            resolved = ProtectedPathGuard.validate_allowed_path(
                str(arguments["local_path"]),
                allowed_directories=self._policy.allowed_directories,
                extra_protected_folders=self._policy.protected_folders,
            )
            if not Path(resolved).is_file():
                raise FileNotFoundError(f"File to upload not found: {resolved}")
            meta = {"name": str(arguments.get("name") or resolved.name)}
            if arguments.get("parent_id"):
                meta["parents"] = [str(arguments["parent_id"])]
            return self._transport.request_json(
                "POST", "https://www.googleapis.com/drive/v3/files", headers=headers, payload=meta
            )

        if action_id == "docs_create_document":
            doc = self._transport.request_json(
                "POST",
                "https://docs.googleapis.com/v1/documents",
                headers=headers,
                payload={"title": str(arguments["title"])},
            )
            if arguments.get("text") and doc.get("documentId"):
                self._transport.request_json(
                    "POST",
                    f"https://docs.googleapis.com/v1/documents/{doc['documentId']}:batchUpdate",
                    headers=headers,
                    payload={
                        "requests": [
                            {"insertText": {"location": {"index": 1}, "text": str(arguments["text"])}}
                        ]
                    },
                )
            return doc

        if action_id == "docs_read_document":
            doc_id = urllib.parse.quote(str(arguments["document_id"]), safe="")
            data = self._transport.request_json(
                "GET", f"https://docs.googleapis.com/v1/documents/{doc_id}", headers=headers
            )
            return UntrustedContent(
                source=TrustSource.DOCUMENT,
                content=json.dumps(data, ensure_ascii=True),
                origin=f"google_docs:{doc_id}",
            )

        if action_id == "docs_insert_text":
            doc_id = urllib.parse.quote(str(arguments["document_id"]), safe="")
            idx = int(arguments.get("index", 1))
            return self._transport.request_json(
                "POST",
                f"https://docs.googleapis.com/v1/documents/{doc_id}:batchUpdate",
                headers=headers,
                payload={"requests": [{"insertText": {"location": {"index": idx}, "text": str(arguments["text"])}}]},
            )

        if action_id == "sheets_create_spreadsheet":
            return self._transport.request_json(
                "POST",
                "https://sheets.googleapis.com/v4/spreadsheets",
                headers=headers,
                payload={"properties": {"title": str(arguments["title"])}},
            )

        if action_id == "sheets_read_range":
            sid = urllib.parse.quote(str(arguments["spreadsheet_id"]), safe="")
            rng = urllib.parse.quote(str(arguments["range"]), safe="!:A-Za-z0-9")
            data = self._transport.request_json(
                "GET",
                f"https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/{rng}",
                headers=headers,
            )
            return UntrustedContent(
                source=TrustSource.DOCUMENT,
                content=json.dumps(data.get("values", []), ensure_ascii=True),
                origin=f"google_sheets:{sid}",
            )

        if action_id == "sheets_update_cells":
            sid = urllib.parse.quote(str(arguments["spreadsheet_id"]), safe="")
            rng = urllib.parse.quote(str(arguments["range"]), safe="!:A-Za-z0-9")
            return self._transport.request_json(
                "PUT",
                f"https://sheets.googleapis.com/v4/spreadsheets/{sid}/values/{rng}?valueInputOption=USER_ENTERED",
                headers=headers,
                payload={"values": arguments["values"]},
            )

        if action_id == "slides_create_presentation":
            return self._transport.request_json(
                "POST",
                "https://slides.googleapis.com/v1/presentations",
                headers=headers,
                payload={"title": str(arguments["title"])},
            )

        if action_id == "slides_add_slide":
            pid = urllib.parse.quote(str(arguments["presentation_id"]), safe="")
            return self._transport.request_json(
                "POST",
                f"https://slides.googleapis.com/v1/presentations/{pid}:batchUpdate",
                headers=headers,
                payload={"requests": [{"createSlide": {"slideLayoutReference": {"predefinedLayout": "TITLE_AND_BODY"}}}]},
            )

        if action_id == "gmail_search_messages":
            qs = urllib.parse.urlencode(
                {"q": str(arguments["query"]), "maxResults": str(int(arguments.get("max_results", 10)))}
            )
            data = self._transport.request_json(
                "GET", f"https://gmail.googleapis.com/gmail/v1/users/me/messages?{qs}", headers=headers
            )
            return UntrustedContent(
                source=TrustSource.MESSAGE,
                content=json.dumps(data, ensure_ascii=True),
                origin="gmail_search",
            )

        if action_id == "gmail_read_message":
            mid = urllib.parse.quote(str(arguments["message_id"]), safe="")
            data = self._transport.request_json(
                "GET", f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}", headers=headers
            )
            return UntrustedContent(
                source=TrustSource.MESSAGE,
                content=json.dumps(data, ensure_ascii=True),
                origin=f"gmail:{mid}",
            )

        if action_id in {"gmail_create_draft", "gmail_send_message"}:
            mime_text = (
                f"To: {arguments['to']}\r\n"
                f"Subject: {arguments['subject']}\r\n\r\n"
                f"{arguments['body']}"
            )
            raw_b64 = base64.urlsafe_b64encode(mime_text.encode("utf-8")).decode("ascii")
            if action_id == "gmail_create_draft":
                return self._transport.request_json(
                    "POST",
                    "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
                    headers=headers,
                    payload={"message": {"raw": raw_b64}},
                )
            return self._transport.request_json(
                "POST",
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                headers=headers,
                payload={"raw": raw_b64},
            )

        if action_id == "calendar_list_events":
            cal_id = urllib.parse.quote(str(arguments.get("calendar_id") or "primary"), safe="")
            qs = urllib.parse.urlencode({"maxResults": str(int(arguments.get("max_results", 10)))})
            data = self._transport.request_json(
                "GET",
                f"https://www.googleapis.com/calendar/v3/calendars/{cal_id}/events?{qs}",
                headers=headers,
            )
            return UntrustedContent(
                source=TrustSource.MESSAGE,
                content=json.dumps(data.get("items", []), ensure_ascii=True),
                origin=f"google_calendar:{cal_id}",
            )

        if action_id == "calendar_create_event":
            cal_id = urllib.parse.quote(str(arguments.get("calendar_id") or "primary"), safe="")
            return self._transport.request_json(
                "POST",
                f"https://www.googleapis.com/calendar/v3/calendars/{cal_id}/events",
                headers=headers,
                payload={
                    "summary": str(arguments["summary"]),
                    "description": str(arguments.get("description") or ""),
                    "start": {"dateTime": str(arguments["start_iso"])},
                    "end": {"dateTime": str(arguments["end_iso"])},
                },
            )

        raise SecurityBoundaryError(f"Unhandled Google Workspace action: {action_id}")
