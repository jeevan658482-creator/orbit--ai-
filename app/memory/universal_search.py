"""Permission-aware Universal Search across authorized folders, history, workflows, apps, and connectors."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Sequence

from app.automation.apps_and_windows import InstalledAppInfo, list_installed_applications
from app.core.contracts import Capability
from app.integrations.base import ConnectorRegistry, IntegrationStatus
from app.memory.storage import LocalStorage
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import (
    ProtectedPathGuard,
    SecurityBoundaryError,
    TrustSource,
    UntrustedContent,
)


class SearchSource(str, Enum):
    """Scoped sources searchable inside Orbit Universal Search."""

    AUTHORIZED_FILES = "authorized_files"
    AUTHORIZED_FOLDERS = "authorized_folders"
    CONVERSATIONS = "conversations"
    TASK_HISTORY = "task_history"
    WORKFLOWS = "workflows"
    INSTALLED_APPS = "installed_apps"
    GOOGLE_DRIVE = "google_drive"
    EMAILS = "emails"
    DOCUMENTS = "documents"
    SOURCE_CODE = "source_code"


_DOCUMENT_EXTS: frozenset[str] = frozenset({".docx", ".xlsx", ".pptx", ".pdf", ".md", ".txt", ".csv"})
_CODE_EXTS: frozenset[str] = frozenset({".py", ".js", ".ts", ".html", ".css", ".json", ".toml", ".yaml", ".yml"})


@dataclass(frozen=True, slots=True)
class SearchResultItem:
    """Single previewable search hit."""

    source: SearchSource
    title: str
    preview: str
    location: str
    open_action: str
    connector_id: str | None = None
    untrusted_preview: UntrustedContent | None = None
    score: float = 1.0


class UniversalSearchService:
    """Searches user-authorized local folders and local/connected Orbit resources without disk-wide indexing."""

    def __init__(
        self,
        *,
        storage: LocalStorage,
        policy: PermissionPolicy,
        connector_registry: ConnectorRegistry | None = None,
        installed_apps_supplier=None,
    ) -> None:
        self._storage = storage
        self._policy = policy
        self._connectors = connector_registry
        self._apps_supplier = installed_apps_supplier or list_installed_applications

    def search(
        self,
        query: str,
        *,
        sources: Sequence[SearchSource] | None = None,
        limit: int = 40,
        include_connected_remote: bool = False,
    ) -> list[SearchResultItem]:
        q = query.strip().lower()
        active_sources = set(sources) if sources else set(SearchSource)
        results: list[SearchResultItem] = []

        # 1. Local files / folders / documents / source code (strictly inside allowed_directories)
        file_sources = {
            SearchSource.AUTHORIZED_FILES,
            SearchSource.AUTHORIZED_FOLDERS,
            SearchSource.DOCUMENTS,
            SearchSource.SOURCE_CODE,
        }
        if active_sources & file_sources and self._policy.get_level(Capability.FILES_READ) != PermissionLevel.DENIED:
            results.extend(self._search_authorized_directories(q, active_sources, max_hits=limit))

        # 2. Previous Conversations
        if SearchSource.CONVERSATIONS in active_sources:
            for conv in self._storage.list_conversations(limit=60):
                if not q or q in conv.title.lower():
                    results.append(
                        SearchResultItem(
                            source=SearchSource.CONVERSATIONS,
                            title=conv.title,
                            preview=f"Chat ({conv.provider_id} / {conv.model_id or 'default'}) · {conv.updated_at[:10]}",
                            location=conv.conversation_id,
                            open_action="open_conversation",
                            score=1.2 if q and conv.title.lower().startswith(q) else 0.9,
                        )
                    )

        # 3. Task History
        if SearchSource.TASK_HISTORY in active_sources:
            for run in self._storage.list_task_runs(limit=60):
                if not q or q in run.instruction.lower() or q in run.final_result.lower():
                    results.append(
                        SearchResultItem(
                            source=SearchSource.TASK_HISTORY,
                            title=run.instruction[:70],
                            preview=f"Task [{run.status}] · {run.final_result[:110]}",
                            location=run.task_id,
                            open_action="open_task_run",
                            score=0.95,
                        )
                    )

        # 4. Saved Workflows
        if SearchSource.WORKFLOWS in active_sources:
            rows = self._storage.execute_query(
                "SELECT workflow_id, name, description, approved FROM workflows ORDER BY updated_at DESC LIMIT 60"
            )
            for row in rows:
                name = str(row["name"])
                desc = str(row["description"])
                if not q or q in name.lower() or q in desc.lower():
                    badge = "Approved" if int(row["approved"]) else "Draft/Untrusted"
                    results.append(
                        SearchResultItem(
                            source=SearchSource.WORKFLOWS,
                            title=name,
                            preview=f"Workflow ({badge}) · {desc[:100]}",
                            location=str(row["workflow_id"]),
                            open_action="open_workflow",
                            score=1.05,
                        )
                    )

        # 5. Installed Applications (requires APP_CONTROL policy not denied)
        if SearchSource.INSTALLED_APPS in active_sources and (
            self._policy.get_level(Capability.APP_CONTROL) != PermissionLevel.DENIED
        ):
            apps: list[InstalledAppInfo] = self._apps_supplier()
            for app in apps:
                if not q or q in app.name.lower():
                    results.append(
                        SearchResultItem(
                            source=SearchSource.INSTALLED_APPS,
                            title=app.name,
                            preview=f"Application · {app.target_path}",
                            location=app.target_path,
                            open_action="open_application",
                            score=0.85,
                        )
                    )

        # 6. Connected Google Drive & Gmail (only when explicitly included, permitted & connected)
        if include_connected_remote and self._connectors is not None and (
            self._policy.get_level(Capability.EXTERNAL_INTEGRATIONS) != PermissionLevel.DENIED
        ):
            gw = self._connectors.get("google_workspace")
            if gw is not None and gw.enabled and gw.get_status()[0] == IntegrationStatus.CONNECTED:
                if SearchSource.GOOGLE_DRIVE in active_sources:
                    results.extend(self._search_google_drive(gw, q))
                if SearchSource.EMAILS in active_sources:
                    results.extend(self._search_gmail(gw, q))

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:max(1, int(limit))]

    def _search_authorized_directories(
        self,
        q: str,
        active_sources: set[SearchSource],
        *,
        max_hits: int,
    ) -> list[SearchResultItem]:
        hits: list[SearchResultItem] = []
        visited = 0
        for raw_root in self._policy.allowed_directories:
            try:
                root = ProtectedPathGuard.validate_allowed_path(
                    raw_root,
                    allowed_directories=self._policy.allowed_directories,
                    extra_protected_folders=self._policy.protected_folders,
                )
            except SecurityBoundaryError:
                continue
            if not root.exists() or not root.is_dir():
                continue

            for dirpath, dirnames, filenames in os.walk(root):
                # Prune protected directories cleanly without scanning OS/secrets
                safe_dirs: list[str] = []
                for dname in dirnames:
                    full_dir = Path(dirpath) / dname
                    try:
                        ProtectedPathGuard.validate_path(
                            str(full_dir),
                            extra_protected_folders=self._policy.protected_folders,
                        )
                        safe_dirs.append(dname)
                        visited += 1
                        if SearchSource.AUTHORIZED_FOLDERS in active_sources and (not q or q in dname.lower()):
                            hits.append(
                                SearchResultItem(
                                    source=SearchSource.AUTHORIZED_FOLDERS,
                                    title=dname,
                                    preview=f"Authorized folder · {full_dir}",
                                    location=str(full_dir),
                                    open_action="open_path",
                                    score=1.0,
                                )
                            )
                    except SecurityBoundaryError:
                        continue
                dirnames[:] = safe_dirs

                for fname in filenames:
                    visited += 1
                    if visited > 1500 or len(hits) >= max_hits:
                        return hits
                    full_file = Path(dirpath) / fname
                    try:
                        ProtectedPathGuard.validate_path(
                            str(full_file),
                            extra_protected_folders=self._policy.protected_folders,
                        )
                    except SecurityBoundaryError:
                        continue
                    ext = full_file.suffix.lower()
                    if ext in _CODE_EXTS:
                        src = SearchSource.SOURCE_CODE
                    elif ext in _DOCUMENT_EXTS:
                        src = SearchSource.DOCUMENTS
                    else:
                        src = SearchSource.AUTHORIZED_FILES
                    if src not in active_sources and SearchSource.AUTHORIZED_FILES not in active_sources:
                        continue
                    if not q or q in fname.lower():
                        preview_text = f"{src.value} · {full_file}"
                        hits.append(
                            SearchResultItem(
                                source=src,
                                title=fname,
                                preview=preview_text,
                                location=str(full_file),
                                open_action="open_path",
                                untrusted_preview=UntrustedContent(
                                    source=TrustSource.DOCUMENT,
                                    content=preview_text,
                                    origin=str(full_file),
                                ),
                                score=1.15 if q and fname.lower().startswith(q) else 0.9,
                            )
                        )
        return hits

    def _search_google_drive(self, connector, q: str) -> list[SearchResultItem]:  # noqa: ANN001
        try:
            safe_q = q.replace("\\", "\\\\").replace("'", "\\'")
            args = {"query": f"name contains '{safe_q}'" if safe_q else "", "page_size": 10}
            resp = connector.execute_action("drive_search_files" if q else "drive_list_files", args)
            files = resp.get("files", []) if isinstance(resp, dict) else []
            out: list[SearchResultItem] = []
            for f in files:
                if not isinstance(f, dict):
                    continue
                name = str(f.get("name") or "Drive file")
                fid = str(f.get("id") or "")
                out.append(
                    SearchResultItem(
                        source=SearchSource.GOOGLE_DRIVE,
                        title=name,
                        preview=f"Google Drive ({f.get('mimeType', 'file')})",
                        location=fid,
                        open_action="open_drive_file",
                        connector_id="google_workspace",
                        untrusted_preview=UntrustedContent(
                            source=TrustSource.PLUGIN_OUTPUT,
                            content=name,
                            origin=f"gdrive:{fid}",
                        ),
                        score=0.95,
                    )
                )
            return out
        except Exception:
            return []

    def _search_gmail(self, connector, q: str) -> list[SearchResultItem]:  # noqa: ANN001
        try:
            resp = connector.execute_action("gmail_search_emails", {"query": q or "in:inbox", "max_results": 8})
            msgs = resp.get("messages", []) if isinstance(resp, dict) else []
            out: list[SearchResultItem] = []
            for m in msgs:
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("id") or "")
                out.append(
                    SearchResultItem(
                        source=SearchSource.EMAILS,
                        title=f"Email {mid}",
                        preview="Connected Gmail message match",
                        location=mid,
                        open_action="open_gmail_message",
                        connector_id="google_workspace",
                        untrusted_preview=UntrustedContent(
                            source=TrustSource.MESSAGE,
                            content=mid,
                            origin=f"gmail:{mid}",
                        ),
                        score=0.9,
                    )
                )
            return out
        except Exception:
            return []

    def open_result(self, item: SearchResultItem) -> dict[str, object]:
        """Open a search result safely using the appropriate approved handler."""
        if item.open_action == "open_path":
            if self._policy.get_level(Capability.FILES_READ) == PermissionLevel.DENIED:
                raise SecurityBoundaryError("File Read permission is denied.")
            target = ProtectedPathGuard.validate_allowed_path(
                item.location,
                allowed_directories=self._policy.allowed_directories,
                extra_protected_folders=self._policy.protected_folders,
            )
            if not target.exists():
                raise FileNotFoundError(f"Path not found: {target}")
            if sys.platform == "win32":
                os.startfile(str(target))  # noqa: S606
            return {"status": "opened", "location": str(target)}

        if item.open_action == "open_application":
            if self._policy.get_level(Capability.APP_CONTROL) == PermissionLevel.DENIED:
                raise SecurityBoundaryError("App Control permission is denied.")
            exe = item.location.strip()
            if not exe or not Path(exe).exists():
                raise FileNotFoundError(f"Application path not found: {exe}")
            subprocess.Popen([exe], shell=False)
            return {"status": "launched", "location": exe}

        return {"status": "selected", "action": item.open_action, "location": item.location}
