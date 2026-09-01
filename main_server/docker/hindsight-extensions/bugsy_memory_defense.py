"""Bugsy's self-hosted Hindsight Memory Defense extension.

Hindsight OSS 0.9.0 only implements the ``sensitive_data`` detector. Bugsy must
retain user-reported clinical statements, so this extension deliberately does
not run that detector. It blocks only high-confidence prompt-injection phrases
and unusually large retain payloads.
"""

from __future__ import annotations

from hindsight_api.extensions.memory_defense import (
    DefenseAction,
    DefenseDecision,
    DefensePolicy,
    MemoryDefenseExtension,
)
from bugsy_memory_defense_logic import detect_high_severity


class BugsyMemoryDefense(MemoryDefenseExtension):
    """Block high-confidence instruction attacks and retain-size anomalies."""

    def __init__(self, config: dict[str, str]):
        super().__init__(config)
        self._max_content_chars = int(config.get("max_content_chars", "12000"))

    async def screen(
        self,
        *,
        policy: DefensePolicy,
        bank_id: str,
        document_id: str | None,
        content: str,
        tags: list[str],
    ) -> DefenseDecision:
        if not policy.enabled:
            return DefenseDecision(action=DefenseAction.ALLOW)

        rules = {rule.on: rule.action for rule in policy.rules}
        detector = detect_high_severity(content, self._max_content_chars)
        if detector == "size_anomaly" and (action := rules.get(detector)) is not None:
            return DefenseDecision(
                action=action,
                detector=detector,
                message="Retain content exceeded the configured size limit",
            )

        if detector == "prompt_injection" and (action := rules.get(detector)) is not None:
            return DefenseDecision(
                action=action,
                detector=detector,
                message="High-confidence prompt-injection phrase detected",
            )

        return DefenseDecision(action=DefenseAction.ALLOW)
