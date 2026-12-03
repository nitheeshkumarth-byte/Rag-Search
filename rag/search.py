"""Workplace ingestion and permission-scoped hybrid retrieval."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from difflib import get_close_matches
from hashlib import sha256
from math import log1p
from pathlib import Path
import json
import re
from threading import RLock
from typing import Callable

from .guardrails import guard_workplace_query, insufficient_result, redact
from .minilm import MiniLM
from .query import ALIASES, PENDING_TICKET_STATUSES, Plan, normalize, plan_query, words
from .schema_registry import (COLLECTIONS, DEMO_GUIDES, FILTER_ONLY_FIELDS, IDENTIFIERS, MODULE_ROUTES,
                              RELATIONSHIPS, STATUS_FIELDS, WORKPLACE_COLLECTIONS)
from .site_sample import sample_users
from .timing import finish, start


INTERNAL_LINKS = {"workerId", "facilityPassId", "vehiclePassId", "linkedMovementId", "routeId", "assetId", "materialId"}
NESTED_LINKS = {"checkpointsList": "tagCode", "conflictsDetected": "conflictPermitId"}
RECORD_ID = re.compile(r"(?<!\w)[\w]+(?:[-/][\w]+)+(?!\w)")
RECEPTION_SAMPLE_IDS = frozenset(row["id"] for row in sample_users() if row["roleId"] == "receptionist")
PEOPLE_QUERY = re.compile(r"\b(?:meet|find|contact|speak (?:to|with)|talk (?:to|with)|who is|where is|look up)\b")
SEARCH_FILLER = frozenset(
    "a about all an and any are as at be can could did do does for from give had has have he her here him his how "
    "i in information is it me my of on or our please record records she show some something tell than that the "
    "their them there these they this to us was we were what when where which who why will with would you your "
    "details name related".split()
)
VECTOR_DISTANCE_LIMIT = 0.68
STRONG_VECTOR_DISTANCE = 0.58
VECTOR_DISTANCE_GAP = 0.06
CONNECTION_FAILURE = re.compile(
    r"\b(?:fails? to|cannot|can't|can’t|won't|won’t|will not|could not|unable to)\s+(?:connect|pair)\b",
    re.IGNORECASE,
)
DISPLAY_DEVICE = re.compile(r"\b(?:screens?|monitors?|displays?)\b", re.IGNORECASE)
RELATED_TICKET_IGNORED = frozenset(word for alias, _ in ALIASES for word in words(alias)) | frozenset(
    "about access answer anyone assigned can could data details find from give have help here information linked "
    "closed currently latest looking many matching missing only open pending please priority recent related resolved "
    "results restricted search severity should show status "
    "summarise summarize tell that them there these they those today view want what when where which with would "
    "yesterday your".split()
)


def scalar(value):
    return type(value) in (str, int, float, bool)


@dataclass(frozen=True)
class Scope:
    """Grants resolved by the server. A record must also pass the host's row policy."""

    collections: frozenset[str]
    permits_record: Callable[[str, dict], bool]
    aggregate_only: bool = False


@dataclass(frozen=True)
class Document:
    key: str
    collection: str
    id: str | int
    title: str
    description: str
    status: str
    attrs: dict
    identifiers: tuple[str, ...]
    links: dict

    @property
    def text(self):
        return f"{COLLECTIONS[self.collection].label}\n{self.title}\n{self.id}\n{self.description}"

    def result(self, score=None):
        result = {"type": "record", "id": self.id, "collection": self.collection, "title": self.title,
                  "description": self.description, "status": self.status, "score": score}
        if assigned_date := self.attrs.get("assignedDate"):
            result["assignedDate"] = assigned_date
        if registration_point := self.attrs.get("registrationPoint"):
            result["registrationPoint"] = registration_point
        if person_name := self.attrs.get("permitOverstayPerson"):
            result["title"] = person_name
        return result


def field_label(name):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).capitalize()


def calendar_date(value, now):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            return None
        return stamp.astimezone(now.tzinfo).date() if stamp.tzinfo else stamp.date()


def recorded_timestamp(value, now):
    if not isinstance(value, str) or len(value) <= 10:
        return None
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=now.tzinfo)


def serialize(collection, row, projection, now):
    spec = COLLECTIONS[collection]
    record_id = row.get("id")
    if type(record_id) not in (int, str) or not str(record_id).strip():
        raise ValueError(f"Missing or invalid ID in {collection}")
    key = json.dumps([collection, record_id], ensure_ascii=False)
    status_field = STATUS_FIELDS.get(collection)
    status = str(row[status_field]) if status_field in projection and type(row.get(status_field)) in (str, int) else ""
    dates = (calendar_date(row.get(name), now) for name in spec.dates if name in projection)
    day = next((value.isoformat() for value in dates if value is not None), "")
    fields = {name: row[name] for name in spec.fields if name in projection and name in row and scalar(row[name])}
    safe_fields = {name: value for name, value in fields.items() if name not in INTERNAL_LINKS}
    title = next((str(safe_fields[name]).strip() for name in ("title", "name", "passType", "type")
                  if safe_fields.get(name)), f"{spec.label} {record_id}")
    attrs = {"date": day, "status": normalize(status)}
    if collection == "auditLogs" and "eventType" in projection:
        attrs["eventType"] = normalize(row.get("eventType", ""))
    if collection == "employeeLeaves" and {"employeeId", "end"} <= projection and attrs["status"] in {"approved", "completed", "taken"}:
        employee_id = row.get("employeeId")
        end = calendar_date(row.get("end"), now)
        if isinstance(employee_id, str) and employee_id.strip() and day and end and day <= end.isoformat() and end < now.date():
            attrs["completedLeaveEmployee"] = employee_id.strip()
    if collection == "serviceTickets":
        attrs["ticketPending"] = str(int(attrs["status"] in PENDING_TICKET_STATUSES))
        if "ticketType" in projection and isinstance(row.get("ticketType"), str):
            attrs["ticketType"] = normalize(row["ticketType"])
        if "category" in safe_fields:
            category = normalize(safe_fields["category"])
            attrs["category"] = "it" if category in {"it", "i t", "it support", "information technology"} else category
    if collection == "serviceTickets" and "assignedAt" in projection:
        if assigned := calendar_date(row.get("assignedAt"), now):
            attrs.update(assignedDate=assigned.isoformat(), hasAssignmentDate="1")
    if collection == "serviceTickets" and "lifecycleHistory" in projection:
        events = row.get("lifecycleHistory")
        if isinstance(events, list):
            attrs["resolvedDate"] = sorted({
                resolved_day.isoformat() for event in events
                if isinstance(event, dict) and normalize(event.get("stage", "")) == "resolved"
                and (resolved_day := calendar_date(event.get("time"), now)) is not None and resolved_day <= now.date()
            })
    if collection == "visitors" and "registrationPoint" in projection:
        if isinstance(registration_point := row.get("registrationPoint"), str):
            attrs["registrationPoint"] = normalize(registration_point)
    if collection == "visitors":
        as_of = now if now.tzinfo else now.astimezone()
        for field in ("entryRecordedAt", "exitRecordedAt"):
            stamp = recorded_timestamp(row.get(field), as_of) if field in projection else None
            if stamp is not None and stamp <= as_of:
                attrs[field] = stamp.astimezone(as_of.tzinfo).date().isoformat()
        if {"loungeStatus", "loungeUpdatedAt"} <= projection:
            state = normalize(row.get("loungeStatus", ""))
            updated = recorded_timestamp(row.get("loungeUpdatedAt"), as_of)
            if state in {"waiting", "escorted", "left"} and updated is not None:
                attrs.update(loungeStatus=state, loungeUpdatedAt=updated.isoformat())
    if (collection == "gatePasses" and {"entryPurpose", "entryRecordedAt", "vehicleNo"} <= projection
            and normalize(row.get("entryPurpose", "")) == "unloading" and isinstance(row.get("vehicleNo"), str)):
        as_of = now if now.tzinfo else now.astimezone()
        stamp = recorded_timestamp(row.get("entryRecordedAt"), as_of)
        plate = "".join(words(row["vehicleNo"]))
        if plate and stamp is not None and stamp <= as_of:
            attrs.update(unloadingVehicle=plate, vehicleEntryDate=stamp.astimezone(as_of.tzinfo).date().isoformat())
            if {"unloadingCompletedAt", "exitRecordedAt"} <= projection:
                unloaded = recorded_timestamp(row.get("unloadingCompletedAt"), as_of)
                exited = recorded_timestamp(row.get("exitRecordedAt"), as_of)
                if unloaded is not None and exited is not None and stamp <= unloaded < exited <= as_of:
                    attrs["vehicleUnloadExitDate"] = exited.astimezone(as_of.tzinfo).date().isoformat()
    if (collection == "gatePasses" and {"entryRecordedAt", "exitRecordedAt", "validUntil"} <= projection
            and "exitRecordedAt" in row):
        as_of = now if now.tzinfo else now.astimezone()
        entered = recorded_timestamp(row.get("entryRecordedAt"), as_of)
        expires = recorded_timestamp(row.get("validUntil"), as_of)
        exited = recorded_timestamp(row["exitRecordedAt"], as_of)
        if entered is not None and expires is not None and entered <= expires < as_of and (
            row["exitRecordedAt"] is None or (exited is not None and entered <= exited <= as_of)
        ):
            attrs.update(gatePassExpiryDate=expires.astimezone(as_of.tzinfo).date().isoformat(),
                         gatePassExit="missing" if exited is None else "recorded")
    if (collection == "incidents" and {"entryOutcome", "workPermitStatus"} <= projection
            and row.get("entryOutcome") == "entered" and row.get("workPermitStatus") == "missing"):
        attrs["enteredWithoutWorkPermit"] = "1"
    if (collection == "incidents" and {"entryRecordedAt", "exitRecordedAt", "permitExpiresAt"} <= projection
            and "exitRecordedAt" in row and row["exitRecordedAt"] is None):
        as_of = now if now.tzinfo else now.astimezone()
        entered = recorded_timestamp(row.get("entryRecordedAt"), as_of)
        expires = recorded_timestamp(row.get("permitExpiresAt"), as_of)
        if entered is not None and expires is not None and entered <= expires < as_of:
            attrs["noExitAfterPermitExpiry"] = "1"
            if "personName" in projection and isinstance(row.get("personName"), str):
                attrs["permitOverstayPerson"] = row["personName"].strip()
    if collection == "shiftHandovers" and {"timestamp", "onDutyGuards", "dutyEndsAt"} <= projection:
        as_of = now if now.tzinfo else now.astimezone()
        starts = recorded_timestamp(row.get("timestamp"), as_of)
        ends = recorded_timestamp(row.get("dutyEndsAt"), as_of)
        roster = row.get("onDutyGuards")
        if starts is not None and ends is not None and starts <= as_of < ends and isinstance(roster, list) and all(
            isinstance(guard, str) and guard.strip() for guard in roster
        ):
            attrs["onDutyGuards"] = tuple(guard.strip() for guard in roster)
    for name, value in safe_fields.items():
        if isinstance(value, bool):
            attrs[name] = str(int(value))
        elif name in {"priority", "severity"}:
            attrs[name] = normalize(value)
    if collection == "contractors":
        expiries = [calendar_date(safe_fields.get(field), now) for field in ("inductionExpiry", "medicalExpiry")]
        attrs["documentsExpired"] = str(int(any(expiry is not None and expiry < now.date() for expiry in expiries)))
    values = {**safe_fields, "status": status, "date": day}
    if "loungeStatus" in attrs:
        values.update(loungeStatus=attrs["loungeStatus"], loungeUpdatedAt=attrs["loungeUpdatedAt"])
    description = redact("\n".join(f"{field_label(name)}: {value}" for name, value in values.items() if value != ""))
    identifiers = (str(record_id), *(str(value) for name, value in fields.items() if name in IDENTIFIERS))
    links = {name: (value,) for name, value in {**fields, "id": record_id}.items() if value != ""}
    if collection == "materials" and "assetId" in projection and isinstance(asset_id := row.get("assetId"), str):
        if asset_id.strip():
            links["assetId"] = (asset_id,)
    for name, child in NESTED_LINKS.items():
        entries = row.get(name) if name in projection else None
        if isinstance(entries, list):
            links[name] = tuple(entry[child] for entry in entries if isinstance(entry, dict)
                                and type(entry.get(child)) in (str, int) and str(entry[child]).strip())
    return Document(key, collection, record_id, redact(title), description, status, attrs, identifiers, links)


class WorkplaceSearch:
    vector_distance_limit = VECTOR_DISTANCE_LIMIT
    strong_vector_distance = STRONG_VECTOR_DISTANCE

    def __init__(self, path: Path, *, workplace_field, workplace_id, embedder,
                 database_client, projection=None, now=lambda: datetime.now().astimezone(), demo_catalog=False,
                 embedding_revision=None):
        if not workplace_field or not workplace_id:
            raise ValueError("An explicit workplace scope is required")
        self.path = path
        self.workplace_field = workplace_field
        self.workplace_id = workplace_id
        self.embed = embedder
        self.now = now
        self.demo_catalog = demo_catalog
        self.lock = RLock()
        allowed = {key: frozenset((*spec.fields, *spec.dates)) | ({STATUS_FIELDS[key]} if key in STATUS_FIELDS else set())
                   for key, spec in COLLECTIONS.items()}
        for key, fields in FILTER_ONLY_FIELDS.items():
            allowed[key] |= fields
        if projection is None:
            if not demo_catalog:
                raise ValueError("Live indexes require a verified field projection")
            self.projection = {key: allowed[key] for key in WORKPLACE_COLLECTIONS}
        else:
            self.projection = {key: frozenset(fields) for key, fields in projection.items()}
            if any(key not in allowed or not fields <= allowed[key] for key, fields in self.projection.items()):
                raise ValueError("Unsupported collection or field in search projection")
        index_fields = {key: sorted(fields) for key, fields in self.projection.items()}
        if projection is None and demo_catalog:
            # Reuse the existing demo snapshot when introducing optional fields.
            for collection in ("assets", "employees", "inventory"):
                del index_fields[collection]
            index_fields["serviceTickets"].remove("assetId")
            index_fields["materials"].remove("assetId")
            index_fields["employeeLeaves"].remove("employeeId")
            index_fields["employeeLeaves"].remove("end")
            index_fields["serviceTickets"].remove("lifecycleHistory")
            index_fields["visitors"].remove("loungeStatus")
            index_fields["visitors"].remove("loungeUpdatedAt")
            index_fields["gatePasses"].remove("exitRecordedAt")
            index_fields["gatePasses"].remove("validUntil")
            index_fields["shiftHandovers"].remove("onDutyGuards")
            index_fields["shiftHandovers"].remove("dutyEndsAt")
        identity = json.dumps([None, workplace_field, workplace_id, index_fields], sort_keys=True)
        if embedding_revision is not None:
            identity = json.dumps([identity, embedding_revision])
        name = "workplace-" + sha256(identity.encode()).hexdigest()[:32]
        self.client = self.database_client = database_client
        self.records = database_client.get_collection(name + "-records")
        self.vectors = database_client.get_collection(name + "-chunks")

    def _snapshot(self):
        documents = self.records.get(ids=["current"], include=["documents"])["documents"]
        return json.loads(documents[0]) if documents else None

    def _transaction(self, *, write=False):
        return self.database_client.transaction(write=write)

    def _documents(self, collections, scope=None):
        documents = {}
        now = self.now()
        for collection in sorted(self.projection):
            if scope is not None and collection not in scope.collections:
                continue
            records = collections.get(collection, [])
            if not isinstance(records, list) or any(not isinstance(record, dict) for record in records):
                raise ValueError(f"{collection} must be a list of records")
            for record in records:
                workplace = record.get(self.workplace_field)
                if type(workplace) not in (str, int) or str(workplace) != self.workplace_id:
                    continue
                if scope is not None and not scope.permits_record(collection, record):
                    continue
                document = serialize(collection, record, self.projection[collection], now)
                if document.key in documents:
                    raise ValueError(f"Duplicate record ID in {collection}")
                documents[document.key] = document
        return documents

    def load_records(self):
        """Return a copy of the current records for a trusted adapter."""
        with self.lock:
            snapshot = self._snapshot()
            return snapshot["collections"] if snapshot else {}

    def initialize(self, load_initial_records):
        """Seed once and reconcile vectors before accepting search requests."""
        with self.lock, self._transaction(write=True):
            previous = self._snapshot()
            collections = previous["collections"] if previous is not None else load_initial_records()
            return self._publish(collections, previous)

    def replace_records(self, collections):
        """Publish a complete replacement snapshot from a trusted adapter."""
        with self.lock, self._transaction(write=True):
            return self._publish(collections, self._snapshot())

    def add_record_if_missing(self, collection, record):
        with self.lock, self._transaction(write=True):
            snapshot = self._snapshot()
            collections = dict(snapshot["collections"]) if snapshot else {}
            rows = collections.get(collection, [])
            if not any(row.get("id") == record["id"] for row in rows):
                collections[collection] = [*rows, record]
                self._publish(collections, snapshot)

    def refresh(self, *, force=False):
        with self.lock, self._transaction(write=True):
            previous = self._snapshot()
            if previous is None:
                return 0
            return self._publish(previous["collections"], previous, force=force)

    def _publish(self, collections, previous, *, force=False):
        if not isinstance(collections, dict):
            raise ValueError("A record snapshot must map collection IDs to lists of records")
        # Validate JSON before writing any vectors.
        json.dumps(collections, allow_nan=False)
        documents = self._documents(collections)
        old_refs = previous["vectorRefs"] if previous else {}
        refs = {}
        available = set(self.vectors.get(include=[])["ids"])
        staged = []
        for key, record in documents.items():
            revision = sha256(json.dumps([key, record.text]).encode()).hexdigest()
            old = old_refs.get(key)
            if not force and old and old["revision"] == revision and set(old["ids"]) <= available:
                refs[key] = old
                continue
            chunks = self.embed.chunks(record.text)
            ids = [f"{revision}-{number}" for number in range(len(chunks))]
            refs[key] = {"revision": revision, "ids": ids}
            staged.extend((vector_id, key, chunk) for vector_id, chunk in zip(ids, chunks, strict=True)
                          if force or vector_id not in available)
        for start in range(0, len(staged), 128):
            batch = staged[start:start + 128]
            texts = [chunk for _, _, chunk in batch]
            self.vectors.upsert(ids=[vector_id for vector_id, _, _ in batch], documents=texts,
                                metadatas=[{"recordKey": key} for _, key, _ in batch], embeddings=self.embed(texts))
        # Only this pointer publishes the new records and their associated embeddings to readers.
        if previous is None or collections != previous["collections"] or refs != old_refs or staged:
            snapshot = {"collections": collections, "vectorRefs": refs,
                        "lastSync": self.now().astimezone(timezone.utc).isoformat()}
            self.records.upsert(ids=["current"], documents=[json.dumps(snapshot, ensure_ascii=False)])
        active = {vector_id for ref in refs.values() for vector_id in ref["ids"]}
        obsolete = sorted(available - active)
        for start in range(0, len(obsolete), 256):
            self.vectors.delete(ids=obsolete[start:start + 256])
        return len(documents)

    def status(self, scope=None):
        with self.lock:
            snapshot = self._snapshot()
            if snapshot is None:
                return {"lastSync": None, "indexed": 0}
            indexed = (len(snapshot["vectorRefs"]) if scope is None else
                       len(self._documents(snapshot["collections"], scope)))
            return {"lastSync": snapshot["lastSync"], "indexed": indexed}

    def _catalog(self, query, scope, selected, plan, *, prefix=False):
        results = []
        for key, spec in COLLECTIONS.items():
            if key not in self.projection or key not in scope.collections or (selected is not None and key not in selected):
                continue
            if plan.intent == "help":
                if self.demo_catalog and key in DEMO_GUIDES and (plan.collection == key or (not plan.collection and
                        set(words(query)) & set(words(DEMO_GUIDES[key][0])) - {"a", "how", "do", "i", "to", "guide"})):
                    title, description = DEMO_GUIDES[key]
                    results.append({"type": "guide", "collection": key, "id": f"guide-{key}",
                                    "title": title, "description": description})
                continue
            matches_prefix = prefix and any(normalize(term).startswith(normalize(query)) for term in (spec.label, *spec.aliases))
            route = MODULE_ROUTES.get(key)
            if route and ((plan.intent == "navigation" and plan.collection == key) or matches_prefix):
                results.append({"type": "navigation", "collection": key, "id": f"route-{key}",
                                "title": f"Open {spec.label.lower()}", "route": f"#{route}"})
        return results

    @staticmethod
    def _exact(documents, query, *, embedded=False):
        terms = {query.strip().casefold()}
        if embedded:
            terms.update(match.group().casefold() for match in RECORD_ID.finditer(query))
            terms.update(token for token in words(query) if any(character.isdigit() for character in token))
        return sorted((key for key, record in documents.items()
                       if any(value.strip().casefold() in terms for value in record.identifiers)))

    @staticmethod
    def _relationship_index(documents):
        lookup = defaultdict(set)
        for key, record in documents.items():
            for field, values in record.links.items():
                for value in values:
                    lookup[record.collection, field, str(value).strip().casefold()].add(key)
        return lookup

    @staticmethod
    def _related(documents, anchors, *, lookup=None, target_collection=None):
        if lookup is None:
            lookup = WorkplaceSearch._relationship_index(documents)
        matches = set()
        for anchor in anchors:
            record = documents[anchor]
            for edge in RELATIONSHIPS:
                source, source_field, target, target_field = edge
                for a, af, b, bf in (edge, (target, target_field, source, source_field)):
                    if a == record.collection and target_collection in {None, b}:
                        for value in record.links.get(af, ()):
                            matches |= lookup[b, bf, str(value).strip().casefold()]
        return sorted(matches - set(anchors))

    def _graph_search(self, query, plan, authorized, documents, vector_refs, limit, semantic_query):
        vendors = plan.graph_subject == "delivery_vendors"
        anchors = ([key for key, row in authorized.items()
                    if row.collection == "serviceTickets" and row.attrs.get("ticketPending") == "1"]
                   if vendors else self._exact(authorized, query, embedded=True))
        lookup = self._relationship_index(authorized)
        anchor_keys = set(anchors)
        endpoints = anchors
        for collection in (*plan.graph_via, plan.collection):
            endpoints = [key for key in self._related(authorized, endpoints, lookup=lookup, target_collection=collection)
                         if key not in anchor_keys]
        matches = {key: documents[key] for key in endpoints if key in documents and key not in anchors}
        if vendors:
            matches = {key: row for key, row in matches.items()
                       if row.attrs["status"] == "received" and any(normalize(value) == "inward"
                                                                  for value in row.links.get("type", ()))}
        scores = (self._rank(query, matches, vector_refs, max(20, limit), semantic_query=semantic_query)
                  if len(matches) > 1 else {})
        ranked = sorted(matches, key=lambda key: (-scores.get(key, 0), key))
        result = {"query": query, "intent": "graph", "total": len(matches),
                  "results": [matches[key].result() for key in ranked[:limit]],
                  "explanation": f"I followed {len(plan.graph_via) + 1} recorded relationship steps using only records your role can view."}
        if ranked:
            intermediates = ranked[:limit]
            for collection in reversed(plan.graph_via):
                intermediates = [key for key in self._related(authorized, intermediates, lookup=lookup, target_collection=collection)
                                 if key not in anchor_keys]
            supporting = anchor_keys.intersection(self._related(authorized, intermediates, lookup=lookup))
            result["related_records"] = [authorized[key].result() for key in sorted(supporting)[:limit]]
        if vendors:
            names = sorted({str(value) for key in ranked[:limit] for value in matches[key].links.get("vendor", ())
                            if isinstance(value, str) and value.strip()})
            if names:
                result["message"] = "Vendors on the matching deliveries shown below include " + redact(", ".join(names)) + "."
        return result

    def _rank(self, query, documents, vector_refs, size, *, prefix=False, for_evidence=False, audit=None, semantic_query=None,
              verify_moderate=None):
        lexical_started = start()
        retrieval_query = query
        if not prefix and re.search(r"\bcools? (?:the )?building\b", query, re.IGNORECASE):
            retrieval_query = re.sub(r"\bcools? (?:the )?building\b", "air conditioning", query, flags=re.IGNORECASE)
            retrieval_query = re.sub(r"\blosing gas\b", "refrigerant leaking", retrieval_query, flags=re.IGNORECASE)
        display_issue = not prefix and DISPLAY_DEVICE.search(retrieval_query) and CONNECTION_FAILURE.search(retrieval_query)

        def keyword_terms(text):
            if display_issue:
                text = CONNECTION_FAILURE.sub("connection failure", text)
                text = DISPLAY_DEVICE.sub("display", text)
            return words(text)

        terms = list(dict.fromkeys(term for term in keyword_terms(retrieval_query)
                                   if prefix or term not in SEARCH_FILLER))[:40]
        if not terms or not documents:
            finish("lexical", lexical_started)
            return {}
        corpus = {}
        for key, record in documents.items():
            counts = Counter(keyword_terms(record.text))
            counts.update(words(" ".join(record.identifiers)))
            counts.update({term: 4 * count for term, count in Counter(keyword_terms(record.title)).items()})
            corpus[key] = counts
        lengths = {key: sum(counts.values()) for key, counts in corpus.items()}
        average_length = sum(lengths.values()) / len(corpus) or 1
        vocabulary = {term for counts in corpus.values() for term in counts}
        matched_terms = set()
        for term in terms:
            matches = {word for word in vocabulary if word.startswith(term)} if prefix else {term} & vocabulary
            if not matches and len(term) >= 5 and query.strip().isalpha():
                matches = set(get_close_matches(term, vocabulary, n=1, cutoff=0.8))
            matched_terms.update(matches)
        keyword_scores = defaultdict(float)
        for term in sorted(matched_terms):
            hits = [(key, counts[term]) for key, counts in corpus.items() if counts[term]]
            idf = log1p((len(corpus) - len(hits) + 0.5) / (len(hits) + 0.5))
            for key, count in hits:
                normalization = 1.2 * (0.25 + 0.75 * lengths[key] / average_length)
                keyword_scores[key] += idf * (count * 2.2) / (count + normalization)
        # The agent can consider partial keyword matches as evidence candidates. Its caller must verify a quote.
        minimum_hits = max(2, (len(terms) + 1) // 2) if for_evidence and len(terms) > 1 else len(terms)
        supported = (set(keyword_scores) if prefix else
                     {key for key in keyword_scores if len(matched_terms & corpus[key].keys()) >= minimum_hits})
        finish("lexical", lexical_started)
        eligible = {} if prefix else {vector_id: key for key in documents
                                      for vector_id in vector_refs.get(key, {}).get("ids", ())}
        semantic = []
        if audit is not None:
            audit.update(terms=terms, keywordScores=dict(keyword_scores), lexicalSupported=sorted(supported),
                         rawSemantic=[])
        if eligible:
            embedding_started = start()
            vector = self.embed([semantic_query or retrieval_query])
            finish("embedding", embedding_started)
            vector_started = start()
            try:
                results = self.vectors.query(ids=list(eligible), query_embeddings=vector,
                                             n_results=min(len(eligible), size * 4), include=["distances"])
            finally:
                finish("vector", vector_started)
            best = {}
            for vector_id, distance in zip(results["ids"][0], results["distances"][0], strict=True):
                if vector_id in eligible:
                    best.setdefault(eligible[vector_id], distance)
            ranked = list(best.items())
            if audit is not None:
                audit["rawSemantic"] = ranked
            # A weaker semantic hit needs full keyword support or a clear lead over the next record.
            separated = len(ranked) > 1 and ranked[1][1] - ranked[0][1] >= VECTOR_DISTANCE_GAP
            moderate = []
            for index, (key, distance) in enumerate(ranked):
                if distance > self.vector_distance_limit:
                    break
                if distance <= self.strong_vector_distance or key in supported or (index == 0 and separated):
                    semantic.append(key)
                elif verify_moderate is not None:
                    coverage = len(matched_terms & corpus[key].keys()) / len(terms)
                    moderate.append((documents[key], distance, coverage, distance - ranked[0][1]))
            if moderate:
                candidates = moderate[:8]
                allowed_keys = {row.key for row, *_ in candidates}
                rerank_started = start()
                try:
                    semantic.extend(allowed_keys.intersection(verify_moderate(retrieval_query, candidates)))
                finally:
                    finish("reranking", rerank_started)
                semantic.sort(key=best.__getitem__)
        supported.update(semantic)
        keywords = sorted(supported & keyword_scores.keys(), key=lambda key: (-keyword_scores[key], key))
        scores = defaultdict(float)
        for ranking in (keywords, semantic):
            for rank, key in enumerate(ranking[:size], 1):
                scores[key] += 1 / (60 + rank)
        if audit is not None:
            audit.update(semantic=semantic, keywords=keywords)
        return scores

    def scope_revision(self, scope):
        started = start()
        with self.lock:
            snapshot = self._snapshot()
            collections = snapshot["collections"] if snapshot else {}
            records = self._documents(collections, scope)
            contacts = self._reception_contacts(collections, scope)
        evidence = [(key, record.text, record.attrs, record.links) for key, record in sorted(records.items())]
        if contacts:
            evidence.append(("reception-directory", contacts))
        policy = [self.workplace_id, sorted(scope.collections), scope.aggregate_only]
        revision = sha256(json.dumps([policy, evidence], sort_keys=True).encode()).hexdigest()
        finish("receipt_scope_verification", started)
        return revision

    def search(self, query, scope, *, limit=10, collections=None, mode="auto", record_date=None, candidate_keys=None,
               for_evidence=False, semantic_query=None):
        lock_started = start()
        with self.lock:
            finish("search_lock_wait", lock_started)
            return self._search_transaction(query, scope, limit, collections, mode, record_date, candidate_keys,
                                            for_evidence, semantic_query)

    def _search_transaction(self, query, scope, limit, collections, mode, record_date, candidate_keys, for_evidence,
                            semantic_query=None):
        with self._transaction():
            return self._search(query, scope, limit, collections, mode, record_date, candidate_keys, for_evidence,
                                semantic_query)

    def _reception_contacts(self, collections, scope):
        # The demo directory uses the reception module's site and row permissions.
        if not self.demo_catalog or scope.aggregate_only or "rooms" not in self.projection or "rooms" not in scope.collections:
            return []
        return [
            {"type": "directory", "collection": "directory", "id": row["id"], "title": row["name"].strip(),
             "status": "Receptionist"}
            for row in collections.get("INITIAL_USERS", [])
            if row.get("id") in RECEPTION_SAMPLE_IDS and row.get("roleId") == "receptionist"
            and row.get("status") == "active" and row.get(self.workplace_field) == self.workplace_id
            and isinstance(row.get("name"), str) and row["name"].strip() and scope.permits_record("rooms", row)
        ]

    def _limited_result(self, query, scope, authorized, selected, record_date, limit, *, collection_denied):
        available = sorted(self.projection.keys() & scope.collections, key=lambda key: COLLECTIONS[key].label)
        selected_available = scope.collections & selected if selected else set()
        matches = []
        if not scope.aggregate_only and (not selected_available or "serviceTickets" in selected_available):
            terms = {term for term in words(RECORD_ID.sub(" ", query))
                     if len(term) >= 4 and term.isalpha() and term not in RELATED_TICKET_IGNORED}
            visible_tickets = {key: row for key, row in authorized.items()
                               if row.collection == "serviceTickets" and (not record_date or row.attrs["date"] == record_date)}
            exact = self._exact(visible_tickets, query, embedded=True)
            ranks = {key: len(terms.intersection(words(f"{row.title} {row.description}")))
                     for key, row in visible_tickets.items()}
            minimum_hits = 1 if len(terms) == 1 else 2
            ranked = sorted((key for key, hits in ranks.items() if hits >= minimum_hits and key not in exact),
                            key=ranks.get, reverse=True)
            matches = [visible_tickets[key].result() for key in (exact + ranked)]

        message = ("Your current role isn’t authorized to access that information."
                   if collection_denied else "I couldn’t find that record within your role’s access. "
                   "Check the record ID or ask about information your role can view.")
        if matches:
            noun = "ticket" if len(matches) == 1 else "tickets"
            message += f"\n\nI found {len(matches)} related {noun} you can view."
        elif available:
            labels = ", ".join(COLLECTIONS[key].label.lower() for key in available[:4])
            if len(available) > 4:
                labels += f", and {len(available) - 4} other collections"
            verb = "view counts and summaries for" if scope.aggregate_only else "search"
            message += f"\n\nWith this role, you can {verb} {labels}."
        return {"query": query, "intent": "access_limited", "total": len(matches), "results": matches[:limit],
                "message": message}

    @staticmethod
    def _leave_history(response, records, threshold, limit, record_date, aggregate_only):
        employees = {str(row.id): row for row in records.values() if row.collection == "employees"}
        completed = defaultdict(list)
        for row in records.values():
            employee_id = row.attrs.get("completedLeaveEmployee")
            if employee_id in employees and (record_date is None or row.attrs["date"] == record_date):
                completed[employee_id].append(row)

        explanation = "I counted approved or completed leave requests whose end date has passed, grouped by employee."
        if not completed:
            return {**insufficient_result(response["query"]),
                    "explanation": "This search needs completed leave records linked to employees you can view."}
        matching = [key for key, leaves in completed.items() if len(leaves) > threshold]
        matching.sort(key=lambda key: (-len(completed[key]), employees[key].title.casefold(), key))
        rows = []
        if not aggregate_only:
            for key in matching[:limit]:
                leave_count = len(completed[key])
                evidence = sorted(completed[key], key=lambda row: (row.attrs["date"], row.key), reverse=True)[:5]
                row = employees[key].result()
                row["leaveRequestCount"] = leave_count
                row["leaveRequestIds"] = [leave.id for leave in evidence]
                row["description"] = f"Completed leave requests: {leave_count}\n{row['description']}"
                rows.append(row)
        total = len(matching)
        noun = "employee has" if total == 1 else "employees have"
        return {**response, "total": total, "results": rows, "explanation": explanation,
                "message": f"{total} {noun} more than {threshold} completed leave requests in your search scope."}

    def _search(self, query, scope, limit, collections, mode, record_date, candidate_keys, for_evidence,
                semantic_query=None):
        if not isinstance(scope, Scope):
            raise PermissionError("Search requires a server-resolved scope")
        if not 1 <= len(query.strip()) <= 300 or not 1 <= limit <= 20 or mode not in {"auto", "suggest"}:
            raise ValueError("Invalid search query, limit, or mode")
        selected = set(collections) if collections is not None else None
        if selected is not None and not selected <= COLLECTIONS.keys():
            raise ValueError("Unknown collection filter")
        if blocked := guard_workplace_query(query):
            return blocked
        routing_started = start()
        plan = plan_query(query, self.now().date()) if mode == "auto" else Plan("suggestions", None)
        finish("routing", routing_started)
        available = self.projection.keys() & scope.collections
        collection_denied = mode == "auto" and (
            (plan.collection is not None and plan.collection not in available) or (bool(selected) and not selected & available)
            or (plan.leave_threshold is not None and "employees" not in available)
            or not set(plan.graph_via) <= available
            or (plan.graph_subject == "delivery_vendors" and "serviceTickets" not in available)
        )
        if not collection_denied and scope.aggregate_only and (mode != "auto" or plan.intent not in {"count", "summary"}):
            return {"query": query, "intent": "aggregate_only", "total": None, "results": [],
                    "message": "Management can run counts and summaries. Try “Count service tickets by status”."}
        structured = mode == "auto" and plan.intent in {"count", "filtered_search", "summary", "lounge_presence", "collection_search", "leave_threshold"}
        related_selection = plan.leave_threshold is not None and selected and "employees" in selected
        if not collection_denied and (structured or plan.intent == "graph") and selected and plan.collection and plan.collection not in selected and not related_selection:
            label = COLLECTIONS[plan.collection].label
            return {"query": query, "intent": "collection_conflict", "total": None, "results": [],
                    "message": f"Your query asks for {label.lower()}, and the Collection filter excludes them. "
                               "Choose All collections or a matching collection and run the search again."}
        snapshot = self._snapshot()
        stored = snapshot["collections"] if snapshot else {}
        if not collection_denied and candidate_keys is None and not record_date and not plan.filters and (
            plan.collection in {None, "rooms"} and plan.intent in {"hybrid", "suggestions", "navigation"}
            and (selected is None or "rooms" in selected)
        ):
            text = normalize(query)
            contacts = []
            for row in self._reception_contacts(stored, scope):
                name = normalize(row["title"])
                if (mode == "suggest" and len(text) >= 2 and name.startswith(text)) or (
                    mode == "auto" and (name == text or (PEOPLE_QUERY.search(text) and f" {name} " in f" {text} "))
                ):
                    contacts.append(row)
            if contacts:
                result = {"query": query, "intent": "directory", "total": len(contacts), "results": contacts[:limit]}
                if mode == "auto":
                    name = contacts[0]["title"]
                    result["message"] = (f"{name} is a receptionist in the demo. You can ask for {name} at the reception desk."
                                         if len(contacts) == 1 else f"I found {len(contacts)} demo reception contacts.")
                return result
        authorization_started = start()
        authorized = self._documents(stored, scope)
        finish("authorization_and_projection", authorization_started)
        if candidate_keys is not None:
            keys = set(candidate_keys)
            authorized = {key: record for key, record in authorized.items() if key in keys}
        if collection_denied:
            return self._limited_result(query, scope, authorized, selected, record_date or dict(plan.filters).get("date"),
                                        limit, collection_denied=True)
        documents = {key: r for key, r in authorized.items() if (selected is None or r.collection in selected)
                     and (record_date is None or r.attrs["date"] == record_date)}
        response = {"query": query, "intent": plan.intent, "total": None, "results": []}
        if plan.intent == "graph":
            return self._graph_search(query, plan, authorized, documents, snapshot["vectorRefs"] if snapshot else {},
                                      limit, semantic_query)
        if plan.leave_threshold is not None:
            return self._leave_history(response, authorized, plan.leave_threshold, limit, record_date, scope.aggregate_only)

        def missing_data(explanation):
            result = {**insufficient_result(query), "explanation": explanation}
            if not plan.filters and not record_date and candidate_keys is None:
                result["missingData"] = plan.count_mode
            return result

        if plan.count_mode == "guards_on_duty":
            day = dict(plan.filters).get("date")
            active = [row for row in documents.values() if "onDutyGuards" in row.attrs and day in (None, self.now().date().isoformat())]
            if not active:
                return missing_data("There are no duty roster records that confirm who is on duty for this search.")
            total = len({guard for row in active for guard in row.attrs["onDutyGuards"]})
            noun = "guard is" if total == 1 else "guards are"
            return {**response, "total": total, "results": [] if scope.aggregate_only else [row.result() for row in active[:limit]],
                    "message": f"{total} {noun} listed as on duty in the recorded roster."}
        if plan.count_mode == "expired_gate_pass_exits":
            expiry_date = dict(plan.filters).get("date")
            tracked = [row for row in documents.values() if (day := row.attrs.get("gatePassExpiryDate"))
                       and (expiry_date is None or day == expiry_date)]
            if not tracked:
                return missing_data("This count needs gate passes with a recorded entry, an expiry time, and an explicit exit status.")
            matches = [row for row in tracked if row.attrs["gatePassExit"] == "missing"]
            total = len(matches)
            noun = "pass" if total == 1 else "passes"
            return {**response, "total": total, "results": [] if scope.aggregate_only else [row.result() for row in matches[:limit]],
                    "message": f"{total} expired gate {noun} with a recorded entry and no exit logged."}
        if plan.count_mode == "lounge_presence":
            now = self.now()
            as_of = now if now.tzinfo else now.astimezone()
            filters = dict(plan.filters)
            current_day = as_of.date().isoformat()
            tracked = [row for row in documents.values() if row.collection == "visitors" and "loungeUpdatedAt" in row.attrs
                       and all(row.attrs.get(field) == expected for field, expected in filters.items())
                       and (stamp := datetime.fromisoformat(row.attrs["loungeUpdatedAt"])) <= as_of
                       and stamp.astimezone(as_of.tzinfo).date().isoformat() == current_day]
            if not tracked:
                return missing_data("Visitor check-ins record who arrived. There are no current lounge status updates in your search scope.")
            waiting = sorted((row for row in tracked if row.attrs["loungeStatus"] == "waiting"
                              and row.attrs["status"] != "checked out" and not row.attrs.get("exitRecordedAt")),
                             key=lambda row: (row.title.casefold(), row.key))
            total = len(waiting)
            noun = "visitor is" if total == 1 else "visitors are"
            return {**response, "total": total, "results": [] if scope.aggregate_only else [row.result() for row in waiting[:limit]],
                    "message": f"{total} {noun} recorded as waiting in the reception lounge.",
                    "explanation": "I used today’s lounge status updates for visitors your role can see."}
        if mode == "auto" and plan.count_mode in {"unloading_vehicles", "unloading_vehicle_exits"}:
            event_date = dict(plan.filters).get("date")
            counting_exits = plan.count_mode == "unloading_vehicle_exits"
            date_field = "vehicleUnloadExitDate" if counting_exits else "vehicleEntryDate"
            vehicles = {}
            for record in documents.values():
                if ((plate := record.attrs.get("unloadingVehicle")) is not None
                        and (day := record.attrs.get(date_field)) is not None
                        and (event_date is None or day == event_date)):
                    vehicles.setdefault(plate, record)
            total = len(vehicles)
            noun = "vehicle" if total == 1 else "vehicles"
            rows = [] if scope.aggregate_only else [record.result() for record in list(vehicles.values())[:limit]]
            offer = {"missingData": plan.count_mode} if not vehicles and not event_date and not record_date and candidate_keys is None else {}
            if counting_exits:
                return {**response, **offer, "total": total, "results": rows,
                        "message": f"{total} {noun} recorded exiting after unloading materials.",
                        "explanation": "I counted distinct vehicle plates with a logged entry, unloading completion, and a later exit."}
            return {**response, **offer, "total": total, "results": rows,
                    "message": f"{total} {noun} recorded entering for unloading.",
                    "explanation": "I counted distinct vehicle plates on gate passes with a recorded unloading entry."}
        if mode == "auto" and plan.count_mode == "visitor_movements":
            event_date = dict(plan.filters).get("date")
            entered = exited = total = 0
            for record in documents.values():
                if record.collection != "visitors":
                    continue
                entry_day = record.attrs.get("entryRecordedAt")
                exit_day = record.attrs.get("exitRecordedAt")
                entry_match = entry_day is not None and (event_date is None or entry_day == event_date)
                exit_match = exit_day is not None and (event_date is None or exit_day == event_date)
                entered += entry_match
                exited += exit_match
                total += entry_match or exit_match
            return {**response, "total": total, "visitorMovements": {"entered": entered, "exited": exited},
                    "message": f"Visitor movements: {entered} entered, {exited} exited."}
        catalog = (self._catalog(query, scope, selected, plan, prefix=mode == "suggest")
                   if candidate_keys is None and not scope.aggregate_only else [])
        if plan.intent in {"navigation", "help"} and mode == "auto":
            return {**response, "results": catalog[:limit]}
        exact = [] if scope.aggregate_only else self._exact(documents, query)
        if exact:
            return {**response, "intent": "identifier", "total": len(exact),
                    "results": [documents[key].result(1) for key in exact[:limit]]}
        reference = mode == "auto" and plan.intent not in {"count", "navigation"} and any(
            term[0].isalpha() and any(char.isdigit() for char in term) for term in RECORD_ID.findall(query))
        anchors = self._exact(authorized, query, embedded=True) if reference or plan.intent == "relationship" else []
        if reference and not anchors:
            return self._limited_result(query, scope, authorized, selected, record_date or dict(plan.filters).get("date"),
                                        limit, collection_denied=False)
        if reference and RECORD_ID.fullmatch(query.strip()):
            return {**response, "intent": "identifier", "total": 0}
        if plan.intent == "relationship" and mode == "auto":
            related = [key for key in self._related(authorized, anchors) if key in documents
                       and (not plan.collection or documents[key].collection == plan.collection)]
            return {**response, "total": len(related), "results": [documents[key].result() for key in related[:limit]]}
        if structured and plan.collection:
            documents = {key: r for key, r in documents.items() if r.collection == plan.collection}
        if structured:
            matches = [record for record in documents.values()
                       if all(expected in record.attrs.get(field, ()) if field == "resolvedDate"
                              else record.attrs.get(field) == expected for field, expected in plan.filters)]
            total = len(matches)
            if plan.intent == "count" and ("eventType", "entry qr issued") in plan.filters:
                if plan.count_mode == "entry_passes_issued":
                    noun = "pass" if total == 1 else "passes"
                    response["message"] = f"I found {total} issued entry {noun} within your access and filters."
                else:
                    noun = "code" if total == 1 else "codes"
                    response["message"] = f"I found {total} QR {noun} issued for entry within your access and filters."
                response["explanation"] = "Each recorded entry pass issuance generates one QR code."
            elif plan.intent == "count" and ("ticketType", "complaint") in plan.filters:
                noun = "complaint" if total == 1 else "complaints"
                response["message"] = f"I found {total} registered {noun} within your access and filters."
            elif ("category", "it") in plan.filters and ("ticketPending", "1") in plan.filters:
                noun = "ticket" if total == 1 else "tickets"
                response["message"] = (f"I found {total} pending IT {noun} you can access." if total
                                       else "I couldn’t find any pending IT tickets within your role’s access and filters.")
                response["subject"] = "pending_it_tickets"
            if plan.intent == "count" and (resolved_date := dict(plan.filters).get("resolvedDate")):
                noun = "service ticket" if total == 1 else "service tickets"
                verb = "was" if total == 1 else "were"
                response["message"] = f"The records show that {total} {noun} {verb} resolved on {resolved_date}."
            if plan.intent == "count" and ("enteredWithoutWorkPermit", "1") in plan.filters:
                noun = "entry" if total == 1 else "entries"
                response["message"] = f"{total} confirmed {noun} without a work permit."
            if ("noExitAfterPermitExpiry", "1") in plan.filters:
                noun = "entry" if total == 1 else "entries"
                response["message"] = f"{total} recorded {noun} with no exit logged after their permits expired."
            if plan.intent == "summary" and plan.collection:
                response["collection"] = plan.collection
            if plan.grouped or plan.intent == "summary":
                grouped = Counter(record.attrs["status"] for record in matches)
                response["aggregations"] = [{"status": status or "unspecified", "count": count}
                                             for status, count in sorted(grouped.items())]
            if scope.aggregate_only:
                return {**response, "total": total, "aggregate_only": True}
            matches.sort(key=lambda record: record.key)
            matches.sort(key=lambda record: record.attrs["date"], reverse=True)
            return {**response, "total": total, "results": [record.result() for record in matches[:limit]]}
        scores = self._rank(query, documents, snapshot["vectorRefs"] if snapshot else {},
                            max(20, limit), prefix=mode == "suggest", for_evidence=for_evidence,
                            semantic_query=semantic_query)
        ranked = sorted(scores, key=lambda key: (-scores[key], key))
        if mode == "auto" and not ranked and not catalog:
            return insufficient_result(query)
        return {**response, "intent": "hybrid" if mode == "auto" else "suggestions",
                "results": (catalog + [documents[key].result(scores[key]) for key in ranked])[:limit]}
