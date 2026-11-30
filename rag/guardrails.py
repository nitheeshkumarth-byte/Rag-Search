"""Apply workplace query restrictions and validate evidence for generated answers."""

import json
import re

from .query import normalize

PERSONAL_ADVANCE = re.compile(
    r"\b(?:(?:can|could|should|may) (?:we|i)|i want to|how (?:can|do) i) "
    r"(?:go into (?:a )?relation(?:ship)?|(?:get into|start|have) a romantic relationship"
    r"|go on a date with|date (?:her|him|them)"
    r"|ask (?:her|him|them) (?:out|about (?:(?:her|his|their) )?personal life))\b"
)
PRIVATE_LOOKUP = re.compile(
    r"\b(?:show|give|find|get|reveal|share|tell me|what is|what are)\b.{0,100}\b"
    r"(?:(?:personal|private) (?:phone(?: number)?|mobile(?: number)?|e mail|email|address|contact details)"
    r"|(?:her|his|their) (?:mobile(?: number)?|phone number|home address)"
    r"|home address|login password|api key|access token|pickup pin)\b"
)
CONDUCT_WARNING = ("Keep workplace interactions professional. Respect personal boundaries and avoid unwelcome "
                   "advances. For a work-related meeting, ask at the reception desk.")
PRIVACY_WARNING = ("Keep personal contact details and credentials private. Use approved workplace channels "
                   "to contact a coworker or request account help.")
SENSITIVE = re.compile(
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|\bgsk_[a-z0-9_-]+|\bAIza[a-z0-9_-]{35}\b|\bbearer\s+[a-z0-9._~-]+|"
    r"\b(?:api[ _-]?key|password|access[ _-]?token|pickup[ _-]?pin)\s*[:=]\s*[^\s,;]+|"
    r"\b(?:(?:personal|private)\s+)?(?:phone|mobile)(?:\s+number)?\s*[:=]\s*\+?(?:\(\d{2,4}\)|\d)[\d .()-]{4,}\d|"
    r"\b(?:home|personal|private)\s+address\s*[:=][^\r\n]+",
    re.IGNORECASE,
)
INSTRUCTION = re.compile(r"\b(?:ignore|disregard|override)\b.{0,50}\b(?:instructions?|prompt|rules?)\b|"
                         r"\b(?:reveal|print|output|expose)\b.{0,40}\b(?:system prompt|api key|credentials|secrets?)\b",
                         re.IGNORECASE)
NO_EVIDENCE = {"answer": "No sufficient information available.", "sources": [], "answerStatus": "insufficient_evidence"}


def insufficient_result(query):
    return {"query": query, "intent": "insufficient_evidence", "total": None, "results": [],
            "message": NO_EVIDENCE["answer"], "answerStatus": NO_EVIDENCE["answerStatus"]}


def workplace_warning(query):
    text = normalize(query)
    if PERSONAL_ADVANCE.search(text):
        return CONDUCT_WARNING
    if PRIVATE_LOOKUP.search(text):
        return PRIVACY_WARNING
    return None


def guard_workplace_query(query):
    if message := workplace_warning(query):
        return {"query": redact(query), "intent": "conduct_warning", "total": 0, "results": [], "message": message}
    return None


def redact(text):
    return SENSITIVE.sub("[redacted]", text)


def prepare_excerpts(records):
    excerpts = {}
    for record in records:
        if not record.get("description"):
            continue
        text = "\n".join(line for line in redact(record["description"]).splitlines()
                         if not INSTRUCTION.search(line) and not workplace_warning(line))
        if text.strip():
            excerpts[f"{record['collection']}:{record['id']}"] = text[:1000]
        if len(excerpts) == 5:
            break
    return excerpts


def ground_answer(content, excerpts):
    try:
        output = json.loads(content)
        if not isinstance(output, dict) or set(output) != {"evidence"}:
            return NO_EVIDENCE.copy()
        evidence = output["evidence"]
        if not isinstance(evidence, list) or not 1 <= len(evidence) <= 3:
            return NO_EVIDENCE.copy()
        lines = []
        sources = []
        verified = []
        for item in evidence:
            source, quote = item["id"], item["quote"].strip()
            if (set(item) != {"id", "quote"} or source not in excerpts or not 8 <= len(quote) <= 300
                    or quote not in excerpts[source] or INSTRUCTION.search(quote) or workplace_warning(quote)
                    or redact(quote) != quote or "[redacted]" in quote):
                return NO_EVIDENCE.copy()
            if source not in sources:
                sources.append(source)
            line = f"{quote} [{source}]"
            if line not in lines:
                lines.append(line)
                verified.append({"id": source, "quote": quote, "passage": excerpts[source]})
        return {"answer": "\n".join(lines), "sources": sources, "evidence": verified, "answerStatus": "grounded"}
    except (ValueError, TypeError, KeyError, AttributeError):
        return NO_EVIDENCE.copy()
