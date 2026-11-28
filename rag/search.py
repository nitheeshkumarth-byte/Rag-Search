"""Read-only Workplace ingestion and permission-scoped hybrid retrieval."""

from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json
import re
import sqlite3
from threading import Lock
from typing import Callable

import chromadb
from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2
from tokenizers import Tokenizer

from .query import normalize, plan_query, words
from .schema_registry import COLLECTIONS, DEMO_GUIDES, IDENTIFIERS, MODULE_ROUTES, RELATIONSHIPS, STATUS_FIELDS, WORKPLACE_COLLECTIONS


INTERNAL_LINKS = {"workerId", "facilityPassId", "vehiclePassId", "linkedMovementId", "routeId"}
NESTED_LINKS = {"checkpointsList": "tagCode", "conflictsDetected": "conflictPermitId"}
RECORD_ID = re.compile(r"(?<!\w)[\w]+(?:[-/][\w]+)+(?!\w)")


def scalar(value):
    return type(value) in (str, int, float, bool)


@dataclass(frozen=True)
class Scope:
    """Grants resolved by the server. A record must also pass the host's row policy."""

    collections: frozenset[str]
    permits_record: Callable[[str, dict], bool]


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
        return {"type": "record", "id": self.id, "collection": self.collection, "title": self.title,
                "description": self.description, "status": self.status, "score": score}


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
    for name, value in safe_fields.items():
        if isinstance(value, bool):
            attrs[name] = str(int(value))
    if collection == "contractors":
        expiries = [calendar_date(safe_fields.get(field), now) for field in ("inductionExpiry", "medicalExpiry")]
        attrs["documentsExpired"] = str(int(any(expiry is not None and expiry < now.date() for expiry in expiries)))
    values = {**safe_fields, "status": status, "date": day}
    description = "\n".join(f"{field_label(name)}: {value}" for name, value in values.items() if value != "")
    identifiers = (str(record_id), *(str(value) for name, value in fields.items() if name in IDENTIFIERS))
    links = {name: (value,) for name, value in {**fields, "id": record_id}.items() if value != ""}
    for name, child in NESTED_LINKS.items():
        entries = row.get(name) if name in projection else None
        if isinstance(entries, list):
            links[name] = tuple(entry[child] for entry in entries if isinstance(entry, dict)
                                and type(entry.get(child)) in (str, int) and str(entry[child]).strip())
    return Document(key, collection, record_id, title, description, status, attrs, identifiers, links)


class MiniLM:
    def __init__(self, model_directory):
        self.model = ONNXMiniLM_L6_V2(preferred_providers=["CPUExecutionProvider"])
        self.model.DOWNLOAD_PATH = model_directory / self.model.MODEL_NAME
        self.tokenizer = None
        self.lock = Lock()

    def __call__(self, texts):
        with self.lock:
            return self.model(texts)

    def chunks(self, text):
        with self.lock:
            if self.tokenizer is None:
                self.model(["Initialize tokenizer"])
                self.tokenizer = Tokenizer.from_str(self.model.tokenizer.to_str())
                self.tokenizer.no_truncation()
                self.tokenizer.no_padding()
            offsets = self.tokenizer.encode(text, add_special_tokens=False).offsets
        return [text[offsets[start][0]: offsets[min(start + 239, len(offsets) - 1)][1]]
                for start in range(0, len(offsets), 240)] or [text]


class WorkplaceSearch:
    def __init__(self, source: Path, index: Path, *, workplace_field, workplace_id, embedder,
                 projection=None, now=lambda: datetime.now().astimezone(), demo_catalog=False, vector_client=None):
        if not workplace_field or not workplace_id or source.resolve() == index.resolve():
            raise ValueError("A separate index and explicit workplace scope are required")
        self.source = source
        self.index = index
        self.workplace_field = workplace_field
        self.workplace_id = workplace_id
        self.embed = embedder
        self.now = now
        self.demo_catalog = demo_catalog
        self.sync_lock = Lock()
        self.vectors_checked = False
        allowed = {key: frozenset((*spec.fields, *spec.dates)) | ({STATUS_FIELDS[key]} if key in STATUS_FIELDS else set())
                   for key, spec in COLLECTIONS.items()}
        if projection is None:
            if not demo_catalog:
                raise ValueError("Live indexes require a verified field projection")
            self.projection = {key: allowed[key] for key in WORKPLACE_COLLECTIONS}
        else:
            self.projection = {key: frozenset(fields) for key, fields in projection.items()}
            if any(key not in allowed or not fields <= allowed[key] for key, fields in self.projection.items()):
                raise ValueError("Unsupported collection or field in search projection")
        identity = json.dumps([str(source.resolve()), workplace_field, workplace_id,
                               {key: sorted(fields) for key, fields in self.projection.items()}], sort_keys=True)
        with closing(sqlite3.connect(index)) as db, db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS records (key TEXT PRIMARY KEY, text TEXT NOT NULL);
                CREATE VIRTUAL TABLE IF NOT EXISTS record_fts USING fts5(key UNINDEXED, title, content);
                CREATE TABLE IF NOT EXISTS vector_refs (key TEXT NOT NULL, id TEXT PRIMARY KEY);
                CREATE INDEX IF NOT EXISTS vector_refs_key ON vector_refs(key);
                CREATE TABLE IF NOT EXISTS sync (id INTEGER PRIMARY KEY CHECK(id = 1),
                    event_id INTEGER, last_sync TEXT NOT NULL, last_full TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS index_owner (id INTEGER PRIMARY KEY CHECK(id = 1), identity TEXT NOT NULL);
            """)
            db.execute("INSERT OR IGNORE INTO index_owner VALUES (1, ?)", (identity,))
            if db.execute("SELECT identity FROM index_owner WHERE id = 1").fetchone()[0] != identity:
                raise ValueError("The search index belongs to a different source or workplace")
        client = vector_client if vector_client is not None else chromadb.PersistentClient(path=str(index.with_suffix(".chroma")))
        name = "workplace-" + sha256(f"{index.resolve()}:{identity}".encode()).hexdigest()[:32]
        self.vectors = client.get_or_create_collection(name, embedding_function=None,
                                                        configuration={"hnsw": {"space": "cosine"}})

    def _source_connection(self):
        return sqlite3.connect(self.source.resolve().as_uri() + "?mode=ro", uri=True)

    def _documents(self, db, scope=None):
        row = db.execute("SELECT data FROM state WHERE id = 1").fetchone()
        if row is None:
            raise ValueError("The Workplace SQLite database has no state row")
        collections = json.loads(row[0])["collections"]
        documents = {}
        now = self.now()
        for collection in self.projection.keys() if scope is None else self.projection.keys() & scope.collections:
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

    def refresh(self, *, force=False):
        with self.sync_lock, closing(sqlite3.connect(self.index)) as index, closing(self._source_connection()) as source:
            now = self.now().astimezone(timezone.utc)
            checkpoint = index.execute("SELECT event_id, last_full FROM sync WHERE id = 1").fetchone()
            source.execute("BEGIN")
            has_journal = source.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'events'").fetchone()
            event_id = source.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0] if has_journal else None
            full_due = checkpoint is None or now - datetime.fromisoformat(checkpoint[1]) >= timedelta(minutes=2)
            if self.vectors_checked and not force and not full_due and event_id is not None and checkpoint[0] == event_id:
                return self.status()["indexed"]
            # Reconcile the entire state on journal changes to include same-transaction side effects.
            documents = self._documents(source)
            source.rollback()
            indexed = dict(index.execute("SELECT key, text FROM records"))
            available = set(self.vectors.get(include=[])["ids"])
            references = defaultdict(set)
            for key, vector_id in index.execute("SELECT key, id FROM vector_refs"):
                references[key].add(vector_id)
            changed = [record for key, record in documents.items()
                       if force or indexed.get(key) != record.text or not references[key] or not references[key] <= available]
            outdated = (indexed.keys() - documents.keys()) | {record.key for record in changed}
            with index:
                for table in ("records", "record_fts", "vector_refs"):
                    index.executemany(f"DELETE FROM {table} WHERE key = ?", ((key,) for key in outdated))
                for offset in range(0, len(changed), 32):
                    batch = changed[offset:offset + 32]
                    chunks = [(record.key, number, text) for record in batch
                              for number, text in enumerate(self.embed.chunks(record.text))]
                    revisions = {record.key: sha256(json.dumps([record.key, record.text]).encode()).hexdigest() for record in batch}
                    ids = [f"{revisions[key]}-{number}" for key, number, _ in chunks]
                    texts = [part[2] for part in chunks]
                    payload = {}
                    if self.projection.keys() == {"recipes"}:
                        payload = {"documents": texts,
                                   "metadatas": [{"recipe_id": documents[key].id, "chunk": number}
                                                 for key, number, _ in chunks]}
                    self.vectors.upsert(ids=ids, embeddings=self.embed(texts), **payload)
                    index.executemany("INSERT INTO vector_refs VALUES (?, ?)",
                                      ((part[0], vector_id) for part, vector_id in zip(chunks, ids, strict=True)))
                    index.executemany("INSERT INTO records VALUES (?, ?)", ((r.key, r.text) for r in batch))
                    index.executemany("INSERT INTO record_fts VALUES (?, ?, ?)",
                                      ((r.key, r.title, f"{r.text}\n{' '.join(r.identifiers)}") for r in batch))
                stamp = now.isoformat()
                index.execute("INSERT OR REPLACE INTO sync VALUES (1, ?, ?, ?)", (event_id, stamp, stamp))
                index.execute("DROP TABLE IF EXISTS vectors")
            active = {vector_id for vector_id, in index.execute("SELECT id FROM vector_refs")}
            obsolete = sorted(available - active)
            self.vectors_checked = False
            for offset in range(0, len(obsolete), 256):
                self.vectors.delete(ids=obsolete[offset:offset + 256])
            self.vectors_checked = True
            return len(documents)

    def status(self, scope=None):
        with closing(sqlite3.connect(self.index)) as db:
            stamp = db.execute("SELECT last_sync FROM sync WHERE id = 1").fetchone()
            if scope is None:
                indexed = db.execute("SELECT COUNT(*) FROM records").fetchone()[0]
            else:
                with closing(self._source_connection()) as source:
                    documents = self._documents(source, scope)
                indexed = sum(key in documents and documents[key].text == content
                              for key, content in db.execute("SELECT key, text FROM records"))
            return {"lastSync": stamp[0] if stamp else None, "indexed": indexed}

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
    def _related(documents, anchors):
        lookup = defaultdict(set)
        for key, record in documents.items():
            for field, values in record.links.items():
                for value in values:
                    lookup[record.collection, field, str(value).strip().casefold()].add(key)
        matches = set()
        for anchor in anchors:
            record = documents[anchor]
            for edge in RELATIONSHIPS:
                source, source_field, target, target_field = edge
                for a, af, b, bf in (edge, (target, target_field, source, source_field)):
                    if a == record.collection:
                        for value in record.links.get(af, ()):
                            matches |= lookup[b, bf, str(value).strip().casefold()]
        return sorted(matches - set(anchors))

    def _rank(self, db, query, documents, size, *, prefix=False):
        terms = list(dict.fromkeys(words(query)))[:40]
        if not terms or not documents:
            return {}
        expression = " OR ".join(f'"{term}"' + ("*" if prefix else "") for term in terms)
        keywords = db.execute("""
            SELECT f.key FROM record_fts f JOIN allowed a ON a.key = f.key JOIN records r ON r.key = f.key
            WHERE record_fts MATCH ? AND a.text = r.text ORDER BY bm25(record_fts, 0, 4, 1), f.key LIMIT ?
        """, (expression, size)).fetchall()
        scores = defaultdict(float)
        for rank, (key,) in enumerate(keywords, 1):
            scores[key] += 1 / (60 + rank)
        if prefix:
            return scores
        eligible = dict(db.execute("""
            SELECT v.id, v.key FROM vector_refs v JOIN allowed a ON a.key = v.key JOIN records r ON r.key = v.key
            WHERE a.text = r.text
        """))
        if eligible:
            embed_query = getattr(self.embed, "for_query", self.embed)
            results = self.vectors.query(ids=list(eligible), query_embeddings=embed_query([query]),
                                         n_results=min(len(eligible), size * 4), include=["distances"])
            best = dict.fromkeys(eligible[vector_id] for vector_id, distance in
                                 zip(results["ids"][0], results["distances"][0])
                                 if vector_id in eligible and distance <= 0.68)
            for rank, key in enumerate(list(best)[:size], 1):
                scores[key] += 1 / (60 + rank)
        return scores

    def scope_revision(self, scope):
        with closing(self._source_connection()) as source:
            records = self._documents(source, scope)
        snapshot = [(key, record.text, record.attrs, record.links) for key, record in sorted(records.items())]
        return sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()

    def search(self, query, scope, *, limit=10, collections=None, mode="auto", record_date=None, candidate_keys=None,
               document_filter=None):
        if not isinstance(scope, Scope):
            raise PermissionError("Search requires a server-resolved scope")
        if not 1 <= len(query.strip()) <= 300 or not 1 <= limit <= 20 or mode not in {"auto", "suggest"}:
            raise ValueError("Invalid search query, limit, or mode")
        selected = set(collections) if collections is not None else None
        if selected is not None and not selected <= COLLECTIONS.keys():
            raise ValueError("Unknown collection filter")
        plan = plan_query(query, self.now().date())
        with closing(self._source_connection()) as source:
            authorized = self._documents(source, scope)
        if candidate_keys is not None:
            keys = set(candidate_keys)
            authorized = {key: record for key, record in authorized.items() if key in keys}
        if document_filter is not None:
            authorized = {key: record for key, record in authorized.items() if document_filter(record)}
        documents = {key: r for key, r in authorized.items() if (selected is None or r.collection in selected)
                     and (record_date is None or r.attrs["date"] == record_date)}
        response = {"query": query, "intent": plan.intent, "total": None, "results": []}
        catalog = self._catalog(query, scope, selected, plan, prefix=mode == "suggest") if candidate_keys is None else []
        if plan.intent in {"navigation", "help"} and mode == "auto":
            return {**response, "results": catalog[:limit]}
        exact = self._exact(documents, query)
        if exact:
            return {**response, "intent": "identifier", "total": len(exact),
                    "results": [documents[key].result(1) for key in exact[:limit]]}
        if mode == "auto" and RECORD_ID.fullmatch(query.strip()) and any(character.isdigit() for character in query):
            return {**response, "intent": "identifier", "total": 0}
        if plan.intent == "relationship" and mode == "auto":
            anchors = self._exact(authorized, query, embedded=True)
            related = [key for key in self._related(authorized, anchors) if key in documents
                       and (not plan.collection or documents[key].collection == plan.collection)]
            return {**response, "total": len(related), "results": [documents[key].result() for key in related[:limit]]}
        structured = mode == "auto" and plan.intent in {"count", "filtered_search", "summary"}
        if structured and plan.collection:
            documents = {key: r for key, r in documents.items() if r.collection == plan.collection}
        with closing(sqlite3.connect(self.index)) as db:
            db.execute("CREATE TEMP TABLE allowed (key TEXT PRIMARY KEY, text TEXT, attrs TEXT)")
            db.executemany("INSERT INTO allowed VALUES (?, ?, ?)",
                           ((key, r.text, json.dumps(r.attrs)) for key, r in documents.items()))
            if structured:
                where = " AND ".join("json_extract(attrs, ?) = ?" for _ in plan.filters) or "1"
                params = [value for field, expected in plan.filters for value in (f"$.{field}", expected)]
                total = db.execute(f"SELECT COUNT(*) FROM allowed WHERE {where}", params).fetchone()[0]
                if plan.grouped:
                    grouped = db.execute(f"""SELECT json_extract(attrs, '$.status') AS status, COUNT(*)
                        FROM allowed WHERE {where} GROUP BY status ORDER BY status""", params).fetchall()
                    response["aggregations"] = [{"status": status or "unspecified", "count": count} for status, count in grouped]
                rows = db.execute(f"""SELECT key FROM allowed WHERE {where}
                    ORDER BY json_extract(attrs, '$.date') DESC, key LIMIT ?""", [*params, limit]).fetchall()
                return {**response, "total": total, "results": [documents[key].result() for key, in rows]}
            scores = self._rank(db, query, documents, max(20, limit), prefix=mode == "suggest")
        ranked = sorted(scores, key=lambda key: (-scores[key], key))
        return {**response, "intent": "hybrid" if mode == "auto" else "suggestions",
                "results": (catalog + [documents[key].result(scores[key]) for key in ranked])[:limit]}
