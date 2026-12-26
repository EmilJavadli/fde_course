"""Classify journals with an LLM, validating and repairing its output."""
import logging
from typing import Protocol

from pydantic import ValidationError

from mje_patterns.practice import (
    JournalClassification,
    build_repair_prompt,
    parse_llm_output,
)

logger = logging.getLogger(__name__)


class LLMClient(Protocol):
    """Anything with a `complete(prompt) -> str` method can be used as the LLM."""

    def complete(self, prompt: str) -> str: ...


class ClassificationFailed(Exception):
    """Raised when no valid classification was obtained within max_attempts."""


def build_prompt(description: str) -> str:
    return (
        "Classify this manual journal entry. Return JSON only with the keys "
        "category, confidence, rationale, automatable.\n\n"
        f"Journal: {description}"
    )


def classify_journal(
    description: str, client: LLMClient, max_attempts: int = 3
) -> JournalClassification:
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")

    prompt = build_prompt(description)
    for attempt in range(1, max_attempts + 1):
        try:
            raw = client.complete(prompt)
        except TimeoutError:
            logger.warning("Attempt %d/%d: LLM call timed out", attempt, max_attempts)
            continue                                    # Retry with the same prompt

        try:
            return parse_llm_output(raw)
        except ValidationError as e:
            logger.warning("Attempt %d/%d: invalid output (%d errors)",
                           attempt, max_attempts, e.error_count())
            prompt = build_prompt(description) + "\n\n" + build_repair_prompt(e)

    raise ClassificationFailed(f"No valid classification after {max_attempts} attempts")