"""Choose the simplest retrieval path that can answer a workplace query."""

import re

from .query import normalize


EXPLANATORY_QUERY = re.compile(
    r"^(?:who|what|when|where|why|which|how|is|are|was|were|do|does|did|can|could|has|have|"
    r"explain|describe|compare|recommend|suggest|tell me)\b"
)
LOOKUPS = frozenset({"identifier", "relationship", "directory", "navigation", "help"})
STRUCTURED = frozenset({"count", "summary", "filtered_search", "lounge_presence", "collection_search", "leave_threshold"})


def choose_route(query, result):
    intent = result["intent"]
    if intent == "chat":
        return "chat"
    if intent == "graph":
        return "graph"
    if intent in LOOKUPS:
        return "lookup"
    if intent in STRUCTURED or (intent == "insufficient_evidence" and result.get("explanation")):
        return "structured"
    if intent not in {"hybrid", "insufficient_evidence"}:
        return "guarded"

    text = normalize(query)
    if EXPLANATORY_QUERY.match(text) or query.rstrip().endswith("?"):
        return "agentic"
    if intent == "insufficient_evidence" and len(text.split()) >= 2:
        return "agentic"
    return "hybrid"
