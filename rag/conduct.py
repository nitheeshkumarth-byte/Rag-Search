"""Workplace conduct guidance used by the synthetic demo."""

import re

from .query import normalize


CONDUCT_RULES = (
    "Keep workplace interactions professional. Respect personal boundaries and stop if someone asks you to stop.",
    "Use reception or an approved workplace channel to arrange work-related meetings.",
    "Use workplace records for your assigned duties. Keep personal information and credentials private.",
    "Raise concerns about inappropriate workplace conduct with your supervisor or HR.",
)

CONDUCT_TOPIC = re.compile(r"\b(?:employee conduct|workplace conduct|code of conduct|employee rules|conduct rules)\b")
ACCESS_TOPIC = re.compile(
    r"\b(?:role (?:access|permissions|restrictions|rules)|(?:my|this) (?:permissions|access limits)"
    r"|what can (?:i|(?:my|this) role) (?:access|search|see|view)|what (?:am i|is my role) (?:allowed|authorized) to (?:access|search|see|view))\b"
)


def policy_topics(query):
    text = normalize(query)
    return bool(CONDUCT_TOPIC.search(text)), bool(ACCESS_TOPIC.search(text))
