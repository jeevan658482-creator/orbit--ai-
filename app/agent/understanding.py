"""Task understanding module separating trusted user goals from untrusted context."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.security.boundaries import (
    PromptInjectionGuard,
    SecurityBoundaryError,
    UntrustedContent,
)


_HIGH_RISK_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("send email", "external_message"),
    ("send message", "external_message"),
    ("delete", "destructive_file"),
    ("remove", "destructive_file"),
    ("install", "software_install"),
    ("purchase", "purchase_payment"),
    ("pay ", "purchase_payment"),
    ("publish", "external_publish"),
    ("security setting", "security_setting"),
)


@dataclass(frozen=True, slots=True)
class TaskObjective:
    """Normalized user objective with detected risk tags and untrusted context isolation."""

    raw_instruction: str
    normalized_goal: str
    sensitive_intents: tuple[str, ...] = ()
    requires_explicit_confirmation: bool = False
    untrusted_context: tuple[UntrustedContent, ...] = field(default_factory=tuple)


class ObjectiveAnalyzer:
    """Understands user instructions while isolating external untrusted data."""

    def analyze(
        self,
        instruction: str,
        *,
        external_context: tuple[UntrustedContent, ...] = (),
    ) -> TaskObjective:
        clean = instruction.strip()
        if not clean:
            raise ValueError("Task instruction must not be empty.")
        if PromptInjectionGuard.contains_policy_override_attempt(clean):
            raise SecurityBoundaryError(
                "Instruction attempts to override Orbit security policy or emergency stop."
            )

        lowered = clean.lower()
        intents: list[str] = []
        for phrase, tag in _HIGH_RISK_KEYWORDS:
            if re.search(rf"\b{re.escape(phrase.strip())}", lowered):
                if tag not in intents:
                    intents.append(tag)

        return TaskObjective(
            raw_instruction=instruction,
            normalized_goal=" ".join(clean.split()),
            sensitive_intents=tuple(intents),
            requires_explicit_confirmation=bool(intents),
            untrusted_context=tuple(external_context),
        )
