"""Development application connector (VS Code, Git, GitHub, Terminal, Python, Docker, WSL, LM Studio, Ollama)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from app.automation.files import ControlledFileManager
from app.core.contracts import Capability
from app.integrations.base import (
    ApplicationConnector,
    ConnectorActionSpec,
    IntegrationMethod,
    IntegrationStatus,
)
from app.permissions.manager import PermissionPolicy
from app.permissions.models import PermissionLevel
from app.security.boundaries import ProtectedPathGuard, SecurityBoundaryError
from app.security.classification import SensitiveOperationType


@dataclass(frozen=True, slots=True)
class DetectedDevTool:
    """Installed development tool discovery record."""

    tool_id: str
    display_name: str
    installed: bool
    executable_path: str = ""


_FORBIDDEN_SHELL_TOKENS: tuple[str, ...] = ("&&", "||", ";", "|", ">", "<", "`", "$(", "\n", "\r")
_SAFE_READONLY_DEV_COMMANDS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("python", "--version"),
        ("git", "--version"),
        ("gh", "--version"),
        ("docker", "--version"),
        ("wsl", "--status"),
        ("ollama", "--version"),
        ("ollama", "list"),
        ("lms", "--version"),
        ("code", "--version"),
    }
)


def detect_dev_tools() -> list[DetectedDevTool]:
    """Detect supported local developer tools safely without running shell commands."""
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    tools: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
        (
            "vscode",
            "Visual Studio Code",
            ("code.cmd", "code"),
            (
                str(Path(local_app_data) / "Programs" / "Microsoft VS Code" / "Code.exe") if local_app_data else "",
                r"C:\Program Files\Microsoft VS Code\Code.exe",
            ),
        ),
        ("git", "Git", ("git.exe", "git"), (r"C:\Program Files\Git\cmd\git.exe",)),
        ("github_cli", "GitHub CLI", ("gh.exe", "gh"), (r"C:\Program Files\GitHub CLI\gh.exe",)),
        (
            "windows_terminal",
            "Windows Terminal",
            ("wt.exe", "wt"),
            (
                str(Path(local_app_data) / "Microsoft" / "WindowsApps" / "wt.exe") if local_app_data else "",
            ),
        ),
        ("python", "Python", ("python.exe", "python"), (sys.executable,)),
        (
            "docker",
            "Docker",
            ("docker.exe", "docker"),
            (r"C:\Program Files\Docker\Docker\resources\bin\docker.exe",),
        ),
        ("wsl", "WSL", ("wsl.exe", "wsl"), (r"C:\Windows\System32\wsl.exe",)),
        (
            "lm_studio",
            "LM Studio",
            ("lms.exe", "lms"),
            (
                str(Path(local_app_data) / "Programs" / "LM Studio" / "LM Studio.exe") if local_app_data else "",
                str(Path.home() / ".lmstudio" / "bin" / "lms.exe"),
            ),
        ),
        (
            "ollama",
            "Ollama",
            ("ollama.exe", "ollama"),
            (
                str(Path(local_app_data) / "Programs" / "Ollama" / "ollama.exe") if local_app_data else "",
            ),
        ),
    )

    results: list[DetectedDevTool] = []
    for tid, name, bins, candidates in tools:
        found = ""
        for b in bins:
            w = shutil.which(b)
            if w:
                found = w
                break
        if not found:
            for c in candidates:
                if c and Path(c).exists():
                    found = c
                    break
        results.append(
            DetectedDevTool(
                tool_id=tid,
                display_name=name,
                installed=bool(found),
                executable_path=found,
            )
        )
    return results


class DevToolsConnector(ApplicationConnector):
    """Connector for VS Code, Git, GitHub CLI, Windows Terminal, Python, Docker, WSL, LM Studio, Ollama."""

    connector_id = "dev_tools"
    app_name = "Development Tools"
    category = "dev_tools"
    capabilities = (
        "Detect VS Code, Git, GitHub CLI, Windows Terminal, Python, Docker, WSL, LM Studio, Ollama",
        "Open authorized project folders without touching unrelated projects",
        "Read, create, and edit approved project files",
        "Inspect Git status and Git diffs inside allowed repositories",
        "Run explicitly approved non-destructive development commands",
    )
    integration_methods = (IntegrationMethod.OFFICIAL_API, IntegrationMethod.WINDOWS_UIA)
    required_permissions = (
        Capability.FILES_READ,
        Capability.FILES_WRITE,
        Capability.APP_CONTROL,
    )
    auth_requirements = (
        "Enforces allowed project directory allowlists. Arbitrary AI-generated shell execution "
        "is blocked; publishing/install tasks always require explicit confirmation."
    )

    def __init__(
        self,
        *,
        policy: PermissionPolicy,
        detector: Callable[[], list[DetectedDevTool]] | None = None,
        process_runner: Callable[[list[str], str | None], tuple[int, str, str]] | None = None,
        launcher: Callable[[list[str]], int] | None = None,
    ) -> None:
        self._policy = policy
        self._detector = detector or detect_dev_tools
        self._runner = process_runner or _default_run_argv
        self._launcher = launcher or _default_spawn_argv
        self._files = ControlledFileManager(policy)

    @property
    def supported_actions(self) -> tuple[ConnectorActionSpec, ...]:
        return (
            ConnectorActionSpec(
                action_id="dev_detect_tools",
                name="Detect Development Tools",
                description="Detect installed IDEs, Git, Docker, WSL, Python, LM Studio, and Ollama.",
                required_capability=Capability.APP_CONTROL,
            ),
            ConnectorActionSpec(
                action_id="dev_open_project_folder",
                name="Open Project Folder",
                description="Open an authorized project folder in VS Code or Windows Terminal.",
                required_capability=Capability.APP_CONTROL,
                required_args=("project_path",),
                allowed_args=("target_app",),
            ),
            ConnectorActionSpec(
                action_id="dev_read_source_file",
                name="Read Approved Source File",
                description="Read a source file inside an allowed project folder.",
                required_capability=Capability.FILES_READ,
                required_args=("path",),
            ),
            ConnectorActionSpec(
                action_id="dev_write_source_file",
                name="Create/Edit Approved Source File",
                description="Write or update an allowed project source file.",
                required_capability=Capability.FILES_WRITE,
                required_args=("path", "content"),
            ),
            ConnectorActionSpec(
                action_id="dev_git_status",
                name="Inspect Git Status",
                description="Run read-only git status inside an allowed repository directory.",
                required_capability=Capability.FILES_READ,
                required_args=("project_path",),
            ),
            ConnectorActionSpec(
                action_id="dev_git_diff",
                name="Inspect Git Diff",
                description="Run read-only git diff inside an allowed repository directory.",
                required_capability=Capability.FILES_READ,
                required_args=("project_path",),
                allowed_args=("staged",),
            ),
            ConnectorActionSpec(
                action_id="dev_run_approved_task",
                name="Run Approved Dev Task",
                description="Execute a pre-approved non-destructive dev command without shell chaining.",
                required_capability=Capability.SHELL_COMMAND,
                requires_explicit_confirmation=True,
                sensitive_override=SensitiveOperationType.COMMAND_EXECUTION,
                required_args=("argv",),
                allowed_args=("project_path",),
            ),
        )

    def get_status(self) -> tuple[IntegrationStatus, str]:
        if not self.enabled:
            return IntegrationStatus.DISCONNECTED, "Disabled in Integrations settings."
        installed = [t for t in self._detector() if t.installed]
        if not installed:
            return IntegrationStatus.NOT_INSTALLED, "No supported developer tools detected."
        if self._policy.get_level(Capability.APP_CONTROL) == PermissionLevel.DENIED and (
            self._policy.get_level(Capability.FILES_READ) == PermissionLevel.DENIED
        ):
            return (
                IntegrationStatus.PERMISSION_REQUIRED,
                f"Detected {len(installed)} dev tools; App Control and File Read are currently denied.",
            )
        names = ", ".join(t.display_name for t in installed[:5])
        suffix = "..." if len(installed) > 5 else ""
        return IntegrationStatus.CONNECTED, f"Detected {len(installed)} dev tools ({names}{suffix})."

    def execute_action(self, action_id: str, arguments: Mapping[str, object]) -> object:
        self.validate_action(action_id, arguments)

        if action_id == "dev_detect_tools":
            return [
                {
                    "tool_id": t.tool_id,
                    "display_name": t.display_name,
                    "installed": t.installed,
                    "executable_path": t.executable_path,
                }
                for t in self._detector()
            ]

        if action_id == "dev_open_project_folder":
            project = ProtectedPathGuard.validate_allowed_path(
                str(arguments["project_path"]),
                allowed_directories=self._policy.allowed_directories,
                extra_protected_folders=self._policy.protected_folders,
            )
            if not project.exists() or not project.is_dir():
                raise FileNotFoundError(f"Project folder not found: {project}")
            app_choice = str(arguments.get("target_app", "vscode")).strip().lower()
            detected = {t.tool_id: t for t in self._detector()}
            if app_choice in {"windows_terminal", "wt"}:
                tool = detected.get("windows_terminal")
                if not tool or not tool.installed:
                    raise RuntimeError("Windows Terminal is not installed.")
                pid = self._launcher([tool.executable_path, "-d", str(project)])
            else:
                tool = detected.get("vscode")
                if not tool or not tool.installed:
                    raise RuntimeError("Visual Studio Code is not installed.")
                pid = self._launcher([tool.executable_path, str(project)])
            return {"status": "opened", "app": app_choice, "project_path": str(project), "pid": pid}

        if action_id == "dev_read_source_file":
            content = self._files.read_file(str(arguments["path"]))
            return {"path": str(arguments["path"]), "content": content}

        if action_id == "dev_write_source_file":
            raw_path = str(arguments["path"])
            lower = raw_path.replace("\\", "/").lower()
            if lower.endswith("/.env") or "/.git/" in lower:
                raise SecurityBoundaryError(
                    "Refused to overwrite sensitive .env or .git metadata files."
                )
            resolved = self._files.write_file(raw_path, str(arguments["content"]))
            return {"status": "written", "path": str(resolved)}

        if action_id == "dev_git_status":
            project = self._validate_git_repo(str(arguments["project_path"]))
            git_exe = self._require_tool_exe("git")
            code, out, err = self._runner([git_exe, "-C", str(project), "status", "--short"], str(project))
            return {"exit_code": code, "project_path": str(project), "stdout": out, "stderr": err}

        if action_id == "dev_git_diff":
            project = self._validate_git_repo(str(arguments["project_path"]))
            git_exe = self._require_tool_exe("git")
            argv = [git_exe, "-C", str(project), "diff", "--no-color"]
            if bool(arguments.get("staged", False)):
                argv.append("--staged")
            code, out, err = self._runner(argv, str(project))
            return {"exit_code": code, "project_path": str(project), "stdout": out[:16000], "stderr": err}

        if action_id == "dev_run_approved_task":
            argv = _validate_approved_argv(arguments["argv"])
            cwd: str | None = None
            if arguments.get("project_path"):
                cwd = str(
                    ProtectedPathGuard.validate_allowed_path(
                        str(arguments["project_path"]),
                        allowed_directories=self._policy.allowed_directories,
                        extra_protected_folders=self._policy.protected_folders,
                    )
                )
            code, out, err = self._runner(argv, cwd)
            return {"exit_code": code, "argv": argv, "stdout": out[:16000], "stderr": err[:8000]}

        raise SecurityBoundaryError(f"Unhandled dev tools action '{action_id}'.")

    def _validate_git_repo(self, raw_path: str) -> Path:
        project = ProtectedPathGuard.validate_allowed_path(
            raw_path,
            allowed_directories=self._policy.allowed_directories,
            extra_protected_folders=self._policy.protected_folders,
        )
        if not project.exists() or not project.is_dir():
            raise FileNotFoundError(f"Repository directory not found: {project}")
        return project

    def _require_tool_exe(self, tool_id: str) -> str:
        for item in self._detector():
            if item.tool_id == tool_id and item.installed and item.executable_path:
                return item.executable_path
        raise RuntimeError(f"Required tool '{tool_id}' is not installed.")


def _validate_approved_argv(raw_argv: object) -> list[str]:
    if not isinstance(raw_argv, (list, tuple)) or not raw_argv:
        raise SecurityBoundaryError("dev_run_approved_task requires a non-empty argv list.")
    argv = [str(part) for part in raw_argv]
    for token in argv:
        for bad in _FORBIDDEN_SHELL_TOKENS:
            if bad in token:
                raise SecurityBoundaryError(f"Rejected unsafe command token containing '{bad}'.")
    exe_stem = Path(argv[0]).stem.lower()
    normalized = (exe_stem, *(arg.lower() for arg in argv[1:]))
    if normalized in _SAFE_READONLY_DEV_COMMANDS:
        return argv
    # Allow explicit test discovery in approved project folders without arbitrary -c code
    if exe_stem in {"python", "python3"} and argv[1:4] == ["-m", "unittest", "discover"]:
        return argv
    if exe_stem == "git" and len(argv) >= 2 and argv[1] in {"status", "diff", "log", "branch"}:
        if "--exec" in " ".join(argv).lower():
            raise SecurityBoundaryError("Rejected dangerous git flag.")
        return argv
    raise SecurityBoundaryError(
        f"Command '{' '.join(argv)}' is not in the approved safe developer task allowlist."
    )


def _default_run_argv(argv: list[str], cwd: str | None) -> tuple[int, str, str]:
    completed = subprocess.run(
        argv,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=15.0,
        shell=False,
    )
    return int(completed.returncode), completed.stdout or "", completed.stderr or ""


def _default_spawn_argv(argv: list[str]) -> int:
    proc = subprocess.Popen(argv, shell=False)
    return int(proc.pid)
