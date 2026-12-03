"""Workplace Global Search request logic and command-line entry point."""

import argparse
from contextlib import contextmanager, nullcontext
from datetime import date, timedelta
from functools import partial
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
from threading import Event, Lock, Thread
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

from rag.adaptive import choose_route
from rag.agent import agent_search, safe_search_text
from rag.chat import chat_result, small_talk
from rag.config import Settings
from rag.conversation import ConversationBusy, ConversationStore, ConversationUnavailable, Turn, resolve_followup
from rag.demo import demo_records
from rag.demo_creation import DEMO_WRITERS, SAMPLE_TYPES, create_sample
from rag.generate import generate_answer, warm_ollama
from rag.guardrails import INSTRUCTION, NO_EVIDENCE, guard_workplace_query, ground_answer, prepare_excerpts, redact
from rag.ifms_demo import initialize_ifms_demo
from rag.identity import ApiIdentities
from rag.migrate import read_legacy_records
from rag.postgres import open_store
from rag.roles import ROLES_FILE, load_roles
from rag.schema_registry import COLLECTIONS
from rag.search import MiniLM, WorkplaceSearch
from rag.shadow import ShadowSearch
from rag.site_sample import SAMPLE_ROLE_USERS
from rag.timing import finish, start
from rag.workplace_schema import initialize_demo_schema


OUTPUT_TTL = 300
OUTPUT_LIMIT = 128
QUESTION = re.compile(r"^(?:who|what|when|where|why|which|how|explain|recommend|suggest)\b", re.IGNORECASE)
LOCAL_ANSWER_INTENTS = frozenset({"access_limited", "directory", "conduct_warning", "insufficient_evidence", "lounge_presence", "leave_threshold", "graph"})
STATIC = Path(__file__).with_name("rag") / "static"
ASSETS = {"/": ("index.html", "text/html"), "/search": ("search.html", "text/html"),
          "/search.css": ("search.css", "text/css"),
          "/search.js": ("search.js", "text/javascript")}


def summarize_results(result):
    rows = result["results"]
    total = result["total"]
    intent = result["intent"]
    if message := result.get("message"):
        summary = message
    elif total == 0 or (total is None and not rows):
        summary = "No matching records were found."
    elif groups := result.get("aggregations"):
        top = sorted(groups, key=lambda group: (-group["count"], group["status"]))[:3]
        breakdown = ", ".join(f"{group['count']} {group['status']}" for group in top)
        remaining = len(groups) - len(top)
        if remaining:
            breakdown += f", plus {remaining} more {'status' if remaining == 1 else 'statuses'}"
        noun = "matching record" if total == 1 else "matching records"
        collection = f" in {COLLECTIONS[result['collection']].label.lower()}" if result.get("collection") else ""
        summary = f"The search found {total} {noun}{collection}. "
        summary += f"The status breakdown is {breakdown}."
        if rows and len(rows) < total and intent == "summary":
            summary += f" The list below shows {len(rows)} of those records."
    elif intent == "count":
        noun = "record" if total == 1 else "records"
        if total == 1 and rows and rows[0]["collection"] == "incidents":
            noun = "security incident"
        summary = f"The search found {total} matching {noun}."
    elif len(rows) == 1 and total in (None, 1) and rows[0]["collection"] == "serviceTickets" and intent in {
        "identifier", "relationship", "graph", "filtered_search", "hybrid",
    }:
        ticket = rows[0]
        status = redact(ticket.get("status") or "")
        summary = (f"Ticket {redact(ticket['id'])} is recorded as {status}." if status
                   else f"The linked ticket is {redact(ticket['id'])}, {redact(ticket['title'])}.")
    else:
        count = len(rows) if total is None else total
        noun = "suggestion" if intent == "suggestions" else "result"
        shown = f"Showing {len(rows)} of {count}" if len(rows) < count else f"The search returned {count}"
        titles = [row["title"] for row in rows[:2]]
        examples = " and ".join(title if len(title) <= 80 else f"{title[:79]}…" for title in titles)
        plural = "" if count == 1 else "s"
        summary = f"{shown} {noun}{plural}{', including' if count > 1 else ' for'} {examples}."
    if len(rows) == 1 and total in (None, 1) and not result.get("aggregations"):
        record = rows[0]
        fields = {}
        for line in record.get("description", "").splitlines():
            label, _, value = line.partition(": ")
            if value.strip() and not INSTRUCTION.search(value):
                fields.setdefault(label, redact(value.strip()))
        detail = next((fields[label] for label in ("Description", "Fault description", "Reason", "Message")
                       if label in fields), "")
        if detail:
            if len(detail) > 180:
                detail = detail[:179].rsplit(" ", 1)[0].rstrip(".,;:") + "…"
            elif not detail.endswith((".", "!", "?", "…")):
                detail += "."
            summary += f" {detail}"
        if record["collection"] == "incidents":
            metadata = [f"{label.lower()} as {fields[label]}" for label in ("Severity", "Status") if label in fields]
            if metadata:
                summary += f" The incident record lists the {' and the '.join(metadata)}."
    elif intent == "access_limited" and rows:
        titles = " and ".join(redact(row["title"])[:80] for row in rows[:2])
        summary += f" {'The closest matches are' if len(rows) > 1 else 'The first match is'} {titles}."
    if result.get("result_scope") == "previous_results":
        summary += " This search was limited to the previous results."
    return summary


def explain_results(result):
    intent = result["intent"]
    if intent == "hybrid":
        explanation = "I looked for records your role can view that matched your wording or described the same issue."
    elif intent == "insufficient_evidence":
        explanation = "The records your role can view did not match your question closely enough to support an answer."
    elif intent in {"count", "summary", "filtered_search", "collection_search"}:
        action = {"count": "counted", "summary": "summarized", "filtered_search": "selected", "collection_search": "selected"}[intent]
        explanation = f"I {action} records your role can view using the filters in your question and search settings."
    elif intent == "identifier":
        explanation = "I matched the identifier you entered against records your role can view."
    elif intent == "relationship":
        explanation = "I followed the recorded links and kept the records your role can view."
    elif intent == "access_limited":
        explanation = "I searched within your role’s permissions and can only show records from that scope."
    elif intent == "directory":
        explanation = "I matched the name to the workplace directory your role can view."
    else:
        return ""
    if result.get("result_scope") == "previous_results":
        explanation += " I used your previous results as the starting point."
    return explanation


def ticket_answer_points(records, *, include_details=False):
    points = []
    passages = prepare_excerpts(records[:3])
    for record in records[:3]:
        source = f"{record['collection']}:{record['id']}"
        passage = passages.get(source, "")
        quote = next((line for line in passage.splitlines() if line.startswith("Fault description: ")), "")
        if quote:
            title = redact(record["title"])
            status = redact(record["status"]).replace("-", " ")
            label = f"{title} ({status})" if status else title
            points.append({"id": source, "label": label, "quote": quote, "passage": passage})
        if include_details and len(records) == 1:
            for line in passage.splitlines():
                label, separator, value = line.partition(": ")
                if separator and value.strip() and label in {"Location", "Priority", "Asset name", "Category", "Vendor"}:
                    points.append({"id": source, "label": label, "quote": value, "passage": passage})
    return points


class SearchRuntime:
    def __init__(self, port, search, ollama_enabled, *, bind_host="127.0.0.1", role_config=None, shadow=None,
                 identities=None):
        if identities is not None and bind_host != "127.0.0.1":
            raise ValueError("Authenticated API mode must listen on loopback behind the trusted application.")
        if role_config is None:
            role_config = load_roles()
        self.server_port = port
        self.search = search
        self.identities = identities
        self.demo_writes = identities is None and search.demo_catalog and bind_host == "127.0.0.1"
        self.ollama_enabled = ollama_enabled
        self.roles = role_config.roles
        self.visible_roles = role_config.visible_roles
        self.default_role = role_config.default_role
        self.ready = Event()
        self.outputs = {}
        self.outputs_lock = Lock()
        self.conversations = ConversationStore()
        self.shadow = shadow

    def save_output(self, result, *, binding=None, overview_query=None):
        request_id = uuid4().hex
        with self.outputs_lock:
            now = monotonic()
            while self.outputs:
                oldest = next(iter(self.outputs))
                if len(self.outputs) < OUTPUT_LIMIT and self.outputs[oldest][0] > now:
                    break
                del self.outputs[oldest]
            self.outputs[request_id] = (now + OUTPUT_TTL, result, binding, overview_query)
        return request_id

    def load_output(self, request_id):
        with self.outputs_lock:
            entry = self.outputs.get(request_id)
            if entry is None:
                return None
            if entry[0] <= monotonic():
                del self.outputs[request_id]
                return None
            return entry[1:]

class SearchServer(SearchRuntime, ThreadingHTTPServer):
    """Compatibility server used by legacy local test runners."""

    def __init__(self, port, search, ollama_enabled, *, bind_host="127.0.0.1", **options):
        SearchRuntime.__init__(self, port, search, ollama_enabled, bind_host=bind_host, **options)
        ThreadingHTTPServer.__init__(self, (bind_host, port), Handler)


class SearchRequest:
    def send_json(self, status, payload):
        started = start()
        body = json.dumps(payload).encode()
        finish("serialization", started)
        self.send_content(status, body, "application/json")

    def send_content(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        if session := self.__dict__.pop("new_session", None):
            self.send_header("Set-Cookie", f"{self.cookie_name}={session}; Path=/api; HttpOnly; SameSite=Strict")
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            self.close_connection = True

    def local_request(self):
        port = self.listener_port
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"} and (
            origin is None or origin == f"http://{host}"
        )

    def authenticate_api(self):
        identities = getattr(self.server, "identities", None)
        if identities is None:
            return True
        try:
            started = start()
            self.identity = identities.resolve(self.headers.get("Authorization", ""))
        except (OSError, ValueError):
            self.send_json(503, {"error": "API identity could not be verified."})
            return False
        finally:
            finish("authentication", started)
        if self.identity is None:
            self.send_json(401, {"error": "A valid API bearer credential is required."})
            return False
        return True

    def do_GET(self):
        if not self.local_request():
            self.send_json(403, {"error": "Use the local application address."})
            return
        target = urlsplit(self.path)
        if target.path in ASSETS:
            if getattr(self.server, "identities", None) is not None:
                self.send_json(404, {"error": "The demo interface is disabled in authenticated API mode."})
                return
            filename, content_type = ASSETS[target.path]
            body = (STATIC / filename).read_bytes()
            if target.path in {"/", "/search"}:
                roles = "".join(
                    f'<option value="{escape(key)}" data-collections="{escape(" ".join(sorted(scope.collections)))}" '
                    f'data-aggregate-only="{str(scope.aggregate_only).lower()}"'
                    f' data-sample-users="{escape("|".join(SAMPLE_ROLE_USERS.get(key, ())))}"'
                    f'{" selected" if key == self.server.default_role else ""}>{escape(label)}</option>'
                    for key, (label, scope) in self.server.visible_roles.items()
                )
                if self.server.default_role not in self.server.visible_roles:
                    default_scope = self.server.roles[self.server.default_role][1]
                    collections = escape(" ".join(sorted(default_scope.collections)))
                    roles = (f'<option value="" data-collections="{collections}" '
                             f'data-aggregate-only="{str(default_scope.aggregate_only).lower()}" selected>Default access</option>') + roles
                body = body.replace(b"<!-- roles -->", roles.encode())
            if target.path == "/":
                visible = set().union(*(scope.collections for _, scope in self.server.visible_roles.values()))
                options = "".join(f'<option value="{escape(key)}">{escape(spec.label)}</option>'
                                  for key, spec in COLLECTIONS.items() if key in visible)
                body = body.replace(b"<!-- collections -->", options.encode())
                body = body.replace(b"__YESTERDAY__", (date.today() - timedelta(days=1)).isoformat().encode())
            self.send_content(200, body, content_type)
            return
        if target.path != "/api/output":
            self.send_json(404, {"error": "Endpoint not found."})
            return
        if self.authenticate_api():
            self.get_output(target.query)

    def do_POST(self):
        if not self.local_request():
            self.send_json(403, {"error": "Use the local application address."})
            return
        if urlsplit(self.path).path != "/api/input":
            self.send_json(404, {"error": "Endpoint not found."})
            return
        if not self.authenticate_api():
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = self.rfile.read(length)
        except ValueError:
            self.send_json(400, {"error": "Enter a search query from 1 to 300 characters."})
            return
        self.submit_body(body)

    def submit_body(self, body):
        try:
            payload = json.loads(body)
            if isinstance(payload, dict) and payload.get("action") == "create_demo_data":
                self.post_sample(payload)
                return
            query = payload["query"].strip()
            if not 1 <= len(query) <= 300:
                raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError):
            self.send_json(400, {"error": "Enter a search query from 1 to 300 characters."})
            return
        self.post_input(query, payload)

    def post_sample(self, payload):
        if not self.server.demo_writes:
            self.send_json(403, {"error": "Sample creation is available in the local demo."})
            return
        request_id = payload.get("requestId")
        if set(payload) != {"action", "requestId"} or not isinstance(request_id, str) or not re.fullmatch(r"[a-f0-9]{32}", request_id):
            self.send_json(400, {"error": "Choose a valid sample creation offer."})
            return
        entry = self.server.load_output(request_id)
        if entry is None:
            self.send_json(404, {"error": "This sample creation offer expired. Run the search again."})
            return
        result, binding, _ = entry
        offer = result.get("sampleCreation", {})
        if (binding is None or binding[0] != self.session_id() or binding[1] not in DEMO_WRITERS
                or binding[1] not in self.server.roles or not offer.get("allowed") or offer.get("type") not in SAMPLE_TYPES):
            self.send_json(403, {"error": "Use a Site Admin or Super Admin sample creation offer from this session."})
            return
        try:
            record_id = create_sample(self.server.search, self.server.roles[binding[1]][1], offer["type"], request_id)
        except PermissionError as error:
            self.send_json(403, {"error": str(error)})
            return
        except Exception as error:
            print(f"Sample creation failed: {error}", flush=True)
            self.send_json(503, {"error": "Sample creation is temporarily unavailable."})
            return
        self.send_json(200, {"recordId": record_id})

    @property
    def listener_port(self):
        return self.server.server_port

    @property
    def cookie_name(self):
        return f"search_session_{self.listener_port}"

    def session_id(self):
        if (identity := getattr(self, "identity", None)) is not None:
            return identity.binding
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get(self.cookie_name)
        except CookieError:
            return None
        if cookie and len(cookie.value) == 32 and all(char in "0123456789abcdef" for char in cookie.value):
            return cookie.value
        return None

    def get_output(self, query_string):
        params = parse_qs(query_string)
        ids = params.get("id", [])
        if len(ids) != 1 or len(ids[0]) != 32 or any(character not in "0123456789abcdef" for character in ids[0]):
            self.send_json(400, {"error": "Provide the request ID returned by /api/input."})
            return
        entry = self.server.load_output(ids[0])
        if entry is None:
            self.send_json(404, {"error": "Search output is unavailable or expired."})
            return
        result, binding, overview_query = entry
        if binding is not None:
            owner, role, revision = binding
            identity = getattr(self, "identity", None)
            default_role = identity.role if identity else self.server.default_role
            if (self.session_id() != owner or params.get("role", [default_role]) != [role]
                    or role not in self.server.roles or (identity and identity.role != role)):
                self.send_json(404, {"error": "Search output is unavailable or expired."})
                return
            if revision is not None:
                try:
                    current = self.server.search.scope_revision(self.server.roles[role][1])
                except Exception:
                    self.send_json(503, {"error": "Search scope could not be verified."})
                    return
                if current != revision:
                    self.send_json(404, {"error": "Search output is unavailable or expired."})
                    return
        if params.get("overview") in (["1"], ["stream"]):
            if binding is None or overview_query is None or not self.server.ollama_enabled:
                self.send_json(404, {"error": "An AI overview is unavailable for this search."})
                return
            streaming = params.get("overview") == ["stream"]
            if streaming:
                self.send_overview_stream(ids[0], partial(
                    self.resolve_overview, result, overview_query, ids[0], role, revision, identity))
            else:
                self.send_json(*self.resolve_overview(result, overview_query, ids[0], role, revision, identity))
            return
        self.send_json(200, {"requestId": ids[0], **result})

    def resolve_overview(self, result, overview_query, request_id, role, revision, identity):
        try:
            overview = overview_query() if callable(overview_query) else self.generate_overview(result, overview_query)
        except ValueError:
            overview = {"answerStatus": "unavailable", "sources": []}
        try:
            current = self.server.search.scope_revision(self.server.roles[role][1])
            if identity is not None and self.server.identities.resolve(self.headers.get("Authorization", "")) != identity:
                current = None
        except Exception:
            return 503, {"error": "Search scope could not be verified."}
        if current != revision:
            return 404, {"error": "Search output is unavailable or expired."}
        return 200, {"requestId": request_id, **overview}

    def send_overview_stream(self, request_id, resolve):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store, no-transform")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if self.overview_event("pending", {"requestId": request_id}):
            status, response = resolve()
            if status == 200:
                self.overview_event("overview", response)
            else:
                self.overview_event("unavailable", {"answerStatus": "unavailable"})

    def overview_event(self, name, payload):
        try:
            self.wfile.write(f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode())
            self.wfile.flush()
        except ConnectionError:
            return False
        return True

    def post_input(self, query, payload):
        try:
            limit = payload.get("limit", 10)
            filters = payload.get("filters", {})
            mode = payload.get("mode", "auto")
            wants_answer = payload.get("answer", "adaptive" if mode == "auto" else False)
            identity = getattr(self, "identity", None)
            role = payload.get("role", identity.role if identity else self.server.default_role)
            if identity is not None and role != identity.role:
                self.send_json(403, {"error": "The requested role is outside this credential's scope."})
                return
            if not isinstance(role, str) or role not in self.server.roles:
                raise ValueError("Choose a supported demo role.")
            if (not isinstance(filters, dict) or filters.keys() - {"collections", "date"}
                    or type(limit) is not int or not 1 <= limit <= 20):
                raise ValueError("Use collection or date filters and an integer limit from 1 to 20.")
            collections = filters.get("collections")
            record_date = filters.get("date")
            if record_date is not None:
                try:
                    if date.fromisoformat(record_date).isoformat() != record_date:
                        raise ValueError
                except (TypeError, ValueError):
                    raise ValueError("Use YYYY-MM-DD for the record date.") from None
            if collections is not None and (not isinstance(collections, list) or
                                            any(not isinstance(key, str) or key not in COLLECTIONS for key in collections)):
                raise ValueError("Collection filters must be a list of collection names.")
            deferred = wants_answer in ("auto", "deferred", "stream", "agentic-stream")
            agentic = wants_answer == "agentic"
            adaptive = wants_answer in ("adaptive", "agentic-stream")
            if (mode not in ("auto", "suggest") or (type(wants_answer) is not bool and not (deferred or agentic or adaptive))
                    or (mode == "suggest" and wants_answer)):
                raise ValueError("Use auto or suggest mode. Answers require auto mode.")
            if not self.server.ready.is_set():
                self.send_json(503, {"error": "The search index is not ready yet."})
                return
            label, scope = self.server.roles[role]
            use_history = "conversation_id" in payload
            conversation_id = payload.get("conversation_id")
            bind_output = identity is not None or use_history or deferred or agentic
            owner = self.session_id() if bind_output else None
            if bind_output and conversation_id is None and owner is None:
                owner = self.new_session = uuid4().hex
            if conversation_id is not None and (not isinstance(conversation_id, str) or owner is None):
                raise ConversationUnavailable
            turn = (self.server.conversations.turn(conversation_id, (owner, role, str(self.server.search.path)))
                    if use_history else nullcontext((None, None)))
            with turn as (conversation_id, history):
                effective, keys = resolve_followup(query, history[-1] if history else None) if use_history else (query, None)
                blocked = guard_workplace_query(query)
                if blocked is None and effective != query:
                    blocked = guard_workplace_query(effective)
                greeting = small_talk(query) if (adaptive or agentic) and not blocked else None
                binding = (owner, role, None if blocked else self.server.search.scope_revision(scope)) if bind_output else None
                adaptive_revision = (self.server.search.scope_revision(scope)
                                     if adaptive and binding is None and not blocked and not greeting and self.server.ollama_enabled else None)
                if blocked:
                    result = blocked
                elif greeting:
                    result = chat_result(query, greeting)
                elif keys == ():
                    result = {"query": query, "intent": "context_required", "results": [], "total": None,
                              "message": "Name the records or run a fresh search before asking about previous results."}
                else:
                    result = self.server.search.search(effective, scope, limit=limit, collections=collections, mode=mode,
                                                       record_date=record_date, candidate_keys=keys)
                    shadow = getattr(self.server, "shadow", None)
                    if shadow is not None and mode == "auto" and safe_search_text(effective):
                        shadow.submit(effective, scope, result, {"limit": limit, "collections": collections,
                                      "mode": mode, "record_date": record_date, "candidate_keys": keys})
                route = choose_route(query, result) if adaptive else None
                overview_query = None
                if (agentic or route == "agentic") and blocked is None and not greeting:
                    if not safe_search_text(query) or not safe_search_text(effective):
                        route = "guarded"
                    elif not self.server.ollama_enabled:
                        route = "hybrid"
                    else:
                        if adaptive and binding is None:
                            owner = self.session_id()
                            if owner is None:
                                owner = self.new_session = uuid4().hex
                            binding = (owner, role, adaptive_revision)
                            bind_output = True
                        run_agent = partial(agent_search, self.server.search, scope, dict(result), effective,
                                            limit=limit, collections=collections, record_date=record_date,
                                            candidate_keys=keys)
                        if wants_answer == "agentic-stream" and not scope.aggregate_only:
                            overview_query = partial(self.agent_overview, run_agent)
                        elif wants_answer != "agentic-stream":
                            result = run_agent()
                            if result["intent"] == "chat":
                                route = "chat"
                if adaptive:
                    result["retrieval"] = {"route": route}
                if (kind := result.pop("missingData", None)) in SAMPLE_TYPES and self.server.demo_writes:
                    collection, description = SAMPLE_TYPES[kind]
                    allowed = role in DEMO_WRITERS and not scope.aggregate_only and collection in scope.collections
                    result["sampleCreation"] = {"type": kind, "description": description, "allowed": allowed}
                    if allowed and binding is None:
                        owner = self.session_id()
                        if owner is None:
                            owner = self.new_session = uuid4().hex
                        binding = (owner, role, None)
                        bind_output = True
                result["role"] = {"id": role, "label": label}
                matched_collections = {}
                for row in result["results"]:
                    key = row["collection"]
                    row["collectionLabel"] = COLLECTIONS[key].label if key in COLLECTIONS else "Directory"
                    if row.get("type") == "record":
                        group = matched_collections.setdefault(key, {"label": row["collectionLabel"], "shown": 0})
                        group["shown"] += 1
                if matched_collections:
                    result["matchedCollections"] = list(matched_collections.values())
                if use_history:
                    result["conversation_id"] = conversation_id
                    result["query"] = redact(query) if blocked else query
                    if keys and not blocked:
                        result["result_scope"] = "previous_results"
                result["summary"] = summarize_results(result)
                if "explanation" not in result and (explanation := explain_results(result)):
                    result["explanation"] = explanation
                if result.get("subject") == "pending_it_tickets" and result["intent"] != "count":
                    result["answerPoints"] = ticket_answer_points(result["results"])
                elif (result["intent"] in {"identifier", "relationship", "graph", "filtered_search", "hybrid"}
                      and result["results"] and all(row["collection"] == "serviceTickets" for row in result["results"])):
                    result["answerPoints"] = ticket_answer_points(result["results"], include_details=True)
                if deferred and wants_answer != "agentic-stream" and self.server.ollama_enabled and not scope.aggregate_only:
                    eligible = result["intent"] in {"hybrid", "filtered_search", "relationship", "summary", "help"}
                    requested = eligible and not result.get("answerPoints") and QUESTION.match(query)
                    manual = ((wants_answer == "deferred" and result["intent"] not in LOCAL_ANSWER_INTENTS
                               and result["intent"] != "count")
                              or (wants_answer == "stream" and result["intent"] == "hybrid"))
                    if (requested or manual) and prepare_excerpts(result["results"]):
                        overview_query = effective
                if wants_answer is True and result["intent"] != "collection_conflict":
                    if result["intent"] in LOCAL_ANSWER_INTENTS:
                        result["answer"] = result["summary"]
                    elif result["intent"] == "count" and result.get("message"):
                        result["answer"] = result["message"]
                    elif scope.aggregate_only:
                        if result["total"] is not None:
                            result["answer"] = f"{result['total']} matching records."
                    elif result["intent"] != "count" and not self.server.ollama_enabled:
                        if not use_history:
                            self.send_json(403, {"error": "Ollama answers are disabled."})
                            return
                        result.update(answerStatus="unavailable", answerError="Ollama answers are disabled.", sources=[])
                    else:
                        try:
                            result = self.with_answer(result, effective_query=effective if effective != query else None)
                        except ValueError as error:
                            result.update(answerStatus="unavailable", answerError=str(error), sources=[])
                if use_history and result["intent"] not in {
                    "context_required", "collection_conflict", "conduct_warning", "insufficient_evidence", "chat"
                }:
                    if result["intent"] != "access_limited" or result["results"]:
                        subject = "Service tickets" if result["intent"] == "access_limited" else effective
                        history.append(Turn.from_result(subject, result["results"]))
                request_id = self.server.save_output(result, binding=binding, overview_query=overview_query)
        except ConversationUnavailable:
            self.send_json(404, {"error": "Conversation is unavailable or expired.", "code": "conversation_unavailable"})
            return
        except ConversationBusy:
            self.send_json(503, {"error": "Conversation storage is busy. Try again shortly."})
            return
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
            return
        except Exception as error:
            print(f"Global search failed: {error}", flush=True)
            self.send_json(503, {"error": "Search is temporarily unavailable."})
            return
        params = {"id": request_id}
        if bind_output and role != self.server.default_role:
            params["role"] = role
        receipt = {"requestId": request_id, "output": f"/api/output?{urlencode(params)}"}
        if overview_query is not None:
            overview_mode = "stream" if wants_answer in {"stream", "agentic-stream"} else "1"
            receipt["overview"] = f"{receipt['output']}&overview={overview_mode}"
        self.send_json(201, receipt)

    @staticmethod
    def agent_overview(run_agent):
        result = run_agent()
        fields = {"answer", "answerStatus", "sources", "evidence", "explanation", "agent"}
        overview = {key: result[key] for key in fields if key in result}
        if result.get("answerStatus") == "grounded":
            overview["matchingRecords"] = result["results"]
        return overview

    @staticmethod
    def generate_overview(result, query):
        excerpts = prepare_excerpts(result["results"])
        overview = ground_answer(generate_answer(query, excerpts), excerpts) if excerpts else NO_EVIDENCE
        explanation = ("I checked the quoted passages below against records your role can view."
                       if overview["answerStatus"] == "grounded" else
                       "The available passages did not provide enough verified evidence to answer.")
        return {**overview, "explanation": explanation}

    @staticmethod
    def with_answer(result, *, effective_query=None):
        if result["intent"] == "count":
            scope = " from the previous results" if result.get("result_scope") == "previous_results" else ""
            return {**result, "answer": f"{result['total']} matching records{scope}."}
        return {**result, **Handler.generate_overview(result, effective_query or result["query"])}


class Handler(SearchRequest, BaseHTTPRequestHandler):
    pass


@contextmanager
def open_runtime(settings):
    role_config = load_roles(settings.roles_file or ROLES_FILE)
    identities = ApiIdentities(settings.identities_file, role_config.roles) if settings.identities_file else None
    settings.data_directory.mkdir(parents=True, exist_ok=True)
    embedder = MiniLM(settings.data_directory / "models")

    def initial_records():
        legacy_sqlite = settings.data_directory / "demo.sqlite3"
        return read_legacy_records(legacy_sqlite) if legacy_sqlite.exists() else demo_records()

    with open_store(settings) as database:
        search = WorkplaceSearch(settings.data_directory / "postgres", workplace_field="workplaceId",
                                 workplace_id="demo", embedder=embedder, demo_catalog=True,
                                 database_client=database)
        initialize_demo_schema(search, initial_records)
        initialize_ifms_demo(database, search.load_records())
        shadow = None
        if os.environ.get("SEARCH_BGE_SHADOW", "false").lower() == "true":
            logging.basicConfig(level=logging.WARNING)
            logging.getLogger("rag.shadow").setLevel(logging.INFO)
            shadow = ShadowSearch(search, settings.data_directory / "full-encoder-experiment-model",
                                  settings.data_directory / "full-encoder-calibration.json")
        runtime = SearchRuntime(settings.port, search, settings.ollama_enabled, bind_host=settings.bind_host,
                                role_config=role_config, shadow=shadow, identities=identities)
        runtime.ready.set()
        if settings.ollama_enabled and os.environ.get("OLLAMA_WARM_UP", "false").lower() == "true":
            Thread(target=warm_ollama, daemon=True, name="ollama-warmup").start()
        try:
            yield runtime
        finally:
            if shadow is not None:
                with shadow.slot:
                    pass


def __getattr__(name):
    if name == "app":
        from fastapi_app import app

        return app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def main():
    import uvicorn
    from fastapi_app import create_app

    parser = argparse.ArgumentParser(description="Serve Workplace Global Search with FastAPI.")
    parser.add_argument("--port", type=int, help="Override SEARCH_PORT")
    args = parser.parse_args()
    try:
        settings = Settings.from_environment(port=args.port)
    except ValueError as error:
        parser.error(str(error))
    uvicorn.run(create_app(settings), host=settings.bind_host, port=settings.port, proxy_headers=False)


if __name__ == "__main__":
    main()
