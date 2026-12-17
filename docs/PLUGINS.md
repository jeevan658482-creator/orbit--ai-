# Orbit Extensions & Plugin Architecture (Phase 7)

Orbit Extensions (`app/plugins/manager.py`) provides manifest-driven, lazy-loaded plugins inside `plugins/<plugin_id>/manifest.json`.

## Manifest Requirements

Every plugin declares:
- `plugin_id`, `name`, `version`, `developer`, `description`
- `capabilities`, `required_permissions` (`Capability` enum values), `dependencies`
- `min_orbit_version`, `max_orbit_version`
- `execution_mode` (`declarative` or `isolated_subprocess` with relative `worker_entrypoint`) and `tools`

## Security & Isolation

- **No Automatic Execution**: Downloaded or placed third-party Python plugins are discovered lazily from manifests only and remain `approved=False`, `enabled=False` until explicitly reviewed and approved by the user in **Settings -> Memory -> Extensions**.
- **Permission Review**: Users inspect declared `required_permissions` against `PermissionPolicy`; missing permissions block execution fail-closed.
- **Subprocess Isolation & Untrusted Outputs**: `isolated_subprocess` workers execute via `subprocess.run(..., shell=False)` with a stripped environment (zero inherited secrets/credentials) and JSON stdin/stdout, and all plugin responses return wrapped in `UntrustedContent(TrustSource.PLUGIN_OUTPUT)`.
- **Packaged Executable Limitation**: Packaged `Orbit.exe` builds (`getattr(sys, "frozen", False)`) disable `isolated_subprocess` Python worker plugins cleanly at discovery (`compatible = False`), reject enablement (`SecurityBoundaryError`), register zero tools for them, and display a policy note in **Settings -> Memory -> Extensions** because a frozen executable must not execute arbitrary external Python scripts without an isolated Python runtime.
- **Error Isolation**: Invalid manifests or runtime exceptions are captured per plugin (`last_error`) without crashing Orbit.
