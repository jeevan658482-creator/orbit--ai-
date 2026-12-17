"""Manifest discovery, version checks, permission review, and isolated execution for Orbit plugins."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from app.automation.registry import ToolRegistry, ToolSpec
from app.core.contracts import AppIdentity, Capability
from app.memory.storage import LocalStorage
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import (
    PromptInjectionGuard,
    SecurityBoundaryError,
    TrustSource,
    UntrustedContent,
)


@dataclass(frozen=True, slots=True)
class PluginToolDeclaration:
    """Single declared tool inside a plugin manifest."""

    tool_name: str
    description: str
    required_args: tuple[str, ...] = ()
    allowed_args: tuple[str, ...] = ()
    required_capability: Capability = Capability.EXTERNAL_INTEGRATIONS


@dataclass(frozen=True, slots=True)
class PluginManifest:
    """Strict metadata contract declared by plugins/<plugin_id>/manifest.json."""

    plugin_id: str
    name: str
    version: str
    developer: str
    description: str
    capabilities: tuple[str, ...]
    required_permissions: tuple[Capability, ...]
    dependencies: tuple[str, ...] = ()
    min_orbit_version: str = "0.1.0"
    max_orbit_version: str = ""
    execution_mode: str = "declarative"  # "declarative" | "isolated_subprocess"
    worker_entrypoint: str = ""
    tools: tuple[PluginToolDeclaration, ...] = ()

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> PluginManifest:
        pid = str(data.get("plugin_id") or "").strip()
        name = str(data.get("name") or "").strip()
        ver = str(data.get("version") or "0.1.0").strip()
        dev = str(data.get("developer") or "Unknown developer").strip()
        if not pid or not name:
            raise SecurityBoundaryError("Plugin manifest requires 'plugin_id' and 'name'.")

        perms: list[Capability] = []
        for raw_p in _str_seq(data.get("required_permissions")):
            try:
                perms.append(Capability(raw_p))
            except ValueError as exc:
                raise SecurityBoundaryError(f"Plugin '{pid}' declares unknown permission '{raw_p}'.") from exc

        tools: list[PluginToolDeclaration] = []
        raw_tools = data.get("tools")
        if isinstance(raw_tools, list):
            for t in raw_tools:
                if not isinstance(t, Mapping):
                    continue
                tname = str(t.get("tool_name") or "").strip()
                if not tname:
                    continue
                cap_raw = str(t.get("required_capability") or Capability.EXTERNAL_INTEGRATIONS.value)
                cap = Capability(cap_raw)
                tools.append(
                    PluginToolDeclaration(
                        tool_name=tname,
                        description=str(t.get("description") or "").strip(),
                        required_args=_str_seq(t.get("required_args")),
                        allowed_args=_str_seq(t.get("allowed_args")),
                        required_capability=cap,
                    )
                )

        return cls(
            plugin_id=pid,
            name=name,
            version=ver,
            developer=dev,
            description=str(data.get("description") or "").strip(),
            capabilities=_str_seq(data.get("capabilities")),
            required_permissions=tuple(perms),
            dependencies=_str_seq(data.get("dependencies")),
            min_orbit_version=str(data.get("min_orbit_version") or "0.1.0").strip(),
            max_orbit_version=str(data.get("max_orbit_version") or "").strip(),
            execution_mode=str(data.get("execution_mode") or "declarative").strip(),
            worker_entrypoint=str(data.get("worker_entrypoint") or "").strip(),
            tools=tuple(tools),
        )


@dataclass(slots=True)
class InstalledPlugin:
    """Runtime plugin record with state, approval, config, and error isolation status."""

    manifest: PluginManifest
    directory: Path
    compatible: bool
    compatibility_note: str
    approved: bool = False
    enabled: bool = False
    trusted: bool = False
    config: dict[str, object] = field(default_factory=dict)
    last_error: str = ""


def _str_seq(val: object) -> tuple[str, ...]:
    if isinstance(val, (list, tuple)):
        return tuple(str(x).strip() for x in val if str(x).strip())
    return ()


def _parse_ver(v: str) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in v.strip().split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts or [0])


def is_version_compatible(
    orbit_version: str,
    *,
    min_version: str = "0.1.0",
    max_version: str = "",
) -> tuple[bool, str]:
    cur = _parse_ver(orbit_version)
    if min_version and cur < _parse_ver(min_version):
        return False, f"Requires Orbit >= {min_version} (current {orbit_version})."
    if max_version and cur > _parse_ver(max_version):
        return False, f"Requires Orbit <= {max_version} (current {orbit_version})."
    return True, "Compatible"


class PluginManager:
    """Lazy-loading, isolated Orbit plugin manager (never auto-executes downloaded Python)."""

    def __init__(
        self,
        *,
        plugins_dir: Path,
        storage: LocalStorage,
        policy: PermissionPolicy,
        identity: AppIdentity,
        declarative_handler: Callable[[str, str, Mapping[str, object]], object] | None = None,
        allow_subprocess_plugins: bool | None = None,
    ) -> None:
        self._plugins_dir = plugins_dir
        self._storage = storage
        self._policy = policy
        self._identity = identity
        self._declarative_handler = declarative_handler
        self._allow_subprocess_plugins = (
            (not bool(getattr(sys, "frozen", False)))
            if allow_subprocess_plugins is None
            else bool(allow_subprocess_plugins)
        )
        self._plugins: dict[str, InstalledPlugin] = {}

    @property
    def allow_subprocess_plugins(self) -> bool:
        return self._allow_subprocess_plugins

    @property
    def plugins_dir(self) -> Path:
        return self._plugins_dir

    def _state_pref_key(self, plugin_id: str) -> str:
        return f"plugin_state:{plugin_id}"

    def discover_plugins(self) -> list[InstalledPlugin]:
        """Scan plugins/*/manifest.json lazily without importing untrusted Python modules."""
        self._plugins.clear()
        if not self._plugins_dir.exists() or not self._plugins_dir.is_dir():
            return []

        for child in sorted(self._plugins_dir.iterdir(), key=lambda p: p.name.lower()):
            if not child.is_dir():
                continue
            manifest_path = child / "manifest.json"
            if not manifest_path.exists():
                continue
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raise SecurityBoundaryError("manifest.json must be a JSON object.")
                manifest = PluginManifest.from_dict(raw)
                compat, note = is_version_compatible(
                    self._identity.version,
                    min_version=manifest.min_orbit_version,
                    max_version=manifest.max_orbit_version,
                )
                if compat and not self._allow_subprocess_plugins and manifest.execution_mode == "isolated_subprocess":
                    compat = False
                    note = "Disabled in packaged Orbit builds (Python worker plugins require source edition)"
                saved = self._storage.get_preference(self._state_pref_key(manifest.plugin_id), {})
                if not isinstance(saved, dict):
                    saved = {}
                approved = bool(saved.get("approved", False))
                enabled = bool(saved.get("enabled", False)) and approved and compat
                cfg = saved.get("config") if isinstance(saved.get("config"), dict) else {}
                self._plugins[manifest.plugin_id] = InstalledPlugin(
                    manifest=manifest,
                    directory=child,
                    compatible=compat,
                    compatibility_note=note,
                    approved=approved,
                    enabled=enabled,
                    trusted=bool(saved.get("trusted", False)),
                    config=dict(cfg),
                )
            except Exception as exc:
                # Isolate malformed plugin manifests cleanly
                err_manifest = PluginManifest(
                    plugin_id=child.name,
                    name=child.name,
                    version="0.0.0",
                    developer="Unknown",
                    description="Invalid plugin manifest",
                    capabilities=(),
                    required_permissions=(),
                )
                self._plugins[child.name] = InstalledPlugin(
                    manifest=err_manifest,
                    directory=child,
                    compatible=False,
                    compatibility_note="Invalid manifest",
                    approved=False,
                    enabled=False,
                    last_error=str(exc),
                )
        return self.list_plugins()

    def list_plugins(self) -> list[InstalledPlugin]:
        return list(self._plugins.values())

    def get(self, plugin_id: str) -> InstalledPlugin | None:
        return self._plugins.get(plugin_id)

    def review_permissions(self, plugin_id: str) -> dict[str, object]:
        plug = self._plugins.get(plugin_id)
        if plug is None:
            raise FileNotFoundError(f"Plugin '{plugin_id}' not found.")
        return {
            "plugin_id": plugin_id,
            "name": plug.manifest.name,
            "version": plug.manifest.version,
            "developer": plug.manifest.developer,
            "execution_mode": plug.manifest.execution_mode,
            "required_permissions": [p.value for p in plug.manifest.required_permissions],
            "current_policy": {
                p.value: self._policy.get_level(p).value for p in plug.manifest.required_permissions
            },
            "compatible": plug.compatible,
            "compatibility_note": plug.compatibility_note,
            "approved": plug.approved,
        }

    def set_plugin_enabled(
        self,
        plugin_id: str,
        *,
        enabled: bool,
        approved: bool | None = None,
    ) -> InstalledPlugin:
        plug = self._plugins.get(plugin_id)
        if plug is None:
            raise FileNotFoundError(f"Plugin '{plugin_id}' not found.")
        if approved is not None:
            plug.approved = bool(approved)
            plug.trusted = bool(approved)
        if enabled:
            if not plug.approved:
                raise SecurityBoundaryError(
                    f"Plugin '{plug.manifest.name}' requires explicit user approval before enabling."
                )
            if not plug.compatible:
                raise SecurityBoundaryError(
                    f"Plugin '{plug.manifest.name}' is incompatible: {plug.compatibility_note}"
                )
        plug.enabled = bool(enabled)
        self._persist_state(plug)
        return plug

    def configure_plugin(self, plugin_id: str, config: Mapping[str, object]) -> InstalledPlugin:
        plug = self._plugins.get(plugin_id)
        if plug is None:
            raise FileNotFoundError(f"Plugin '{plugin_id}' not found.")
        PromptInjectionGuard.validate_action_arguments(config)
        plug.config = dict(config)
        self._persist_state(plug)
        return plug

    def remove_plugin(self, plugin_id: str) -> bool:
        plug = self._plugins.pop(plugin_id, None)
        if plug is None:
            return False
        if plug.directory.exists() and plug.directory.parent.resolve() == self._plugins_dir.resolve():
            shutil.rmtree(plug.directory)
        return True

    def _persist_state(self, plug: InstalledPlugin) -> None:
        self._storage.set_preference(
            self._state_pref_key(plug.manifest.plugin_id),
            {
                "approved": plug.approved,
                "enabled": plug.enabled,
                "trusted": plug.trusted,
                "config": plug.config,
            },
        )

    def _execute_plugin_tool(
        self,
        plugin_id: str,
        tool_name: str,
        arguments: Mapping[str, object],
    ) -> UntrustedContent:
        """Execute an enabled, registered plugin tool after the broker has authorized it."""
        plug = self._plugins.get(plugin_id)
        if plug is None:
            raise SecurityBoundaryError(f"Unknown plugin '{plugin_id}'.")
        if not plug.approved or not plug.enabled:
            raise SecurityBoundaryError(f"Plugin '{plug.manifest.name}' is not approved and enabled.")
        if not plug.compatible:
            raise SecurityBoundaryError(plug.compatibility_note)
        declaration = next(
            (item for item in plug.manifest.tools if item.tool_name == tool_name),
            None,
        )
        if declaration is None:
            raise SecurityBoundaryError(
                f"Tool '{tool_name}' is not declared by plugin '{plug.manifest.name}'."
            )

        PromptInjectionGuard.validate_action_arguments(arguments)
        allowed = set(declaration.required_args) | set(declaration.allowed_args)
        missing = [
            name for name in declaration.required_args
            if name not in arguments or arguments[name] is None
        ]
        if missing:
            raise SecurityBoundaryError(
                f"Plugin tool '{tool_name}' requires argument(s): {', '.join(missing)}."
            )
        unexpected = [str(name) for name in arguments if str(name) not in allowed]
        if unexpected:
            raise SecurityBoundaryError(
                f"Plugin tool '{tool_name}' rejected unexpected argument(s): {', '.join(unexpected)}."
            )
        for perm in plug.manifest.required_permissions:
            level = self._policy.get_level(perm)
            if level == PermissionLevel.DENIED:
                raise SecurityBoundaryError(
                    f"Plugin '{plug.manifest.name}' requires permission '{perm.value}' (currently denied)."
                )
            if perm != declaration.required_capability and level == PermissionLevel.ASK_EVERY_TIME:
                raise SecurityBoundaryError(
                    f"Plugin '{plug.manifest.name}' requires a session grant for secondary "
                    f"permission '{perm.value}'."
                )

        try:
            if plug.manifest.execution_mode == "isolated_subprocess":
                output = self._run_isolated_subprocess(plug, tool_name, arguments)
            else:
                if self._declarative_handler is not None:
                    raw = self._declarative_handler(plugin_id, tool_name, arguments)
                    output = raw if isinstance(raw, str) else json.dumps(raw, default=str)
                else:
                    output = json.dumps({"plugin": plugin_id, "tool": tool_name, "arguments": dict(arguments)})
            plug.last_error = ""
            return UntrustedContent(
                source=TrustSource.PLUGIN_OUTPUT,
                content=output,
                origin=f"plugin:{plugin_id}:{tool_name}",
            )
        except SecurityBoundaryError:
            raise
        except Exception as exc:
            plug.last_error = str(exc)
            raise RuntimeError(f"Isolated plugin '{plugin_id}' failed safely: {exc}") from exc

    def _run_isolated_subprocess(
        self,
        plug: InstalledPlugin,
        tool_name: str,
        arguments: Mapping[str, object],
    ) -> str:
        if not self._allow_subprocess_plugins or getattr(sys, "frozen", False):
            raise SecurityBoundaryError(
                "External Python worker plugins are disabled in packaged Orbit builds."
            )
        rel_entry = plug.manifest.worker_entrypoint.strip()
        if not rel_entry:
            raise SecurityBoundaryError("Plugin subprocess mode requires 'worker_entrypoint'.")
        entry_path = (plug.directory / rel_entry).resolve()
        if entry_path.parent != plug.directory.resolve() and plug.directory.resolve() not in entry_path.parents:
            raise SecurityBoundaryError("Plugin entrypoint escapes plugin directory.")
        if not entry_path.exists():
            raise FileNotFoundError(f"Plugin worker entrypoint missing: {entry_path}")

        safe_env = {"PATH": os.environ.get("PATH", ""), "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
        payload = json.dumps(
            {"tool_name": tool_name, "arguments": dict(arguments), "config": plug.config},
            ensure_ascii=True,
        )
        proc = subprocess.run(
            [sys.executable, str(entry_path)],
            input=payload,
            capture_output=True,
            text=True,
            timeout=15.0,
            shell=False,
            env=safe_env,
            cwd=str(plug.directory),
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"Exit code {proc.returncode}")
        return proc.stdout.strip()

    def register_enabled_tools(self, registry: ToolRegistry) -> int:
        """Register enabled, approved plugin tools into the centralized ToolRegistry."""
        count = 0
        for plug in self._plugins.values():
            if not (plug.enabled and plug.approved and plug.compatible):
                continue
            for decl in plug.manifest.tools:
                reg_name = f"plugin_{plug.manifest.plugin_id}_{decl.tool_name}"

                def _make_handler(p_id=plug.manifest.plugin_id, t_name=decl.tool_name):
                    return lambda args, _t: self._execute_plugin_tool(p_id, t_name, args)

                registry.register(
                    ToolSpec(
                        name=reg_name,
                        capability=decl.required_capability,
                        operation=f"plugin:{plug.manifest.plugin_id}:{decl.tool_name}",
                        description=f"[Plugin:{plug.manifest.name}] {decl.description}",
                        required_args=decl.required_args,
                        allowed_args=decl.allowed_args,
                        default_target=plug.manifest.plugin_id,
                        handler=_make_handler(),
                    )
                )
                count += 1
        return count
