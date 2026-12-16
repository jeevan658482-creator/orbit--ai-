"""Risk classification and action preview contracts for sensitive operations."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.core.contracts import Capability


class RiskLevel(str, Enum):
    """Risk tier assigned before authorization and execution."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SensitiveOperationType(str, Enum):
    """Categories requiring strict confirmation and audit scrutiny."""

    DESTRUCTIVE_FILE = "destructive_file"
    EXTERNAL_MESSAGE = "external_message"
    PURCHASE_PAYMENT = "purchase_payment"
    SOFTWARE_INSTALL = "software_install"
    EXTERNAL_PUBLISH = "external_publish"
    SECURITY_SETTING = "security_setting"
    SENSOR_ACCESS = "sensor_access"
    COMMAND_EXECUTION = "command_execution"
    STANDARD = "standard"


EXPLICIT_CONFIRMATION_OPERATIONS: frozenset[SensitiveOperationType] = frozenset(
    {
        SensitiveOperationType.DESTRUCTIVE_FILE,
        SensitiveOperationType.EXTERNAL_MESSAGE,
        SensitiveOperationType.PURCHASE_PAYMENT,
        SensitiveOperationType.SOFTWARE_INSTALL,
        SensitiveOperationType.EXTERNAL_PUBLISH,
        SensitiveOperationType.SECURITY_SETTING,
        SensitiveOperationType.COMMAND_EXECUTION,
    }
)


_CAPABILITY_RISK_MAP: dict[Capability, tuple[RiskLevel, SensitiveOperationType, bool]] = {
    Capability.CLIPBOARD_READ: (RiskLevel.MEDIUM, SensitiveOperationType.STANDARD, True),
    Capability.CLIPBOARD_WRITE: (RiskLevel.MEDIUM, SensitiveOperationType.STANDARD, True),
    Capability.FILES_READ: (RiskLevel.MEDIUM, SensitiveOperationType.STANDARD, True),
    Capability.FILES_WRITE: (RiskLevel.HIGH, SensitiveOperationType.STANDARD, False),
    Capability.FILES_DELETE: (RiskLevel.CRITICAL, SensitiveOperationType.DESTRUCTIVE_FILE, False),
    Capability.SCREEN_CAPTURE: (RiskLevel.HIGH, SensitiveOperationType.SENSOR_ACCESS, True),
    Capability.MICROPHONE: (RiskLevel.HIGH, SensitiveOperationType.SENSOR_ACCESS, True),
    Capability.CAMERA: (RiskLevel.HIGH, SensitiveOperationType.SENSOR_ACCESS, True),
    Capability.MOUSE_CONTROL: (RiskLevel.HIGH, SensitiveOperationType.STANDARD, False),
    Capability.KEYBOARD_CONTROL: (RiskLevel.HIGH, SensitiveOperationType.STANDARD, False),
    Capability.APP_CONTROL: (RiskLevel.HIGH, SensitiveOperationType.STANDARD, False),
    Capability.BROWSER_AUTOMATION: (RiskLevel.HIGH, SensitiveOperationType.STANDARD, False),
    Capability.SHELL_COMMAND: (RiskLevel.CRITICAL, SensitiveOperationType.COMMAND_EXECUTION, False),
    Capability.SYSTEM_SETTINGS: (RiskLevel.CRITICAL, SensitiveOperationType.SECURITY_SETTING, False),
    Capability.NETWORK_REQUEST: (RiskLevel.HIGH, SensitiveOperationType.STANDARD, False),
    Capability.EXTERNAL_INTEGRATIONS: (RiskLevel.HIGH, SensitiveOperationType.EXTERNAL_MESSAGE, False),
    Capability.EXTERNAL_SEND: (RiskLevel.CRITICAL, SensitiveOperationType.EXTERNAL_MESSAGE, False),
    Capability.SOFTWARE_INSTALL: (RiskLevel.CRITICAL, SensitiveOperationType.SOFTWARE_INSTALL, False),
    Capability.PAYMENT_ACTION: (RiskLevel.CRITICAL, SensitiveOperationType.PURCHASE_PAYMENT, False),
}


@dataclass(frozen=True, slots=True)
class ActionPreview:
    """Explicit user-facing summary required before approving any sensitive action."""

    operation: str
    capability: Capability
    target: str
    account: str = "local-user"
    data_summary: str = ""
    destination: str = "local"
    consequences: str = ""
    risk_level: RiskLevel = RiskLevel.CRITICAL
    sensitive_type: SensitiveOperationType = SensitiveOperationType.STANDARD
    requires_explicit_confirmation: bool = True
    reversible: bool = False


def classify_action(
    capability: Capability,
    operation: str,
    target: str,
    *,
    account: str = "local-user",
    data_summary: str = "",
    destination: str = "local",
    consequences: str = "",
    sensitive_override: SensitiveOperationType | None = None,
) -> ActionPreview:
    """Classify capability risk and construct a required ActionPreview."""
    base = _CAPABILITY_RISK_MAP.get(capability)
    if base is None:
        risk_level = RiskLevel.CRITICAL
        sensitive_type = SensitiveOperationType.SECURITY_SETTING
        reversible = False
    else:
        risk_level, sensitive_type, reversible = base

    if sensitive_override is not None:
        sensitive_type = sensitive_override
        if sensitive_override in EXPLICIT_CONFIRMATION_OPERATIONS:
            risk_level = RiskLevel.CRITICAL
            reversible = False

    requires_explicit = (
        risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL}
        or sensitive_type in EXPLICIT_CONFIRMATION_OPERATIONS
    )

    return ActionPreview(
        operation=operation.strip(),
        capability=capability,
        target=target.strip(),
        account=account.strip() or "local-user",
        data_summary=data_summary.strip(),
        destination=destination.strip() or "local",
        consequences=consequences.strip() or "May modify local or external state.",
        risk_level=risk_level,
        sensitive_type=sensitive_type,
        requires_explicit_confirmation=requires_explicit,
        reversible=reversible,
    )
