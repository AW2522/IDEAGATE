"""Clarifying questions for a new idea (U5): only the ones whose answer changes a result.

The computed features (features.py) read a few things from the idea text. When the text
leaves one of them out and the answer could move a feature, M9 asks; otherwise it asks
nothing. Hours, skills, team, compute and goal are never asked: they come from the saved
profile. The answer is added to the idea text, so it is stored in the idea's version.

  stack      no technology named, the student has skills: feasibility (skill overlap)
             and learning (new technologies) are computed from the named technologies.
  data       the idea keeps users' data but says not which: the risk flags.
  own_model  an AI idea on a laptop-only profile that does not say whether it trains a
             model: the compute check of feasibility.
"""

from __future__ import annotations

import re

from ideagate_common.schemas import (
    ClarifyChoice,
    ClarifyQuestion,
    Compute,
    Dimension,
    StudentProfile,
)

from .features import GPU_WORDS, RISK_TERMS, TECH_WORDS, _mentions

DATA_CUES = re.compile(
    r"\b(accounts?|profiles?|uploads?|share|sharing|messages?|chat|photos?|records?|"
    r"track(s|ing)?|sign[ -]?up|log[ -]?in|users?|members?|customers?|history)\b"
)
AI_CUES = re.compile(
    r"\b(ai|a\.i\.|machine learning|ml|predicts?|prediction|recommend\w*|detects?|"
    r"detection|classif\w*|chatbot|assistant|summari[sz]\w*|generat\w*)\b"
)

STACK = ClarifyQuestion(
    id="stack",
    question="Which technologies would you build it with?",
    why="Feasibility and learning compare the idea's technologies with your skills; "
    "the description names none, so your skills cannot count yet.",
    changes=[Dimension.FEASIBILITY, Dimension.LEARNING],
    prefix="Built with: ",
)
DATA = ClarifyQuestion(
    id="data",
    question="Which kind of user data will it store?",
    why="The risk score depends on personal, health, money or children's data; "
    "the description does not say which.",
    changes=[Dimension.RISK],
    prefix="",
    choices=[
        ClarifyChoice(label="Nothing sensitive", adds=""),
        ClarifyChoice(label="Location or contacts", adds="It stores users' location and contacts."),
        ClarifyChoice(label="Health information", adds="It stores health information."),
        ClarifyChoice(label="Payments or money", adds="It handles payments."),
        ClarifyChoice(label="Children's data", adds="Its users include children."),
    ],
)
OWN_MODEL = ClarifyQuestion(
    id="own_model",
    question="Will you train or fine-tune your own model?",
    why="Your profile has a laptop only; training needs a GPU, which lowers feasibility.",
    changes=[Dimension.FEASIBILITY],
    prefix="",
    choices=[
        ClarifyChoice(label="No, we call an existing AI service", adds=""),
        ClarifyChoice(label="Yes, we train or fine-tune one", adds="We train our own model."),
    ],
)


def questions(idea_text: str, profile: StudentProfile) -> list[ClarifyQuestion]:
    """The questions worth asking for this idea and profile, at most three."""
    low = idea_text.lower()
    asked: list[ClarifyQuestion] = []
    if profile.skills and not _mentions(idea_text, TECH_WORDS):
        asked.append(STACK)
    no_risk_named = not any(_mentions(idea_text, terms) for terms in RISK_TERMS.values())
    if no_risk_named and DATA_CUES.search(low):
        asked.append(DATA)
    if (
        profile.compute is Compute.LAPTOP
        and AI_CUES.search(low)
        and not _mentions(idea_text, GPU_WORDS)
    ):
        asked.append(OWN_MODEL)
    return asked
