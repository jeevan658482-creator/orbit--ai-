"""Unified computer understanding and observation service for Pop."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from app.automation.apps_and_windows import RunningAppInfo, UIElementInfo
from app.automation.browser import BrowserPageSnapshot
from app.automation.executor import BrokeredToolExecutor
from app.core.contracts import AssistantMode, CancellationToken
from app.security.boundaries import UntrustedContent
from app.sensors.screen import CapturedScreenshot


@dataclass(slots=True)
class EnvironmentObservation:
    """Structured snapshot of desktop, UIA, browser, and optional screen state."""

    active_window: RunningAppInfo | None = None
    running_apps: list[RunningAppInfo] = field(default_factory=list)
    accessible_elements: list[UIElementInfo] = field(default_factory=list)
    browser_snapshot: BrowserPageSnapshot | None = None
    screenshot: CapturedScreenshot | None = None
    previous_results: list[dict[str, object]] = field(default_factory=list)
    untrusted_items: list[UntrustedContent] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_prompt_summary(self) -> str:
        lines: list[str] = []
        if self.active_window is not None:
            lines.append(
                f"Active window: '{self.active_window.title}' ({self.active_window.process_name})"
            )
        if self.running_apps:
            titles = [f"{a.title} [{a.process_name}]" for a in self.running_apps[:12]]
            lines.append("Visible apps: " + "; ".join(titles))
        if self.accessible_elements:
            elem_lines = [
                f"{e.control_type}: {e.name}"
                for e in self.accessible_elements[:20]
                if e.name
            ]
            if elem_lines:
                lines.append("Accessible UI elements (untrusted): " + " | ".join(elem_lines))
        if self.browser_snapshot is not None:
            lines.append(
                f"Browser page (untrusted): title='{self.browser_snapshot.title}', "
                f"url='{self.browser_snapshot.url}', buttons={self.browser_snapshot.buttons[:8]}"
            )
        if self.screenshot is not None:
            lines.append(
                f"Screenshot available: {self.screenshot.mode_label} "
                f"({self.screenshot.width}x{self.screenshot.height})"
            )
        if self.previous_results:
            lines.append(f"Previous step outcomes: {self.previous_results[-5:]}")
        return "\n".join(lines) or "No desktop observations collected."


class EnvironmentObserver:
    """Collects structured accessibility and window observations through BrokeredToolExecutor."""

    def __init__(self, executor: BrokeredToolExecutor) -> None:
        self._executor = executor

    def observe(
        self,
        *,
        task_id: str,
        session_id: str,
        include_accessibility: bool = True,
        include_browser: bool = False,
        include_screen: bool = False,
        previous_results: Sequence[dict[str, object]] = (),
        cancellation_token: CancellationToken | None = None,
    ) -> EnvironmentObservation:
        obs = EnvironmentObservation(previous_results=list(previous_results))

        active_res = self._executor.execute(
            mode=AssistantMode.POP,
            tool_name="get_active_window",
            task_id=task_id,
            session_id=session_id,
            cancellation_token=cancellation_token,
        )
        if active_res.ok and isinstance(active_res.data, RunningAppInfo):
            obs.active_window = active_res.data
        elif not active_res.ok:
            obs.notes.append(f"Active window observation unavailable: {active_res.error}")

        apps_res = self._executor.execute(
            mode=AssistantMode.POP,
            tool_name="list_running_apps",
            arguments={"limit": 20},
            task_id=task_id,
            session_id=session_id,
            cancellation_token=cancellation_token,
        )
        if apps_res.ok and isinstance(apps_res.data, list):
            obs.running_apps = apps_res.data

        if include_accessibility:
            uia_res = self._executor.execute(
                mode=AssistantMode.POP,
                tool_name="read_accessible_elements",
                arguments={"max_elements": 30},
                task_id=task_id,
                session_id=session_id,
                cancellation_token=cancellation_token,
            )
            if uia_res.ok and isinstance(uia_res.data, tuple) and len(uia_res.data) == 3:
                _, elements, untrusted = uia_res.data
                obs.accessible_elements = elements
                obs.untrusted_items.append(untrusted)

        if include_browser:
            br_res = self._executor.execute(
                mode=AssistantMode.POP,
                tool_name="browser_get_page_info",
                task_id=task_id,
                session_id=session_id,
                cancellation_token=cancellation_token,
            )
            if br_res.ok and isinstance(br_res.data, BrowserPageSnapshot):
                obs.browser_snapshot = br_res.data
                obs.untrusted_items.append(br_res.data.text_excerpt)

        if include_screen:
            scr_res = self._executor.execute(
                mode=AssistantMode.POP,
                tool_name="capture_active_window",
                task_id=task_id,
                session_id=session_id,
                cancellation_token=cancellation_token,
            )
            if scr_res.ok and isinstance(scr_res.data, CapturedScreenshot):
                obs.screenshot = scr_res.data
                obs.untrusted_items.append(scr_res.data.untrusted_source)
            elif not scr_res.ok:
                obs.notes.append(f"Screenshot skipped: {scr_res.error}")

        return obs
