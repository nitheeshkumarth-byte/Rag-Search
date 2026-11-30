# Workplace Global Search

Workplace Global Search is a Python backend with two HTTP endpoints for exact identifiers, hybrid keyword and semantic search, filters, counts, and linked records. It includes a synthetic Workplace Operations demo.

## Install the package

The Python package is `workplace-rag-search` and its CLI is `workplace-search`. Install it from this checkout or from a built wheel.

Use Python 3.11 or newer. Run these commands from the project directory in PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\workplace-search.exe
```

To run an installed wheel in a different workspace, copy `.env.example` into that workspace as `.env`, then start the CLI from there. The service uses that directory for relative settings and runtime paths. The wheel contains the API, search module, and demo UI.

```powershell
.\.venv\Scripts\python.exe -m pip install .\dist\workplace_rag_search-0.1.0-py3-none-any.whl
```

To create the distribution, install the `build` utility and run `python -m build` from this checkout. The wheel uses the runtime dependency pins in `requirements.txt`.

Open `http://127.0.0.1:8775/search` for a search bar and demo role selector with answers and results below them. The server's configured default role applies until you select a different role. Open `http://127.0.0.1:8775/` for the test page with prefilled API inputs and sample queries. ChromaDB stores both the workplace records and their MiniLM embeddings. The backend applies the role policy first, then runs exact lookups, structured counts, and BM25 ranking on the permitted records. Reciprocal rank fusion combines keyword and vector rankings for hybrid searches.

The API loads `.env` from the working directory. Process environment variables override `.env` values. The first startup downloads MiniLM if the cache is empty.

| Setting | Default | Purpose |
| --- | --- | --- |
| `SEARCH_BIND_HOST` | `127.0.0.1` | Listener address. |
| `SEARCH_PORT` | `8775` | HTTP port. |
| `SEARCH_DATA_DIR` | `data` | Runtime directory. Relative paths resolve from the working directory. |
| `SEARCH_ROLES_FILE` | Packaged `rag/roles.json` | JSON role policy file. Relative paths resolve from the working directory. |
| `SEARCH_ENABLE_GEMINI` | `false` | Enables optional answers via Gemini. |
| `GEMINI_API_KEY` | Empty | Server-side key for Gemini-generated answers. |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Model for optional generated answers. |

### How search works

1. The demo initializes `data/workplace.chroma/` once. If a previous `data/demo.sqlite3` exists, the first startup imports its records read-only. Otherwise, it uses the synthetic fixture. Later restarts keep the stored records.
2. One Chroma collection holds the current record snapshot and its vector references. A second collection holds the chunks and their embeddings from local `all-MiniLM-L6-v2`. The model cache lives in `data/models/`.
3. Each request applies collection and row permissions. Exact IDs, dates, counts, and relationships use the authorized snapshot. Keyword ranking runs in memory with BM25. Semantic retrieval supplies only eligible vector IDs to Chroma.
4. `POST /api/input` completes the search and creates a short-lived receipt. `GET /api/output` returns the result from the same running service. Restarting the service clears outstanding receipts.

### View the full schema and sample data

The [Workplace field dictionary](rag/workplace_schema.json) contains the 45 models and 1,098 documented field paths from the supplied schema. On first startup with this schema, the demo preserves existing values and fills missing fields on representative records. A separate Chroma collection holds the full typed examples, including nested fields and models for client registers and dashboards. Search still uses the 23 shared collections and the approved field projection. Sample PINs and contact details are fictional and have no effect on authentication or role policies.

```powershell
.\.venv\Scripts\python.exe -m rag.workplace_schema
.\.venv\Scripts\python.exe -m rag.workplace_schema visitors
.\.venv\Scripts\python.exe -m rag.workplace_schema permits
.\.venv\Scripts\python.exe -m rag.workplace_schema --relationships
```

The demo also seeds a linked Cedar service yard scenario for 26 November 2026. Try `Materials linked to GP-SITE-901`, `Permits linked to WP-SITE-901`, or `Patrol checkpoints linked to RT-SITE-901` with a role that can view both sides. The relationship dictionary lists the schema's join rules and the synthetic record IDs. Client-only records such as assets and maintenance plans are available in the stored snapshot.

The demo fills the incident register to 100 synthetic records when it starts. Use `Count incidents by status` as Site Admin to see the total and breakdown.

```text
api.py                              HTTP endpoints and service startup
  rag/                                Chroma storage, retrieval, ranking, guardrails, and conversation memory
rag/static/                         Packaged browser test page
evals.py                            Workplace retrieval evaluations
tests/                              Automated tests
requirements.txt                    Runtime dependency pins
.env.example                        Local configuration template
data/                               Chroma datastore and model files (ignored by Git)
```

## API contract

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/api/input` | Run the query and receive `201` with a `requestId` and relative `output` URL |
| GET | `/api/output?id=<requestId>` | Retrieve the completed result with `200` |

```powershell
$baseUrl = 'http://127.0.0.1:8775'
$inputResult = Invoke-RestMethod "$baseUrl/api/input" -Method Post -ContentType 'application/json' -Body '{"query":"Materials linked to GP-1024"}'
Invoke-RestMethod "$baseUrl$($inputResult.output)"
```

The input accepts `query` (1–300 characters), an optional `limit` (1–20), `filters.collections`, `filters.date` (`YYYY-MM-DD`), `mode` (`auto` or `suggest`), and `answer` (`false`, `true`, `"auto"`, or `"deferred"`). The output includes the request ID, query, intent, results, and a short `summary` based on results the selected role can access. The demo displays it above the result cards. Summaries work without Gemini, including in Results only mode. Counts also include a numeric `total`. Outputs are available for up to five minutes, subject to a 128-output limit. Unknown or expired IDs return `404`. During index startup, new input can return `503`.

Both pages request up to five suggestions after a 280 ms pause. Suggestion mode uses permission-filtered keyword matching and navigation titles, with typo tolerance for single words. When a receipt includes an `overview` URL, the pages fetch it with the same session cookie. The verified answer appears above pinned sources and other matching records. The overview's `evidence` entries include the exact quote and the permitted, redacted passage shown when a source is expanded. If the overview is unavailable or lacks verified evidence, the pages show the local summary followed by expandable matching records.

With `answer: "auto"` the server offers an overview for supported questions with evidence. With `answer: "deferred"` it checks for evidence even when the query is a keyword or exact ID. `answer: true` still requests the inline API answer. Counts and navigation can return their local responses immediately.

Use a query such as `How many tickets resolved yesterday?` to count resolution events recorded in a ticket's `lifecycleHistory`. Each visible ticket counts once per queried day, even if it was later reopened. The **Record date** control still filters by the ticket's creation date.

`Show high priority tickets` and `Count high severity incidents` apply exact metadata filters after the role and record checks.

`What are the pending IT tickets?` filters for the IT category and active statuses (pending, open, assigned, in progress, and on hold). The answer shows up to three bullet points with pinned passages from the tickets the role can view.

### Follow-up queries

Start a conversation with `{"query":"Pending gate passes","conversation_id":null}`. Fetch the response using the receipt's `output` URL, then send `{"query":"How many of those?","conversation_id":"<returned ID>"}`. Keep the HTTP session cookie and use the receipt's full `output` URL, including any role parameter. Omit the conversation field for stateless search.

“Those” refers to the records returned on the previous turn. The service intersects those records with the current permissions and filters before searching or counting. Conversations keep up to six turns, expire after 15 minutes of inactivity, and are lost on service restart. A `404` with `conversation_unavailable` means the client needs to start a new conversation. The demo's **New conversation** control and role selector reset the browser's current conversation.

Follow-up retrieval works without Gemini. When Gemini supplies cached-token usage, the service can log the count at debug level. Provider-managed model caching is independent of conversation history and does not affect permission checks or citation verification.

The role selector simulates ten read-only search roles on synthetic data. The backend applies collection, site, and record permissions to results, counts, linked records, and answer evidence. The demo uses assigned sites and sample assignments within a single workplace. In production, resolve these grants from the authenticated identity on the server.

The simple search page shows three named sample users for each selectable demo role. Swetha is a Receptionist. The stored sample directory also includes Employee / Host and Contractor Supervisor from the workplace schema. The names are sample user records, and the selected demo role controls search permissions.

The **Conduct and access rules** control shows the demo's employee conduct guidance and the selected role's search limits. You can also ask `What are the employee conduct rules?` or `What can my role access?`. Access guidance comes from the active role configuration, including site scope, aggregate-only access, and configured record filters.

The reception directory supports demo queries such as `I want to meet Swetha at reception`. It returns the sample contact's name and role to roles with access to the reception module and the contact's site.

An out-of-scope request can return `intent: "access_limited"` with a conversational explanation and related tickets the role can view. Related tickets are matched using the query and authorized records only. For an ID that cannot be found within the role's scope, the response is the same whether the ID is restricted or unknown.

| Role | Search permission | Sample query |
| --- | --- | --- |
| Security Supervisor (`security-supervisor`) | Visitors, gate passes, patrols, incidents, alerts, and handovers at the Main site. | `INC-105` |
| Store Officer (`store-officer`) | Materials and material-transit gate passes. | `Materials linked to GP-1024` |
| EHS Officer (`ehs-officer`) | Work permits, contractors’ clearance records, and safety incidents. | `INC-107` |
| Site Admin (`site-admin`) | All collections at Main, including restricted records. | `VIS-104` |
| Super Admin (`super-admin`) | All collections at Main and Annex, including restricted records. | `VIS-202` |
| Receptionist (`receptionist`) | Visitors, meeting rooms, and couriers. | `ROOM-1` |
| Department Approver (`department-approver`) | Gate passes, materials, permits, and leave requests assigned directly or to Facilities. | `WP-104` |
| Security Guard (`security-guard`) | Security records assigned to North Gate. | `Count gate passes` |
| Technician (`technician`) | Assigned service tickets, materials, and work permits. | `ST-1043` |
| Management (`management`) | Site-level aggregate counts and summaries for visitors, passes, materials, permits, incidents, and service tickets. | `Count service tickets by status` |

Existing API callers can continue using the legacy role IDs `operator` (the default when omitted), `reception`, `maintenance`, and `security`. The demo selector shows the ten roles above.

### Configure roles and restrictions

Edit [`rag/roles.json`](rag/roles.json) when running from source. For an installed package, copy that file to a location you manage, point `SEARCH_ROLES_FILE` at the copy, and restart the service. Invalid policies stop startup with an error identifying the file and the affected rule.

Each key in `roles` is a role ID. This example adds a summary-only role for Main site safety incidents.

```json
"safety-summary": {
  "label": "Safety Summary",
  "collections": ["incidents"],
  "sites": ["main"],
  "includeRestricted": false,
  "aggregateOnly": true,
  "recordFilters": [
    { "collections": ["incidents"], "whereAny": { "type": ["Near miss", "Safety event"] } }
  ]
}
```

- `collections` accepts collection IDs or `"all"`. Use `excludeCollections` to subtract grants and `sites` to limit the role to named sites.
- `includeRestricted` controls access to records marked restricted. `aggregateOnly` limits the role to structured totals and summaries.
- Each applicable `recordFilters` rule requires at least one matching `whereAny` condition. A rule without its own `collections` applies to every collection granted to the role. Supported filter fields are `approvalDepartment`, `approverId`, `materialTransit`, `postId`, `technicianId`, and `type`.
- `defaultRole` applies when the API request omits `role`. `aliases` keep old role IDs working. `visible: false` hides a role from the demo dropdown. API callers can still select it by ID.

Try “How many tickets assigned today” as Technician. Queries with “assigned” use the ticket's assignment date within the selected role’s scope. The separate **Record date** control still filters the ticket’s creation date.

“How many visitors are registered at reception” counts records with a reception registration point. Online registrations and records outside the selected role’s scope are excluded.

“How many entered and how many out” returns separate visitor entry and exit counts from recorded movements. Add “today”, “yesterday”, or a date to filter each event by its own timestamp. The API returns both counts in `visitorMovements`. Its `total` counts matching visit records once, including a visit that contributes to both counts.

“How many vehicles entered for unloading” counts distinct vehicle plates on authorized gate passes with an unloading purpose and a recorded entry. Add “today”, “yesterday”, or a date to filter by the vehicle's actual entry date.

“Count entries without a work permit” counts confirmed entry incidents with a recorded missing permit. Blocked attempts and unverified permit statuses are excluded. The count is based on incident records within the selected role’s scope.

“Who hasn’t left after the permit ended?” finds incident records with a confirmed entry, an expired permit, and an explicit no-exit record. A Security Guard sees results only for their assigned post.

Set `SEARCH_ENABLE_GEMINI=true` and fill in `GEMINI_API_KEY` in `.env` to support `answer: true` on non-count queries. The server sends up to five authorized excerpts after masking common credential and email patterns and dropping recognizable prompt-injection lines. Gemini selects verbatim evidence, and the server returns quotations only when the record IDs and text match the approved excerpts. `answerStatus` reports a grounded answer, insufficient evidence, or a provider failure. Search results still return after a provider error. Count answers are computed locally.

## Connect an existing frontend

For local testing, let the frontend's development proxy forward `/api/input` and `/api/output` to `http://127.0.0.1:8775`. In a deployed app, use same-origin routes on the application's authenticated backend or reverse proxy. The browser sends relative URLs and keeps its normal session credentials. Route both requests to the same search instance, since receipts live in that instance's memory.

```javascript
async function workplaceSearch(query, collection) {
  const payload = { query, limit: 10 };
  if (collection) payload.filters = { collections: [collection] };

  const input = await fetch('/api/input', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
    body: JSON.stringify(payload),
  });
  if (!input.ok) throw new Error((await input.json()).error || 'Search failed');
  const { output: outputUrl } = await input.json();

  const output = await fetch(outputUrl, {
    credentials: 'same-origin',
  });
  if (!output.ok) throw new Error((await output.json()).error || 'Search output unavailable');
  return output.json();
}
```

Render `results` as text, show `total` when provided, and display `answerStatus` separately when an answer was requested. Navigation results can include a Workplace hash route. The demo's `role` field is for synthetic access testing. In the application, the browser should send the query and user-selected filters, while the authenticated backend resolves role and workspace permissions.

### Use it in their Workplace workspace

The supplied `api.py` initializes the local demo. A live workspace needs an authenticated adapter around `WorkplaceSearch` to map the host records, dates, and relationship keys to `rag/schema_registry.py`. Have a single trusted writer call `replace_records(collections)` with a complete snapshot when workplace data changes. The method prepares new vectors before publishing the updated snapshot and then removes unreferenced vectors. Give each workspace and projection a dedicated Chroma database or directory.

1. Verify the workspace ID field used to scope records. The documented Workplace schema has no confirmed per-record workspace ID, and `workplaceId` exists in the synthetic fixture. A deployment that isolates each workspace in its own source database needs a trusted source adapter for that boundary.
2. Configure an approved field projection and a separate search index per workspace and projection. Resolve view grants and row predicates from the existing sign-in system and construct a server-side `Scope` for each request. If business dates use a different timezone from the host, supply the workspace clock through `now`.
3. Bind receipts to the authenticated user and workspace, and enforce access when returning output. Both routes need the application's authorization checks. Keep Gemini credentials on the server and enable Gemini only for excerpts permitted by the workplace's data-sharing policy.

## Verification

Run retrieval evaluations with `.\.venv\Scripts\python.exe evals.py`. They use real MiniLM and Chroma with a separate synthetic index. Run the guardrail and search tests with `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. The guardrail tests simulate provider output and require no API key.
