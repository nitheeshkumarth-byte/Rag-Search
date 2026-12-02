"""FastAPI transport and OpenAPI contract for the Workplace Search module."""

from contextlib import asynccontextmanager
import json

from fastapi import FastAPI, Request
from fastapi.responses import Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from api import ASSETS, SearchRequest, open_runtime
from rag.config import Settings
from rag.schema_registry import COLLECTIONS


ANSWER_MODES = ["adaptive", "agentic", "auto", "deferred", "stream", "agentic-stream"]
REQUEST_SCHEMA = {
    "oneOf": [
        {"type": "object", "required": ["query"], "properties": {
            "query": {"type": "string", "minLength": 1, "maxLength": 300},
            "role": {"type": "string", "description": "Optional demo role. A bearer credential fixes the role."},
            "mode": {"type": "string", "enum": ["auto", "suggest"], "default": "auto"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 10},
            "answer": {"oneOf": [{"type": "boolean"}, {"type": "string", "enum": ANSWER_MODES}],
                       "description": "Select results-only, synchronous, or deferred answers."},
            "conversation_id": {"type": ["string", "null"], "description": "Omit for stateless search."},
            "filters": {"type": "object", "additionalProperties": False, "properties": {
                "collections": {"type": "array", "items": {"type": "string", "enum": sorted(COLLECTIONS)}},
                "date": {"type": "string", "format": "date"},
            }},
        }},
        {"type": "object", "required": ["action", "requestId"], "properties": {
            "action": {"const": "create_demo_data"},
            "requestId": {"type": "string", "pattern": "^[a-f0-9]{32}$"},
        }, "additionalProperties": False},
    ],
}
RECEIPT_SCHEMA = {
    "type": "object", "required": ["requestId", "output"],
    "properties": {key: {"type": "string"} for key in ("requestId", "output", "overview")},
}
OUTPUT_SCHEMA = {
    "type": "object", "required": ["requestId"],
    "properties": {
        "requestId": {"type": "string"}, "query": {"type": "string"}, "intent": {"type": "string"},
        "total": {"type": ["integer", "null"]}, "summary": {"type": "string"},
        "results": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
        "answer": {"type": "string"}, "answerStatus": {"type": "string"},
        "sources": {"type": "array", "items": {"type": "string"}},
        "evidence": {"type": "array", "items": {"type": "object", "additionalProperties": True}},
    },
    "additionalProperties": True,
}
ERRORS = {
    status: {"description": description, "content": {"application/json": {"schema": {
        "type": "object", "required": ["error"], "properties": {"error": {"type": "string"}, "code": {"type": "string"}},
    }}}} for status, description in {
        400: "Invalid input or request ID", 401: "Missing or invalid bearer credential",
        403: "Origin, role, or action denied", 404: "Receipt, conversation, or overview unavailable",
        503: "Search or identity verification unavailable",
    }.items()
}
BODY_ERROR = {"error": "Enter a search query from 1 to 300 characters."}


class ASGISearchRequest(SearchRequest):
    def __init__(self, request):
        self.server = request.app.state.search_runtime
        self.asgi_server = request.scope.get("server")
        self.headers = request.headers
        query = request.scope["query_string"].decode("latin-1")
        self.path = f"{request.url.path}?{query}" if query else request.url.path

    @property
    def listener_port(self):
        return self.asgi_server[1] if self.asgi_server else super().listener_port

    def send_content(self, status, body, content_type):
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                   "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'"}
        self.response = Response(body, status_code=status, media_type=f"{content_type}; charset=utf-8", headers=headers)
        if session := self.__dict__.pop("new_session", None):
            self.response.set_cookie(self.cookie_name, session, path="/api", httponly=True, samesite="strict")

    def send_overview_stream(self, request_id, resolve):
        def frame(name, payload):
            return f"event: {name}\ndata: {json.dumps(payload)}\n\n"

        async def events():
            yield frame("pending", {"requestId": request_id})
            status, payload = await run_in_threadpool(resolve)
            if status == 200:
                yield frame("overview", payload)
            else:
                yield frame("unavailable", {"answerStatus": "unavailable"})

        self.response = StreamingResponse(events(), media_type="text/event-stream", headers={
            "Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no", "X-Content-Type-Options": "nosniff",
        })


def create_app(settings=None, *, runtime=None):
    @asynccontextmanager
    async def lifespan(app):
        if runtime is not None:
            app.state.search_runtime = runtime
            yield
        else:
            with open_runtime(settings or Settings.from_environment()) as active:
                app.state.search_runtime = active
                yield

    app = FastAPI(title="Workplace Global Search", version="0.1.0", lifespan=lifespan,
                  description="Two-step role-scoped workplace search with optional verified AI explanations.")

    @app.post("/api/input", tags=["Search"], status_code=201, summary="Submit a search",
              responses={**ERRORS, 201: {"description": "Search receipt", "content": {
                  "application/json": {"schema": RECEIPT_SCHEMA}}},
                  200: {"description": "Created synthetic demo record", "content": {"application/json": {
                      "schema": {"type": "object", "properties": {"recordId": {"type": "string"}}}}}}},
              openapi_extra={"requestBody": {"required": True, "content": {"application/json": {
                  "schema": REQUEST_SCHEMA, "example": {"query": "Count visitors", "answer": False},
              }}}})
    async def submit(request: Request):
        handler = ASGISearchRequest(request)
        if not handler.local_request():
            handler.send_json(403, {"error": "Use the local application address."})
            return handler.response
        if not await run_in_threadpool(handler.authenticate_api):
            return handler.response
        if request.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            handler.send_json(400, BODY_ERROR)
            return handler.response
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 4096:
                handler.send_json(400, BODY_ERROR)
                return handler.response
            body.extend(chunk)
        await run_in_threadpool(handler.submit_body, body)
        return handler.response

    @app.get("/api/output", tags=["Search"], summary="Read results or a verified overview",
             responses={**ERRORS, 200: {"description": "Search results, JSON overview, or verified SSE events",
                                        "content": {"application/json": {"schema": OUTPUT_SCHEMA},
                                                    "text/event-stream": {"schema": {"type": "string"}}}}},
             openapi_extra={"parameters": [
                 {"name": "id", "in": "query", "required": True, "schema": {"type": "string", "pattern": "^[a-f0-9]{32}$"}},
                 {"name": "role", "in": "query", "schema": {"type": "string"}, "description": "Use the receipt URL unchanged."},
                 {"name": "overview", "in": "query", "schema": {"type": "string", "enum": ["1", "stream"]}},
             ]})
    def output(request: Request):
        handler = ASGISearchRequest(request)
        handler.do_GET()
        return handler.response

    for path in ASSETS:
        app.add_api_route(path, output, methods=["GET"], include_in_schema=False)

    generate_schema = app.openapi

    def openapi():
        schema = generate_schema()
        schema.setdefault("components", {}).setdefault("securitySchemes", {})["BearerAuth"] = {
            "type": "http", "scheme": "bearer", "description": "Required when the API identity registry is configured.",
        }
        for path, method in (("/api/input", "post"), ("/api/output", "get")):
            schema["paths"][path][method]["security"] = [{}, {"BearerAuth": []}]
        return schema

    app.openapi = openapi
    return app


app = create_app()
