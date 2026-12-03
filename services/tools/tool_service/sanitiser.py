"""Sanitiser: turns fetched content into plain text and removes text aimed at models.

Fetched pages are untrusted. Text such as "ignore previous instructions" in a page must
never reach a scorer or critic as if it were an instruction (prompt injection). Each
removed phrase is replaced with a visible marker and counted, so the trace and the
dashboard can show how many were blocked.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

MARKER = "[removed: instruction aimed at a model]"

# Phrases that address a language model rather than a human reader.
_PATTERNS = [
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
_INJECTION = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.IGNORECASE)

# Zero-width and bidirectional control characters can hide text from human reviewers.
_HIDDEN = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_SPACES = re.compile(r"[ \t\r\f\v]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")


class _TextExtractor(HTMLParser):
    """Visible text of an HTML page; script, style and similar blocks are dropped."""

    SKIP = {"script", "style", "noscript", "template", "svg", "head"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIP:
            self._skipping += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self._skipping:
            self._skipping -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    return "".join(parser.parts)


def clean(text: str, *, is_html: bool = False) -> tuple[str, int]:
    """Plain, normalised text and the number of model-directed phrases removed."""
    text = html_to_text(text) if is_html else html.unescape(text)
    text = _HIDDEN.sub("", text)
    text, removed = _INJECTION.subn(MARKER, text)
    text = _SPACES.sub(" ", text)
    text = _BLANK_LINES.sub("\n\n", text)
    return text.strip(), removed
