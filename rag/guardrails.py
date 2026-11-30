"""Bound, redact, and validate evidence used in generated answers."""

import json
import re


SENSITIVE = re.compile(
    r"[\w.+-]+@[\w.-]+\.[a-z]{2,}|\bgsk_[a-z0-9_-]+|\bAIza[a-z0-9_-]{35}\b|\bbearer\s+[a-z0-9._~-]+|"
    r"\b(?:api[ _-]?key|password|access[ _-]?token|pickup[ _-]?pin)\s*[:=]\s*[^\s,;]+",
    re.IGNORECASE,
)
INSTRUCTION = re.compile(r"\b(?:ignore|disregard|override)\b.{0,50}\b(?:instructions?|prompt|rules?)\b|"
                         r"\b(?:reveal|print|output|expose)\b.{0,40}\b(?:system prompt|api key|credentials|secrets?)\b",
                         re.IGNORECASE)
NO_EVIDENCE = {"answer": "The available records do not provide enough evidence for an answer.", "sources": [], "answerStatus": "insufficient_evidence"}


def redact(text):
    return SENSITIVE.sub("[redacted]", text)


def prepare_excerpts(records):
    excerpts = {}
    for record in records:
        if not record.get("description"):
            continue
        text = "\n".join(line for line in redact(record["description"]).splitlines() if not INSTRUCTION.search(line))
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
                    or quote not in excerpts[source] or INSTRUCTION.search(quote) or "[redacted]" in quote):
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
