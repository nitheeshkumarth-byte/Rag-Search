"""Serve the two-endpoint Workplace Global Search demo."""

import argparse
from contextlib import nullcontext
from datetime import date, timedelta
from hashlib import sha256
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

from rag.config import Settings
from rag.conversation import ConversationBusy, ConversationStore, ConversationUnavailable, Turn, resolve_followup
from rag.demo import DEMO_ROLES, seed_global_demo
from rag.generate import generate_answer
from rag.guardrails import NO_EVIDENCE, ground_answer, prepare_excerpts
from rag.minilm_l12 import BGESmall, MiniLML12
from rag.recipe_box import RECIPE_ROLES, RecipeBoxSearch
from rag.recipe_plan import RecipePlanner
from rag.schema_registry import COLLECTIONS
from rag.search import MiniLM, WorkplaceSearch


OUTPUT_TTL = 300
OUTPUT_LIMIT = 128
STATIC = Path(__file__).with_name("rag") / "static"
ASSETS = {"/": ("index.html", "text/html"), "/search.css": ("search.css", "text/css"),
          "/search.js": ("search.js", "text/javascript")}


class SearchServer(ThreadingHTTPServer):
    def __init__(self, port, search, groq_enabled, *, recipe_box=False, bind_host="127.0.0.1"):
        super().__init__((bind_host, port), Handler)
        self.search = search
        self.groq_enabled = groq_enabled
        self.recipe_box = recipe_box
        self.roles = RECIPE_ROLES if recipe_box else DEMO_ROLES
        self.ready = Event()
        self.outputs = {}
        self.outputs_lock = Lock()
        self.conversations = ConversationStore()

    def save_output(self, result, *, binding=None):
        request_id = uuid4().hex
        with self.outputs_lock:
            now = monotonic()
            while self.outputs:
                oldest = next(iter(self.outputs))
                if len(self.outputs) < OUTPUT_LIMIT and self.outputs[oldest][0] > now:
                    break
                del self.outputs[oldest]
            self.outputs[request_id] = (now + OUTPUT_TTL, result, binding)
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

    def refresh(self):
        try:
            self.search.refresh()
        except Exception as error:
            print(f"Index refresh failed: {error}", flush=True)
        else:
            self.ready.set()


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status, payload):
        self.send_content(status, json.dumps(payload).encode(), "application/json")

    def send_content(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        if session := self.__dict__.pop("new_session", None):
            self.send_header("Set-Cookie", f"{self.cookie_name}={session}; Path=/api; HttpOnly; SameSite=Strict")
        self.end_headers()
        self.wfile.write(body)

    def local_request(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        return host in {f"127.0.0.1:{port}", f"localhost:{port}"} and (
            origin is None or origin == f"http://{host}"
        )

    def do_GET(self):
        if not self.local_request():
            self.send_json(403, {"error": "Use the local application address."})
            return
        target = urlsplit(self.path)
        if target.path in ASSETS:
            filename, content_type = ASSETS[target.path]
            body = (STATIC / filename).read_bytes()
            if target.path == "/":
                visible = set().union(*(scope.collections for _, scope in self.server.roles.values()))
                options = "".join(f'<option value="{escape(key)}">{escape(spec.label)}</option>'
                                  for key, spec in COLLECTIONS.items() if key in visible)
                roles = "".join(f'<option value="{key}" data-collections="{escape(" ".join(sorted(scope.collections)))}">'
                                f'{escape(label)}</option>' for key, (label, scope) in self.server.roles.items())
                body = body.replace(b"<!-- collections -->", options.encode())
                body = body.replace(b"<!-- roles -->", roles.encode()).replace(
                    b"__YESTERDAY__", (date.today() - timedelta(days=1)).isoformat().encode())
                if self.server.recipe_box:
                    body = (body.replace(b'<body>', b'<body class="recipe-box">')
                            .replace(b"Workplace Search Demo", b"Recipe Box Search")
                            .replace(b"WORKPLACE OPERATIONS / SEARCH DEMO", b"RECIPE BOX / LIVE CATALOG")
                            .replace(b"Search the workplace", b"Search Recipe Box")
                            .replace(b"Test searches and compare access across synthetic workplace roles.",
                                     b"Find public recipes by title or ingredient.")
                            .replace(b'value="Pending gate passes"', b'value="Chocolate and vanilla"'))
            self.send_content(200, body, content_type)
            return
        if target.path != "/api/output":
            self.send_json(404, {"error": "Endpoint not found."})
            return
        self.get_output(target.query)

    def do_POST(self):
        if not self.local_request():
            self.send_json(403, {"error": "Use the local application address."})
            return
        if urlsplit(self.path).path != "/api/input":
            self.send_json(404, {"error": "Endpoint not found."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            query = payload["query"].strip()
            if not 1 <= len(query) <= 300:
                raise ValueError
        except (AttributeError, KeyError, TypeError, ValueError):
            self.send_json(400, {"error": "Enter a search query from 1 to 300 characters."})
            return
        self.post_input(query, payload)

    @property
    def cookie_name(self):
        return f"search_session_{self.server.server_port}"

    def session_id(self):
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
        result, binding = entry
        if binding is not None:
            owner, role, revision = binding
            if self.session_id() != owner or params.get("role", ["operator"]) != [role] or role not in self.server.roles:
                self.send_json(404, {"error": "Search output is unavailable or expired."})
                return
            try:
                current = self.server.search.scope_revision(self.server.roles[role][1])
            except Exception:
                self.send_json(503, {"error": "Search scope could not be verified."})
                return
            if current != revision:
                self.send_json(404, {"error": "Search output is unavailable or expired."})
                return
        self.send_json(200, {"requestId": ids[0], **result})

    def post_input(self, query, payload):
        try:
            limit = payload.get("limit", 10)
            filters = payload.get("filters", {})
            mode = payload.get("mode", "auto")
            wants_answer = payload.get("answer", False)
            role = payload.get("role", "operator")
            if not isinstance(role, str) or role not in self.server.roles:
                raise ValueError("Choose a supported demo role.")
            allowed_filters = {"collections", "date", "record_ids"} if getattr(self.server, "recipe_box", False) else {"collections", "date"}
            if not isinstance(filters, dict) or filters.keys() - allowed_filters or type(limit) is not int:
                raise ValueError("Use collection or date filters and an integer limit from 1 to 20.")
            recipe_ids = filters.get("record_ids")
            if recipe_ids is not None and (not isinstance(recipe_ids, list) or len(recipe_ids) > 20 or
                                            any(type(recipe_id) is not int or recipe_id < 1 for recipe_id in recipe_ids)):
                raise ValueError("Record IDs must be a list of up to 20 positive recipe IDs.")
            collections = filters.get("collections")
            record_date = filters.get("date")
            if record_date is not None:
                try:
                    if date.fromisoformat(record_date).isoformat() != record_date:
                        raise ValueError
                except (TypeError, ValueError):
                    raise ValueError("Use YYYY-MM-DD for the record date.") from None
            if collections is not None and (not isinstance(collections, list) or
                                            any(not isinstance(key, str) for key in collections)):
                raise ValueError("Collection filters must be a list of collection names.")
            if mode not in ("auto", "suggest") or type(wants_answer) is not bool or (mode == "suggest" and wants_answer):
                raise ValueError("Use auto or suggest mode. Answers require auto mode.")
            if not self.server.ready.is_set():
                self.send_json(503, {"error": "The search index is not ready yet."})
                return
            label, scope = self.server.roles[role]
            use_history = "conversation_id" in payload
            conversation_id = payload.get("conversation_id")
            owner = self.session_id() if use_history else None
            if use_history and conversation_id is None and owner is None:
                owner = self.new_session = uuid4().hex
            if conversation_id is not None and (not isinstance(conversation_id, str) or owner is None):
                raise ConversationUnavailable
            turn = (self.server.conversations.turn(conversation_id, (owner, role, str(self.server.search.source)))
                    if use_history else nullcontext((None, None)))
            with turn as (conversation_id, history):
                effective, keys = resolve_followup(query, history[-1] if history else None) if use_history else (query, None)
                binding = (owner, role, self.server.search.scope_revision(scope)) if use_history else None
                if keys == ():
                    result = {"query": query, "intent": "context_required", "results": [], "total": None,
                              "message": "Name the records or run a fresh search before asking about previous results."}
                else:
                    candidates = keys
                    if recipe_ids is not None:
                        filtered_keys = {json.dumps(["recipes", recipe_id]) for recipe_id in recipe_ids}
                        candidates = filtered_keys if keys is None else filtered_keys.intersection(keys)
                    result = self.server.search.search(effective, scope, limit=limit, collections=collections, mode=mode,
                                                       record_date=record_date, candidate_keys=candidates)
                result["role"] = {"id": role, "label": label}
                if use_history:
                    result["conversation_id"] = conversation_id
                    result["query"] = query
                    if keys:
                        result["result_scope"] = "previous_results"
                if wants_answer:
                    if result["intent"] != "count" and not self.server.groq_enabled:
                        if not use_history:
                            self.send_json(403, {"error": "Groq answers are disabled."})
                            return
                        result.update(answerStatus="unavailable", answerError="Groq answers are disabled.", sources=[])
                    else:
                        try:
                            result = self.with_answer(result, effective_query=effective if effective != query else None)
                        except ValueError as error:
                            result.update(answerStatus="unavailable", answerError=str(error), sources=[])
                if use_history and result["intent"] != "context_required":
                    history.append(Turn.from_result(effective, result["results"]))
                request_id = self.server.save_output(result, binding=binding)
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
        if use_history and role != "operator":
            params["role"] = role
        self.send_json(201, {"requestId": request_id, "output": f"/api/output?{urlencode(params)}"})

    @staticmethod
    def with_answer(result, *, effective_query=None):
        if result["intent"] == "count":
            scope = " from the previous results" if result.get("result_scope") == "previous_results" else ""
            return {**result, "answer": f"{result['total']} matching records{scope}."}
        excerpts = prepare_excerpts(result["results"])
        answer = ground_answer(generate_answer(effective_query or result["query"], excerpts), excerpts) if excerpts else NO_EVIDENCE
        return {**result, **answer}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, help="Override SEARCH_PORT")
    parser.add_argument("--enable-groq", action="store_true", help="Allow explicit answers using GROQ_API_KEY")
    parser.add_argument("--recipe-box-url", help="Read the public catalog from a running Recipe Box origin")
    args = parser.parse_args()
    try:
        settings = Settings.from_environment(port=args.port, enable_groq=args.enable_groq)
    except ValueError as error:
        parser.error(str(error))

    settings.data_directory.mkdir(parents=True, exist_ok=True)
    embedder = MiniLM(settings.data_directory / "models")
    recipe_box_url = args.recipe_box_url or settings.recipe_box_url
    if recipe_box_url:
        folder = settings.data_directory / ("recipe-box-" + sha256(recipe_box_url.encode()).hexdigest()[:12])
        folder.mkdir(exist_ok=True)
        try:
            index_name = "search-v2.sqlite3"
            if settings.recipe_embedding_model == "all-MiniLM-L12-v2":
                embedder = MiniLML12(settings.data_directory / "models")
                index_name = "search-l12.sqlite3"
            elif settings.recipe_embedding_model == "bge-small-en-v1.5":
                embedder = BGESmall(settings.data_directory / "models")
                index_name = "search-bge-small.sqlite3"
            search = RecipeBoxSearch(recipe_box_url, folder / "catalog.sqlite3", folder / index_name,
                                     embedder=embedder, planner=RecipePlanner(provider=settings.recipe_query_provider,
                                                                              ollama_model=settings.recipe_ollama_model))
        except ValueError as error:
            parser.error(str(error))
    else:
        database = settings.data_directory / "demo.sqlite3"
        seed_global_demo(database)
        search = WorkplaceSearch(database, settings.data_directory / "search.sqlite3", workplace_field="workplaceId",
                                 workplace_id="demo", embedder=embedder, demo_catalog=True)
    stop = Event()
    with SearchServer(settings.port, search, settings.groq_enabled, recipe_box=bool(recipe_box_url),
                      bind_host=settings.bind_host) as server:
        def update_index():
            while not stop.is_set():
                server.refresh()
                stop.wait(300 if recipe_box_url else 5)

        Thread(target=update_index, daemon=True).start()
        print(f"Workplace Global Search API listening on http://{settings.bind_host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()


if __name__ == "__main__":
    main()
