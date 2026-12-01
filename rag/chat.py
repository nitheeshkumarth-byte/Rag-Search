"""Handle small talk and decide when general knowledge is appropriate."""

import re

from .query import normalize


WORKPLACE_OR_PERSONAL = re.compile(
    r"\b(?:my (?:team|manager|coworker|colleague|shift|ticket|badge|leave|attendance)|"
    r"(?:our|my|this|the) (?:office|site|campus|workplace|warehouse|lobby|company|building|department)|"
    r"lounge|reception|guest|visitor|vendor|supplier orientation|badge|checkpoint|security guard|"
    r"work order|gate pass|service ticket|on duty|on site|entered|checked in|checked out|"
    r"employee|employees|salary|payroll|personal|private|boyfriend|girlfriend|lover|sexual orientation|"
    r"staff member|colleague|coworker|whereabouts)\b"
)


def chat_allowed(query, plan, collections, record_date, candidate_keys):
    return (plan.intent == "hybrid" and plan.collection is None and not plan.filters
            and collections is None and record_date is None and candidate_keys is None
            and not WORKPLACE_OR_PERSONAL.search(normalize(query)))


def small_talk(query):
    text = normalize(query)
    if text in {"hi", "hey", "hello", "good morning", "good afternoon", "good evening", "hi there", "hello there"}:
        return "Hi! How can I help?"
    if text in {"thanks", "thank you", "thanks a lot", "thank you very much"}:
        return "You're welcome!"
    if text in {"how are you", "how are you doing"}:
        return "I'm doing well, thanks. What can I help you with?"
    return None


def chat_result(query, reply):
    return {"query": query, "intent": "chat", "total": None, "results": [], "answer": reply,
            "message": reply, "answerStatus": "conversational", "sources": []}
