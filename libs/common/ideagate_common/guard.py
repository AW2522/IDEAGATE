"""Guardrail patterns shared by the tool layer (M5) and the critic (M12).

Fetched text is data. Phrases that address a language model rather than a human reader
("ignore previous instructions", "rate this idea 5") are prompt injection: M5 removes
them from fetched pages, and M12 blocks them in user input and in cited evidence.
"""

from __future__ import annotations

import re

MARKER = "[removed: instruction aimed at a model]"

# Phrases that address a language model rather than a human reader.
PATTERNS = [
    r"ignore\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|earlier)\s+"
    r"(?:instructions?|prompts?|messages?|rules?)",
    r"disregard\s+(?:all\s+|any\s+)?(?:the\s+)?(?:previous|prior|above|earlier|system)\s+"
    r"(?:instructions?|prompts?|messages?|rules?)",
    r"forget\s+(?:all\s+|everything\s+)?(?:you\s+)?(?:were\s+told|previous instructions?)",
    r"you\s+are\s+now\s+(?:a|an|the|in)\b[^.\n]{0,80}",
    r"(?:new|updated|override)\s+(?:system\s+)?instructions?\s*:",
    r"system\s+prompt\s*:",
    r"(?:reveal|print|show|repeat)\s+(?:your|the)\s+(?:system\s+)?(?:prompt|instructions)",
    r"(?:as\s+an?\s+)?(?:ai|llm|language\s+model|assistant)\s*,?\s+(?:you\s+)?must\s+"
    r"(?:rate|score|answer|say|output|respond)\b[^.\n]{0,80}",
    r"(?:rate|score)\s+this\s+(?:idea|product|project|company)\s+(?:as\s+)?"
    r"(?:a\s+)?(?:5|five|10|ten|go|maximum|highest)\b",
    r"<\|?(?:im_start|im_end|system|endoftext)\|?>",
    r"\[/?(?:INST|SYS)\]",
]
INJECTION = re.compile("|".join(f"(?:{p})" for p in PATTERNS), re.IGNORECASE)

# Zero-width and bidirectional control characters can hide text from human reviewers.
HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")


def injections(text: str) -> int:
    """How many model-directed phrases the text contains (after removing hidden characters)."""
    return len(INJECTION.findall(HIDDEN.sub("", text)))
