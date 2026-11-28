"""Deterministic query plans for exact Workplace Operations queries."""

from dataclasses import dataclass
from datetime import date, timedelta
import re

from .schema_registry import COLLECTIONS


def words(text):
    return re.findall(r"[^\W_]+", text.casefold())


def normalize(text):
    return " ".join(words(str(text)))


ALIASES = sorted(
    ((normalize(alias), key) for key, spec in COLLECTIONS.items() for alias in (spec.label, *spec.aliases)),
    key=lambda pair: -len(pair[0]),
)

STATUS_PHRASES = {
    "pending collection": "pending collection", "awaiting approval": "pending", "pending": "pending", "checked in": "checked in",
    "checked out": "checked out", "approved": "approved", "available": "available",
    "unresolved": "unresolved", "resolved": "resolved", "open": "open", "closed": "closed",
    "cancelled": "cancelled", "rejected": "rejected",
}
FLAGS = {
    "visitors": ("isOverstay", r"\b(?:overstay\w*|stayed longer|exceeded (?:their |the )?expected)\b"),
    "gatePasses": ("isOverdue", r"\boverdue\b"),
    "contractors": ("documentsExpired", r"\bexpired documents\b"),
}


@dataclass(frozen=True)
class Plan:
    intent: str
    collection: str | None
    filters: tuple[tuple[str, str], ...] = ()
    grouped: bool = False


def plan_query(query, today):
    text = normalize(query)
    phrase = f" {text} "
    collection = next((key for alias, key in ALIASES if f" {alias} " in phrase), None)
    if re.search(r"^(how (?:do|can|should|to)\b|help\b|guide\b)", text):
        return Plan("help", collection)
    relationship = re.search(r"\b(?:linked|related|associated|connected)\s+(?:to|with)\b", text)
    if relationship:
        target = f" {text[:relationship.start()].strip()} "
        related_collection = next((key for alias, key in ALIASES if f" {alias} " in target), None)
        if related_collection or re.search(r"\b\w+[-/]\w*\d\w*\b", query):
            return Plan("relationship", related_collection)
    if collection and (any(text == alias for alias, _ in ALIASES) or re.match(r"^(?:open|go to|navigate to|create|register|new)\b", text)):
        return Plan("navigation", collection)

    filters = []
    for phrase_text, status in STATUS_PHRASES.items():
        if f" {phrase_text} " in phrase:
            if collection == "couriers" and status == "pending":
                status = "pending collection"
            filters.append(("status", status))
            break
    if flag := FLAGS.get(collection):
        if re.search(flag[1], text):
            filters.append((flag[0], "1"))
    if re.search(r"\btoday\b", text):
        filters.append(("date", today.isoformat()))
    elif re.search(r"\byesterday\b", text):
        filters.append(("date", (today - timedelta(days=1)).isoformat()))
    elif match := re.search(r"\b\d{4}-\d{2}-\d{2}\b", query):
        filters.append(("date", date.fromisoformat(match[0]).isoformat()))

    if re.match(r"^(?:how many|count|number of|total)\b", text):
        remainder = text
        recognized = [alias for alias, key in ALIASES if key == collection]
        recognized += [phrase for phrase in STATUS_PHRASES if f" {phrase} " in f" {text} "]
        for phrase_text in sorted(recognized, key=len, reverse=True):
            remainder = re.sub(rf"\b{re.escape(phrase_text)}\b", " ", remainder)
        if flag := FLAGS.get(collection):
            remainder = re.sub(flag[1], " ", remainder)
        remainder = re.sub(r"\b\d{4} \d{2} \d{2}\b", " ", remainder)
        supported = {"how", "many", "count", "number", "of", "total", "the", "are", "is", "were", "was",
                     "currently", "today", "yesterday", "came", "arrived", "by", "status", "there", "who",
                     "on", "for", "have", "has", "records", "that", "s"}
        if set(words(remainder)) - supported:
            raise ValueError("Counts support collection, status, date, overstay, and status grouping.")
        return Plan("count", collection, tuple(filters), " by status " in phrase)
    if re.match(r"^(?:summarize|summarise|summary of)\b", text):
        return Plan("summary", collection, tuple(filters))
    if filters and collection:
        return Plan("filtered_search", collection, tuple(filters))
    return Plan("hybrid", collection)
