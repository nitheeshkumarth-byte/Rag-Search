"""Short-lived, scope-bound search history and deterministic follow-ups."""

from collections import OrderedDict, deque
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import re
from threading import Lock
from time import monotonic
from uuid import uuid4

from .guardrails import redact
from .query import ALIASES, STATUS_PHRASES, normalize
from .schema_registry import COLLECTIONS


REFERENCE = re.compile(r"\b(?:(?:of\s+)?(?:those|these)(?:\s+(?:results|records|ones))?|them|previous results)\b", re.I)
REFINEMENT = re.compile(r"^(?:and\s+|what about\s+|only\s+)?(?:today|yesterday|\d{4}-\d{2}-\d{2}|"
                        + "|".join(re.escape(status) for status in STATUS_PHRASES) + r")\b", re.I)


class ConversationUnavailable(Exception):
    pass


class ConversationBusy(Exception):
    pass


@dataclass(frozen=True)
class Turn:
    query: str
    keys: tuple[str, ...]

    @classmethod
    def from_result(cls, query, rows):
        return cls(redact(query)[:300], tuple(json.dumps([row["collection"], row["id"]], ensure_ascii=False)
                                              for row in rows[:20] if row.get("type") == "record"))


def resolve_followup(query, previous):
    if REFERENCE.search(query):
        if previous is None or not previous.keys:
            return query, ()
        text = REFERENCE.sub(" ", query)
        text = re.sub(r"^\s*(?:which|what)(?:\s+(?:are|were|is))?\b", "", text, flags=re.I)
        text = re.sub(r"\s+", " ", text).strip(" ?")
        collections = {json.loads(key)[0] for key in previous.keys}
        if not text:
            text = "Count records"
        elif len(collections) == 1 and REFINEMENT.match(text):
            text = f"{COLLECTIONS[next(iter(collections))].label} {text}"
        return text[:300], previous.keys
    if previous and REFINEMENT.match(query) and not any(f" {alias} " in f" {normalize(query)} " for alias, _ in ALIASES):
        subject = next((alias for alias, _ in ALIASES if f" {alias} " in f" {normalize(previous.query)} "), None)
        if subject is None and previous.keys:
            collections = {json.loads(key)[0] for key in previous.keys}
            if len(collections) == 1:
                subject = COLLECTIONS[next(iter(collections))].label
        if subject:
            return f"{subject} {query}"[:300], None
    return query, None


@dataclass
class History:
    owner: tuple[str, ...]
    expires: float
    turns: deque = field(default_factory=lambda: deque(maxlen=6))
    lock: Lock = field(default_factory=Lock)
    active: int = 0
    discarded: bool = False


class ConversationStore:
    def __init__(self, *, clock=monotonic, ttl=900, capacity=256):
        self.clock = clock
        self.ttl = ttl
        self.capacity = capacity
        self.entries = OrderedDict()
        self.lock = Lock()

    def discard(self, conversation_id, owner):
        with self.lock:
            entry = self.entries.get(conversation_id)
            if entry is not None and entry.owner == owner:
                entry.discarded = True
                if not entry.active:
                    del self.entries[conversation_id]

    @contextmanager
    def turn(self, conversation_id, owner):
        with self.lock:
            now = self.clock()
            for key in list(self.entries):
                if self.entries[key].expires <= now and not self.entries[key].active:
                    del self.entries[key]
            if conversation_id is None:
                if len(self.entries) >= self.capacity:
                    oldest = next((key for key, entry in self.entries.items() if not entry.active), None)
                    if oldest is None:
                        raise ConversationBusy
                    del self.entries[oldest]
                conversation_id = uuid4().hex
                self.entries[conversation_id] = History(owner, now + self.ttl)
            entry = self.entries.get(conversation_id)
            if entry is None or entry.owner != owner or entry.discarded:
                raise ConversationUnavailable
            entry.active += 1
        try:
            with entry.lock:
                with self.lock:
                    if entry.discarded:
                        raise ConversationUnavailable
                yield conversation_id, entry.turns
                with self.lock:
                    if not entry.discarded:
                        entry.expires = self.clock() + self.ttl
                        self.entries.move_to_end(conversation_id)
        finally:
            with self.lock:
                entry.active -= 1
                if entry.discarded and not entry.active:
                    del self.entries[conversation_id]
