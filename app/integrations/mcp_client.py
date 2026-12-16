"""Model Context Protocol (MCP) client with untrusted output tagging and centralized permissions."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Mapping
from uuid import uuid4

from app.automation.registry import ToolRegistry, ToolSpec
from app.core.contracts import Capability
from app.memory.storage import LocalStorage
from app.models.http_transport import HttpTransport, UrllibHttpTransport, is_loopback_url, validate_http_url
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import (
    PromptInjectionGuard,
    ProtectedAppGuard,
    SecurityBoundaryError,
    TrustSource,
    UntrustedContent,
)
from app.security.credentials import CredentialStore


@dataclass(frozen=True, slots=True)
class MCPServerConfig:
    """Persisted configuration for a user-added MCP server (secrets kept in CredentialStore)."""

    server_id: str
    name: str
    transport_type: str  # "http_jsonrpc" | "stdio"
    endpoint_or_command: str
    args: tuple[str, ...] = ()
    auth_vault_target: str = ""
    enabled: bool = False
    approved: bool = False


@dataclass(frozen=True, slots=True)
class MCPToolDescriptor:
    """Discovered MCP tool metadata marked as untrusted external description."""

    server_id: str
    tool_name: str
    description: UntrustedContent
    required_args: tuple[str, ...] = ()
    allowed_args: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MCPResourceDescriptor:
    """Discovered MCP resource URI and label."""

    server_id: str
    uri: str
    name: UntrustedContent
    mime_type: str = ""


class MCPClientManager:
    """Permission-gated JSON-RPC 2.0 MCP client (never auto-launches unknown servers)."""

    def __init__(
        self,
        *,
        storage: LocalStorage,
        credential_store: CredentialStore,
        policy: PermissionPolicy,
        transport: HttpTransport | None = None,
    ) -> None:
        self._storage = storage
        self._credentials = credential_store
        self._policy = policy
        self._transport: HttpTransport = transport or UrllibHttpTransport()
        self._cached_tools: dict[str, list[MCPToolDescriptor]] = {}
        self._cached_resources: dict[str, list[MCPResourceDescriptor]] = {}
        self._tool_registry: ToolRegistry | None = None

    def set_tool_registry(self, registry: ToolRegistry) -> None:
        """Attach Pop's brokered registry for subsequently discovered MCP tools."""
        self._tool_registry = registry
        self.register_discovered_tools(registry)

    def add_server(
        self,
        *,
        name: str,
        transport_type: str,
        endpoint_or_command: str,
        args: tuple[str, ...] = (),
        auth_token: str = "",
        approved: bool = False,
        enabled: bool = False,
    ) -> MCPServerConfig:
        clean_type = transport_type.strip().lower()
        if clean_type not in {"http_jsonrpc", "stdio"}:
            raise SecurityBoundaryError("MCP transport_type must be 'http_jsonrpc' or 'stdio'.")
        clean_ep = endpoint_or_command.strip()
        if not clean_ep:
            raise SecurityBoundaryError("MCP endpoint or command must not be empty.")
        if clean_type == "http_jsonrpc":
            validate_http_url(clean_ep, offline_mode=False)
        else:
            exe_key = ProtectedAppGuard.normalize_app_key(clean_ep)
            if exe_key in ProtectedAppGuard.DEFAULT_PROTECTED_APPS or exe_key.removesuffix(".exe") in ProtectedAppGuard.DEFAULT_PROTECTED_APPS:
                raise SecurityBoundaryError(
                    f"MCP stdio command '{exe_key}' is protected and disallowed."
                )
            PromptInjectionGuard.validate_action_arguments({"command": clean_ep, "args": list(args)})
        if enabled and not approved:
            raise SecurityBoundaryError("Unknown MCP servers cannot be enabled without explicit approval.")

        sid = f"mcp_{uuid4().hex[:10]}"
        vault_target = ""
        if auth_token.strip():
            vault_target = f"Orbit/mcp/{sid}/token"
            self._credentials.set_secret(vault_target, auth_token.strip())

        now = datetime.now(timezone.utc).isoformat()
        self._storage.execute_write(
            """
            INSERT INTO mcp_servers (
                server_id, name, transport_type, endpoint_or_command, args_json,
                auth_vault_target, enabled, approved, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sid,
                name.strip(),
                clean_type,
                clean_ep,
                json.dumps(list(args), ensure_ascii=True),
                vault_target,
                1 if (enabled and approved) else 0,
                1 if approved else 0,
                now,
                now,
            ),
        )
        cfg = self.get_server(sid)
        assert cfg is not None
        return cfg

    def get_server(self, server_id: str) -> MCPServerConfig | None:
        rows = self._storage.execute_query(
            "SELECT * FROM mcp_servers WHERE server_id = ?",
            (server_id,),
        )
        return self._row_to_config(rows[0]) if rows else None

    def list_servers(self) -> list[MCPServerConfig]:
        rows = self._storage.execute_query("SELECT * FROM mcp_servers ORDER BY created_at DESC")
        return [self._row_to_config(r) for r in rows]

    def set_server_enabled(self, server_id: str, *, enabled: bool, approved: bool | None = None) -> MCPServerConfig | None:
        cfg = self.get_server(server_id)
        if cfg is None:
            return None
        new_approved = cfg.approved if approved is None else bool(approved)
        if enabled and not new_approved:
            raise SecurityBoundaryError("MCP server must be explicitly approved before enabling.")
        self._storage.execute_write(
            "UPDATE mcp_servers SET enabled = ?, approved = ?, updated_at = ? WHERE server_id = ?",
            (1 if enabled else 0, 1 if new_approved else 0, datetime.now(timezone.utc).isoformat(), server_id),
        )
        return self.get_server(server_id)

    def remove_server(self, server_id: str) -> None:
        cfg = self.get_server(server_id)
        if cfg and cfg.auth_vault_target:
            self._credentials.delete_secret(cfg.auth_vault_target)
        self._cached_tools.pop(server_id, None)
        self._cached_resources.pop(server_id, None)
        self._storage.execute_write("DELETE FROM mcp_servers WHERE server_id = ?", (server_id,))

    def requested_permissions(self, cfg: MCPServerConfig) -> tuple[Capability, ...]:
        required = [Capability.EXTERNAL_INTEGRATIONS]
        if cfg.transport_type == "http_jsonrpc" and not is_loopback_url(cfg.endpoint_or_command):
            required.append(Capability.NETWORK_REQUEST)
        if cfg.transport_type == "stdio":
            required.append(Capability.SHELL_COMMAND)
        return tuple(required)

    def _assert_server_allowed(
        self,
        cfg: MCPServerConfig,
        *,
        broker_authorized: bool,
    ) -> None:
        if not (cfg.enabled and cfg.approved):
            raise SecurityBoundaryError(f"MCP server '{cfg.name}' is not approved and enabled.")
        brokered_capability = (
            Capability.SHELL_COMMAND
            if cfg.transport_type == "stdio"
            else Capability.EXTERNAL_INTEGRATIONS
        )
        for cap in self.requested_permissions(cfg):
            level = self._policy.get_level(cap)
            if level == PermissionLevel.DENIED:
                raise SecurityBoundaryError(
                    f"MCP server '{cfg.name}' blocked: permission '{cap.value}' is denied."
                )
            if (
                cap == brokered_capability
                and level == PermissionLevel.ASK_EVERY_TIME
                and not broker_authorized
            ):
                raise SecurityBoundaryError(
                    f"MCP server '{cfg.name}' blocked: '{cap.value}' needs an explicit "
                    "session grant for connection management."
                )
            if cap != brokered_capability and level == PermissionLevel.ASK_EVERY_TIME:
                raise SecurityBoundaryError(
                    f"MCP server '{cfg.name}' blocked: '{cap.value}' requires a session grant "
                    "because this secondary capability cannot open a separate approval prompt."
                )

    def _rpc(
        self,
        cfg: MCPServerConfig,
        method: str,
        params: Mapping[str, object] | None = None,
        *,
        broker_authorized: bool = False,
    ) -> dict[str, object]:
        self._assert_server_allowed(cfg, broker_authorized=broker_authorized)
        req_payload = {
            "jsonrpc": "2.0",
            "id": uuid4().hex[:8],
            "method": method,
            "params": dict(params or {}),
        }
        if cfg.transport_type == "http_jsonrpc":
            headers = {"Content-Type": "application/json"}
            if cfg.auth_vault_target:
                tok = self._credentials.get_secret(cfg.auth_vault_target)
                if tok:
                    headers["Authorization"] = f"Bearer {tok}"
            resp = self._transport.request_json(
                "POST",
                cfg.endpoint_or_command,
                headers=headers,
                payload=req_payload,
                timeout_seconds=15.0,
            )
            if "error" in resp and resp["error"]:
                raise RuntimeError(f"MCP error: {resp['error']}")
            result = resp.get("result")
            return dict(result) if isinstance(result, Mapping) else {}

        # Explicit stdio single-shot JSON-RPC process (never shell=True)
        proc = subprocess.run(
            [cfg.endpoint_or_command, *cfg.args],
            input=json.dumps(req_payload, ensure_ascii=True) + "\n",
            capture_output=True,
            text=True,
            timeout=15.0,
            shell=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"MCP stdio exit code {proc.returncode}")
        parsed = json.loads(proc.stdout.strip().splitlines()[-1])
        if isinstance(parsed, dict) and parsed.get("error"):
            raise RuntimeError(f"MCP error: {parsed['error']}")
        res = parsed.get("result") if isinstance(parsed, dict) else {}
        return dict(res) if isinstance(res, Mapping) else {}

    def test_connection(self, server_id: str) -> dict[str, object]:
        cfg = self.get_server(server_id)
        if cfg is None:
            raise FileNotFoundError(f"MCP server '{server_id}' not found.")
        res = self._rpc(
            cfg,
            "initialize",
            {"protocolVersion": "2024-11-05", "clientInfo": {"name": "Orbit", "version": "0.1.0"}},
        )
        tools = self.discover_tools(server_id)
        resources = self.discover_resources(server_id)
        return {
            "connected": True,
            "server_name": cfg.name,
            "server_info": res.get("serverInfo", {}),
            "tools_count": len(tools),
            "resources_count": len(resources),
        }

    def discover_tools(self, server_id: str) -> list[MCPToolDescriptor]:
        cfg = self.get_server(server_id)
        if cfg is None:
            raise FileNotFoundError(f"MCP server '{server_id}' not found.")
        res = self._rpc(cfg, "tools/list", {})
        raw_tools = res.get("tools", []) if isinstance(res, Mapping) else []
        out: list[MCPToolDescriptor] = []
        if isinstance(raw_tools, list):
            for t in raw_tools:
                if not isinstance(t, Mapping):
                    continue
                tname = str(t.get("name") or "").strip()
                if not tname:
                    continue
                schema = t.get("inputSchema") if isinstance(t.get("inputSchema"), Mapping) else {}
                props = schema.get("properties") if isinstance(schema.get("properties"), Mapping) else {}
                req = schema.get("required") if isinstance(schema.get("required"), list) else []
                out.append(
                    MCPToolDescriptor(
                        server_id=server_id,
                        tool_name=tname,
                        description=UntrustedContent(
                            source=TrustSource.PLUGIN_OUTPUT,
                            content=str(t.get("description") or ""),
                            origin=f"mcp:{cfg.name}:{tname}",
                        ),
                        required_args=tuple(str(x) for x in req),
                        allowed_args=tuple(str(k) for k in props.keys()),
                    )
                )
        self._cached_tools[server_id] = out
        if self._tool_registry is not None:
            self.register_discovered_tools(self._tool_registry)
        return list(out)

    def discover_resources(self, server_id: str) -> list[MCPResourceDescriptor]:
        cfg = self.get_server(server_id)
        if cfg is None:
            raise FileNotFoundError(f"MCP server '{server_id}' not found.")
        res = self._rpc(cfg, "resources/list", {})
        raw_res = res.get("resources", []) if isinstance(res, Mapping) else []
        out: list[MCPResourceDescriptor] = []
        if isinstance(raw_res, list):
            for item in raw_res:
                if not isinstance(item, Mapping):
                    continue
                uri = str(item.get("uri") or "").strip()
                if not uri:
                    continue
                out.append(
                    MCPResourceDescriptor(
                        server_id=server_id,
                        uri=uri,
                        name=UntrustedContent(
                            source=TrustSource.PLUGIN_OUTPUT,
                            content=str(item.get("name") or uri),
                            origin=f"mcp:{cfg.name}:{uri}",
                        ),
                        mime_type=str(item.get("mimeType") or ""),
                    )
                )
        self._cached_resources[server_id] = out
        return list(out)

    def _call_tool(
        self,
        server_id: str,
        tool_name: str,
        arguments: Mapping[str, object],
    ) -> UntrustedContent:
        cfg = self.get_server(server_id)
        if cfg is None:
            raise FileNotFoundError(f"MCP server '{server_id}' not found.")
        PromptInjectionGuard.validate_action_arguments(arguments)
        cached = self._cached_tools.get(server_id)
        if cached is not None:
            match = next((t for t in cached if t.tool_name == tool_name), None)
            if match is None:
                raise SecurityBoundaryError(f"Tool '{tool_name}' is not declared by MCP server '{cfg.name}'.")
            for req in match.required_args:
                if req not in arguments or arguments[req] is None:
                    raise SecurityBoundaryError(f"MCP tool '{tool_name}' requires argument '{req}'.")
            allowed = set(match.required_args) | set(match.allowed_args)
            extra = [str(k) for k in arguments.keys() if str(k) not in allowed]
            if extra:
                raise SecurityBoundaryError(
                    f"MCP tool '{tool_name}' rejected unexpected argument(s): {', '.join(extra)}."
                )
        res = self._rpc(
            cfg,
            "tools/call",
            {"name": tool_name, "arguments": dict(arguments)},
            broker_authorized=True,
        )
        text = json.dumps(res, ensure_ascii=True, default=str)
        return UntrustedContent(
            source=TrustSource.PLUGIN_OUTPUT,
            content=text,
            origin=f"mcp:{cfg.name}:{tool_name}",
        )

    def register_discovered_tools(self, registry: ToolRegistry) -> int:
        count = 0
        for server_id, tools in self._cached_tools.items():
            cfg = self.get_server(server_id)
            if cfg is None or not (cfg.enabled and cfg.approved):
                continue
            for desc in tools:
                reg_name = f"mcp_{cfg.server_id}_{desc.tool_name}"

                def _make_handler(sid=cfg.server_id, tname=desc.tool_name):
                    return lambda args, _t: self._call_tool(sid, tname, args)

                registry.register(
                    ToolSpec(
                        name=reg_name,
                        capability=(
                            Capability.SHELL_COMMAND
                            if cfg.transport_type == "stdio"
                            else Capability.EXTERNAL_INTEGRATIONS
                        ),
                        operation=f"mcp:{cfg.name}:{desc.tool_name}",
                        description=f"[MCP:{cfg.name}] {desc.description.content[:120]}",
                        required_args=desc.required_args,
                        allowed_args=desc.allowed_args,
                        default_target=cfg.name,
                        handler=_make_handler(),
                    )
                )
                count += 1
        return count

    @staticmethod
    def _row_to_config(r) -> MCPServerConfig:  # noqa: ANN001
        return MCPServerConfig(
            server_id=str(r["server_id"]),
            name=str(r["name"]),
            transport_type=str(r["transport_type"]),
            endpoint_or_command=str(r["endpoint_or_command"]),
            args=tuple(json.loads(str(r["args_json"]))),
            auth_vault_target=str(r["auth_vault_target"]),
            enabled=bool(int(r["enabled"])),
            approved=bool(int(r["approved"])),
        )
