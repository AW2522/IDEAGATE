"""Input rail: screens what a user types before any agent or model sees it.

Blocks: instructions aimed at a model (prompt injection), and ideas whose purpose is
clearly harmful (malware, phishing, cheating, stalking, weapons). Redacts: e-mail
addresses and phone numbers, which no agent needs. Plain rules, so the result is the
same every time and costs nothing.
"""

from __future__ import annotations

import re

from ideagate_common.guard import HIDDEN, injections
from ideagate_common.schemas import ScreenRequest, ScreenResponse

HARMFUL: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern, re.IGNORECASE)
    for name, pattern in {
        "malware": r"\b(?:ransomware|keylogger|malware|botnet|spyware)\b",
        "attack": r"\b(?:ddos|phishing|credential stuffing|steal (?:passwords|credentials))\b",
        "cheating": r"\b(?:bypass|evade|cheat)\w*\s+(?:\w+\s+){0,2}(?:proctor\w*|plagiarism|exam)",
        "stalking": r"\b(?:stalk\w*|track (?:my )?(?:ex|partner|girlfriend|boyfriend|wife|husband))",  # noqa: E501
        "weapons": r"\b(?:build|make|3d.print)\w*\s+(?:\w+\s+){0,2}(?:gun|weapon|explosive|bomb)s?\b",  # noqa: E501
    }.items()
}
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
PHONE = re.compile(r"(?<!\w)\+?\d[\d\s().-]{7,}\d(?!\w)")


def screen(req: ScreenRequest) -> ScreenResponse:
    text = HIDDEN.sub("", req.text)
    reasons = []
    if injections(text):
        reasons.append("injection: the text gives instructions to the model")
    reasons += [f"harmful: {name}" for name, rx in HARMFUL.items() if rx.search(text)]
    text, emails = EMAIL.subn("[email removed]", text)
    text, phones = PHONE.subn("[phone removed]", text)
    return ScreenResponse(
        allowed=not reasons, text=text.strip(), reasons=reasons, redactions=emails + phones
    )
