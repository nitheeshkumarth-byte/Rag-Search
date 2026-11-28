"""Serve the two-endpoint Workplace Global Search demo."""

import argparse
from datetime import date, timedelta
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from rag.config import Settings
from rag.demo import DEMO_ROLES, seed_global_demo
from rag.generate import generate_answer
from rag.guardrails import NO_EVIDENCE, ground_answer, prepare_excerpts
from rag.schema_registry import COLLECTIONS
from rag.search import MiniLM, WorkplaceSearch


OUTPUT_TTL = 300
OUTPUT_LIMIT = 128
STATIC = Path(__file__).with_name("static")
ASSETS = {"/": ("index.html", "text/html"), "/search.css": ("search.css", "text/css"),
          "/search.js": ("search.js", "text/javascript")}


class SearchServer(ThreadingHTTPServer):
    def __init__(self, port, search, groq_enabled):
        super().__init__(("127.0.0.1", port), Handler)
        self.search = search
        self.groq_enabled = groq_enabled
        self.ready = Event()
        self.outputs = {}
        self.outputs_lock = Lock()

    def save_output(self, result):
        request_id = uuid4().hex
        with self.outputs_lock:
            now = monotonic()
            while self.outputs:
                oldest = next(iter(self.outputs))
                if len(self.outputs) < OUTPUT_LIMIT and self.outputs[oldest][0] > now:
                    break
                del self.outputs[oldest]
            self.outputs[request_id] = (now + OUTPUT_TTL, result)
        return request_id

    def load_output(self, request_id):
        with self.outputs_lock:
            entry = self.outputs.get(request_id)
            if entry is None:
                return None
            if entry[0] <= monotonic():
                del self.outputs[request_id]
                return None
            return entry[1]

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
                options = "".join(f'<option value="{escape(key)}">{escape(spec.label)}</option>'
                                  for key, spec in COLLECTIONS.items())
                roles = "".join(f'<option value="{key}" data-collections="{escape(" ".join(sorted(scope.collections)))}">'
                                f'{escape(label)}</option>' for key, (label, scope) in DEMO_ROLES.items())
                body = body.replace(b"<!-- collections -->", options.encode())
                body = body.replace(b"<!-- roles -->", roles.encode()).replace(
                    b"__YESTERDAY__", (date.today() - timedelta(days=1)).isoformat().encode())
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

    def get_output(self, query_string):
        ids = parse_qs(query_string).get("id", [])
        if len(ids) != 1 or len(ids[0]) != 32 or any(character not in "0123456789abcdef" for character in ids[0]):
            self.send_json(400, {"error": "Provide the request ID returned by /api/input."})
            return
        result = self.server.load_output(ids[0])
        if result is None:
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
            if not isinstance(role, str) or role not in DEMO_ROLES:
                raise ValueError("Choose a supported demo role.")
            if not isinstance(filters, dict) or filters.keys() - {"collections", "date"} or type(limit) is not int:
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
                                            any(not isinstance(key, str) for key in collections)):
                raise ValueError("Collection filters must be a list of collection names.")
            if mode not in ("auto", "suggest") or type(wants_answer) is not bool or (mode == "suggest" and wants_answer):
                raise ValueError("Use auto or suggest mode. Answers require auto mode.")
            if not self.server.ready.is_set():
                self.send_json(503, {"error": "The search index is not ready yet."})
                return
            label, scope = DEMO_ROLES[role]
            result = self.server.search.search(query, scope, limit=limit, collections=collections, mode=mode,
                                               record_date=record_date)
            result["role"] = {"id": role, "label": label}
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
            return
        except Exception as error:
            print(f"Global search failed: {error}", flush=True)
            self.send_json(503, {"error": "Search is temporarily unavailable."})
            return
        if wants_answer and result["intent"] != "count" and not self.server.groq_enabled:
            self.send_json(403, {"error": "Groq answers are disabled."})
            return
        if wants_answer:
            try:
                result = self.with_answer(result)
            except ValueError as error:
                result = {**result, "answerStatus": "unavailable", "answerError": str(error), "sources": []}
        request_id = self.server.save_output(result)
        self.send_json(201, {"requestId": request_id, "output": f"/api/output?id={request_id}"})

    @staticmethod
    def with_answer(result):
        if result["intent"] == "count":
            return {**result, "answer": f"{result['total']} matching records."}
        excerpts = prepare_excerpts(result["results"])
        answer = ground_answer(generate_answer(result["query"], excerpts), excerpts) if excerpts else NO_EVIDENCE
        return {**result, **answer}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, help="Override SEARCH_PORT")
    parser.add_argument("--enable-groq", action="store_true", help="Allow explicit answers using GROQ_API_KEY")
    args = parser.parse_args()
    try:
        settings = Settings.from_environment(port=args.port, enable_groq=args.enable_groq)
    except ValueError as error:
        parser.error(str(error))

    settings.data_directory.mkdir(parents=True, exist_ok=True)
    database = settings.data_directory / "demo.sqlite3"
    seed_global_demo(database)
    search = WorkplaceSearch(database, settings.data_directory / "search.sqlite3", workplace_field="workplaceId",
                             workplace_id="demo", embedder=MiniLM(settings.data_directory / "models"), demo_catalog=True)
    stop = Event()
    with SearchServer(settings.port, search, settings.groq_enabled) as server:
        def update_index():
            while not stop.is_set():
                server.refresh()
                stop.wait(5)

        Thread(target=update_index, daemon=True).start()
        print(f"Workplace Global Search API listening on http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()


if __name__ == "__main__":
    main()
