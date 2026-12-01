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

Open `http://127.0.0.1:8775/search` for a search bar and demo role selector with answers and results below them. The server's configured default role applies until you select a different role. Open `http://127.0.0.1:8775/` for the test page with prefilled API inputs and sample queries. PostgreSQL stores workplace records and their MiniLM embeddings using the pgvector extension. The backend applies the role policy first, then runs exact lookups, structured counts, and BM25 ranking on the permitted records. Reciprocal rank fusion combines keyword and vector rankings for hybrid searches.

Global results are ranked together across the collections your role can access. Try `Tata Steel` to find records in several collections in one search. Typing `Visitors` finds visitor records, and `Open visitors` finds the navigation entry. The test page keeps optional collection and date filters under **Advanced options**. The API's `matchedCollections` reports how many displayed records came from each collection.

The API loads `.env` from the working directory. Process environment variables override `.env` values. The first startup downloads MiniLM if the cache is empty.

| Setting | Default | Purpose |
| --- | --- | --- |
| `SEARCH_BIND_HOST` | `127.0.0.1` | Listener address. |
| `SEARCH_PORT` | `8775` | HTTP port. |
| `SEARCH_DATA_DIR` | `data` | Runtime directory. Relative paths resolve from the working directory. |
| `SEARCH_DATABASE_URL` | Empty | Optional PostgreSQL connection string. Empty starts the bundled, password-protected local PostgreSQL database under `data/postgres/`. |
| `SEARCH_ROLES_FILE` | Packaged `rag/roles.json` | JSON role policy file. Relative paths resolve from the working directory. |
| `SEARCH_ENABLE_OLLAMA` | `true` | Enables optional answers via local Ollama. |
| `OLLAMA_MODEL` | `llama3.1:8b` | Locally installed generation model. |

### How search works

1. On first startup, PostgreSQL imports the saved record snapshot from `data/workplace.chroma/` if present, or imports the older `data/demo.sqlite3` snapshot. A fresh installation seeds the synthetic fixture. The service recomputes embeddings with the existing MiniLM model. Later restarts reuse PostgreSQL data.
2. PostgreSQL stores snapshots and schema dictionaries as JSONB in `rag_documents`. `rag_chunks` holds context text and `vector(384)` embeddings. `rag_workplace_records` exposes individual records for database inspection. The model cache lives in `data/models/`.
3. Each request applies collection and row permissions. Exact IDs, dates, counts, and relationships use the authorized snapshot. Keyword ranking runs in memory with BM25. Semantic retrieval uses exact pgvector cosine distance over eligible chunk IDs.
4. `POST /api/input` completes the search and creates a short-lived receipt. `GET /api/output` returns the result from the same running service. Restarting the service clears outstanding receipts.

### View the full schema and sample data

The [Workplace field dictionary](rag/workplace_schema.json) documents the models and field paths from the supplied schema. On first startup with this schema, the demo preserves existing values and fills missing fields on representative records. PostgreSQL stores the typed examples and relationship dictionary alongside the snapshot. Search uses 26 collections and an approved field projection. Sample PINs and contact details are fictional and have no effect on authentication or role policies.

### Inspect the full IFMS demo database

Startup populates the [normalized IFMS demo schema](rag/ifms_demo.sql) under `ifms_demo` in the same PostgreSQL database. It covers organizations, sites, zones, employees and permissions, reception and visitors, vehicle and material passes, stock and inventory movements, contractors and permits, security patrols and alerts, assets, service tickets, and audit records. It is a synthetic seed for development. Its location examples use JSONB coordinates for the bundled PostgreSQL setup, and verification fields use disabled placeholders.

In a PostgreSQL client, inspect `ifms_demo.inventory_items`, `ifms_demo.inventory_movements`, `ifms_demo.users`, `ifms_demo.visitor_passes`, and `ifms_demo.enterprise_assets`. Global search uses the pgvector index in `public` built from the demo snapshot. Try `Count low stock inventory items`, `Materials linked to INV-BATCH-001`, or `Tickets linked to AST-BATCH-001` as a role that can view the linked records.

`Employees who have taken more than 2 leaves` groups completed leave requests by employee. Each request counts once, and its recorded end date must have passed. The search requires permission to see both the employee and their leave records.

```powershell
.\.venv\Scripts\python.exe -m rag.workplace_schema
.\.venv\Scripts\python.exe -m rag.workplace_schema visitors
.\.venv\Scripts\python.exe -m rag.workplace_schema permits
.\.venv\Scripts\python.exe -m rag.workplace_schema --relationships
```

The demo also seeds a linked Cedar service yard scenario for 26 November 2026. Try `Materials linked to GP-SITE-901`, `Permits linked to WP-SITE-901`, or `Patrol checkpoints linked to RT-SITE-901` with a role that can view both sides. The relationship dictionary lists the schema's join rules and the synthetic record IDs. Client-only records such as assets and maintenance plans are available in the stored snapshot.

The demo fills the incident register to at least 112 synthetic records when it starts. Use `Count incidents by status` as Site Admin to see the total and breakdown.

The security demo includes North Gate and South Gate examples in all nine Security Supervisor collections. Try `Count incidents on 2026-12-01`, `Patrol checkpoints linked to RT-SEC-901`, or `SOS-SEC-902`. Select Security Guard to test the North Gate scope.

The `BATCH` sample set adds ten records to each of 16 collections used by the demo role menus. Try `Materials linked to GP-BATCH-001` as Store Officer, `Patrol checkpoints linked to RT-BATCH-001` as Security Supervisor, or `ST-BATCH-001` as Technician.

Try these paraphrases to test semantic search against the synthetic records.

| Demo role | Query | Expected result |
| --- | --- | --- |
| Technician | The lift stopped between floors and won’t move | `ST-SEM-901` · Passenger elevator immobilized mid-travel |
| Technician | There is a rotten egg smell in the washroom | `ST-SEM-902` · Sulfur odor from a dry floor drain |
| Store Officer | We need hearing protection for the loud equipment | `MAT-SEM-901` · Acoustic ear defenders |
| Site Admin | A tool that tells if a cable is live without touching bare metal | `TOOL-SEM-901` · Contactless voltage tester |

```text
api.py                              HTTP endpoints and service startup
  rag/                                PostgreSQL storage, retrieval, ranking, guardrails, and conversation memory
rag/static/                         Packaged browser test page
evals.py                            Workplace retrieval evaluations
tests/                              Automated tests
requirements.txt                    Runtime dependency pins
.env.example                        Local configuration template
data/                               Local PostgreSQL data, credentials, and model cache (ignored by Git)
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

The input accepts `query` (1–300 characters), an optional `limit` (1–20), `filters.collections`, `filters.date` (`YYYY-MM-DD`), `mode` (`auto` or `suggest`), and `answer` (`"adaptive"`, `false`, `true`, `"auto"`, `"deferred"`, or `"agentic"`). Automatic searches use `"adaptive"` when `answer` is omitted. The output includes the request ID, query, intent, results, and a short `summary` based on results the selected role can access. The demo displays it above the result cards. Summaries work without Ollama, including in Results only mode. Counts also include a numeric `total`. Outputs are available for up to five minutes, subject to a 128-output limit. Unknown or expired IDs return `404`. During index startup, new input can return `503`.

Both pages request up to five suggestions after a 280 ms pause. Suggestion mode uses permission-filtered keyword matching and navigation titles, with typo tolerance for single words. When a receipt includes an `overview` URL, the pages fetch it with the same session cookie. The verified answer appears above pinned sources and other matching records. The overview's `evidence` entries include the exact quote and the permitted, redacted passage shown when a source is expanded. If Ollama is unavailable, the pages show the local summary and matching records. If the overview lacks verified evidence, the pages display the insufficient information response.

Both pages default to **Adaptive + agentic**. Counts and structured filters use the local index. IDs, links, directory entries, and navigation use their direct lookups. Keyword and semantic search handle record lookups, while open-ended questions and requests with weak evidence can involve Ollama to verify quotes and propose one refined query. The `retrieval.route` field shows the path selected. Every search uses the original server-resolved role, record filters, and conversation scope. Agentic requests complete during `POST /api/input` so verified retry results are available to follow-up questions. Keep the session cookie when following their receipt and use `agent.searchPasses` to see whether the request searched once or twice.

**General answer** is the conversational fallback for small talk and clearly general questions. Simple greetings work locally. Ollama can answer general questions using the query alone. Questions about workplace records and private people continue to require authorized evidence.

With `answer: "auto"` the server offers an overview for supported questions with evidence. With `answer: "deferred"` it checks for evidence even when the query is a keyword or exact ID. `answer: true` still requests the inline API answer. Counts and navigation can return their local responses immediately.

Use a query such as `How many tickets resolved yesterday?` to count resolution events recorded in a ticket's `lifecycleHistory`. Each visible ticket counts once per queried day, even if it was later reopened. The **Record date** control still filters by the ticket's creation date.

`Show high priority tickets` and `Count high severity incidents` apply exact metadata filters after the role and record checks.

`What are the pending IT tickets?` filters for the IT category and active statuses (pending, open, assigned, in progress, and on hold). The answer shows up to three bullet points with pinned passages from the tickets the role can view.

### Follow-up queries

Start a conversation with `{"query":"Pending gate passes","conversation_id":null}`. Fetch the response using the receipt's `output` URL, then send `{"query":"How many of those?","conversation_id":"<returned ID>"}`. Keep the HTTP session cookie and use the receipt's full `output` URL, including any role parameter. Omit the conversation field for stateless search.

“Those” refers to the records returned on the previous turn. The service intersects those records with the current permissions and filters before searching or counting. Conversations keep up to six turns, expire after 15 minutes of inactivity, and are lost on service restart. A `404` with `conversation_unavailable` means the client needs to start a new conversation. The demo's **New conversation** control and role selector reset the browser's current conversation.

Follow-up retrieval uses server-side conversation memory and works without Ollama.

The role selector simulates 13 read-only search roles on synthetic data. The backend applies collection, site, and record permissions to results, counts, linked records, and answer evidence. The demo uses assigned sites and sample assignments within a single workplace. In production, resolve these grants from the authenticated identity on the server.

The simple search page shows sample names for each demo role. Visitor uses Mila Kapoor’s visit history, Employee / Host uses Nisha Varma’s attendance, leave and hosted visits, and Contractor Supervisor uses Dinesh Rao’s assigned work order. These roles use fixed synthetic assignments. Swetha is one of the sample receptionists.

Startup adds the scenario records to PostgreSQL and generates MiniLM embeddings for new records. Ollama uses authorized search results as evidence at query time.

The RAG guardrails return a local warning for recognized personal advances and requests for private staff contact details or credentials. The guard runs before retrieval and generation. Collection, site, and record access still come from the active role configuration.

The reception directory supports demo queries such as `I want to meet Swetha at reception`. It returns the sample contact's name and role to roles with access to the reception module and the contact's site.

Try `Who is waiting in the lounge?` with Default access or Receptionist. The demo seeds lounge statuses for two waiting visitors, one escorted visitor, and one departed visitor. Search uses same-day status updates and excludes previous-day records from current occupancy.

An out-of-scope request can return `intent: "access_limited"` with a conversational explanation and related tickets the role can view. Related tickets are matched using the query and authorized records only. For an ID that cannot be found within the role's scope, the response is the same whether the ID is restricted or unknown.

| Role | Search permission | Sample query |
| --- | --- | --- |
| Security Supervisor (`security-supervisor`) | Visitors, gate passes, patrols, incidents, alerts, and handovers at the Main site. | `VIS-VIEW-903` |
| Store Officer (`store-officer`) | Materials and material-transit gate passes. | `Materials linked to GP-VIEW-901` |
| EHS Officer (`ehs-officer`) | Work permits, contractors’ clearance records, and safety incidents. | `INC-VIEW-901` |
| Site Admin (`site-admin`) | All collections at Main, including restricted records. | `VIS-VIEW-905` |
| Super Admin (`super-admin`) | All collections at Main and Annex, including restricted records. | `VIS-VIEW-904` |
| Receptionist (`receptionist`) | Visitors, meeting rooms, and couriers. | `Who is waiting in the lounge?` |
| Visitor (`visitor`) | Mila Kapoor’s visit records. | `Vendor onboarding` |
| Employee / Host (`employee`) | Nisha Varma’s attendance, leave, and hosted visits. | `Employee attendance on 2026-11-24` |
| Contractor Supervisor (`contractor-supervisor`) | Contractors and permits for work order `WO-VIEW-901`. | `WP-VIEW-901` |
| Department Approver (`department-approver`) | Gate passes, materials, permits, and leave requests assigned directly or to Facilities. | `LV-VIEW-901` |
| Security Guard (`security-guard`) | Security records assigned to North Gate. | `VIS-VIEW-901` |
| Technician (`technician`) | Assigned service tickets, materials, and work permits. | `ST-VIEW-901` |
| Management (`management`) | Site-level aggregate counts and summaries for visitors, passes, materials, permits, incidents, and service tickets. | `Count visitors registered at reception on 2026-11-24` |

Existing API callers can continue using the legacy role IDs `operator` (the default when omitted), `reception`, `maintenance`, and `security`.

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

“How many entered the unloading area?” counts distinct vehicles on authorized gate passes with an unloading purpose and a recorded entry. Add “today”, “yesterday”, or a date to filter by the vehicle's actual entry date.

“How many did not leave after the gate pass expired?” uses gate passes with a recorded entry, a timestamped expiry, and an explicit exit status. “How many guards are on duty?” needs duty roster records. The search reports insufficient information when the required records are unavailable.

The local demo offers **Create sample data** for recognized missing guard rosters, expired gate passes, lounge statuses, and unloading entries. Site Admin and Super Admin can save the displayed synthetic example and rerun the search. The browser sends `{"action":"create_demo_data","requestId":"<search receipt ID>"}` to `POST /api/input` using the same session cookie. Repeating the same request returns the existing sample ID.

“Count entries without a work permit” counts confirmed entry incidents with a recorded missing permit. Blocked attempts and unverified permit statuses are excluded. The count is based on incident records within the selected role’s scope.

“Who hasn’t left after the permit ended?” finds incident records with a confirmed entry, an expired permit, and an explicit no-exit record. A Security Guard sees results only for their assigned post.

Start the local Ollama service and install the model with `ollama pull llama3.1:8b`. The search service sends up to five authorized excerpts to `http://127.0.0.1:11434/api/chat` after masking common credential and email patterns and dropping recognizable prompt-injection lines. Ollama selects verbatim evidence, and the search service returns quotations only when the record IDs and text match the approved excerpts. `answerStatus` reports a grounded answer, insufficient evidence, or a provider failure. Search results still return after a provider error. Count answers are computed locally.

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

The supplied `api.py` initializes the local demo. A live workspace needs an authenticated adapter around `WorkplaceSearch` to map the host records, dates, and relationship keys to `rag/schema_registry.py`. Set `SEARCH_DATABASE_URL` to a PostgreSQL database with pgvector available and pass the store as `database_client`. Have a trusted writer call `replace_records(collections)` with a complete snapshot when workplace data changes. A PostgreSQL transaction publishes records and their vectors together. Keep database access restricted to trusted processes because the underlying records include fields outside the search projection.

1. Verify the workspace ID field used to scope records. The documented Workplace schema has no confirmed per-record workspace ID, and `workplaceId` exists in the synthetic fixture. A deployment that isolates each workspace in its own source database needs a trusted source adapter for that boundary.
2. Configure an approved field projection and a separate search index per workspace and projection. Resolve view grants and row predicates from the existing sign-in system and construct a server-side `Scope` for each request. If business dates use a different timezone from the host, supply the workspace clock through `now`.
3. Bind receipts to the authenticated user and workspace, and enforce access when returning output. Both routes need the application's authorization checks. Keep the Ollama service on the search server's loopback interface.

## Verification

Run `python evals.py --ranking ranking_evals.jsonl` to benchmark the current ranking on graded, role-scoped IFMS queries. The report includes Recall@5, Precision@5, MRR@5, NDCG@5, retrieval p95, and the judged results missing from each top five. The labels cover a small synthetic benchmark, and the timing measures local retrieval without Ollama.

### Local search tuning experiment

Install the optional training libraries with `python -m pip install torch numpy scikit-learn` and run `python tune_search.py` from the project root. Use `--agent` to include an end-to-end pass over the synthetic questions with the local Ollama model. That option can take several minutes.

The experiment fits a contrastive adapter over the frozen 384-dimensional MiniLM output and a lightweight reranker using synthetic workplace examples scoped by each configured role. It selects similar records the role can view as hard negatives, including IT tickets with similar symptoms and different causes. Aggregate-only roles contribute structured query examples without row-level training pairs. The report lists training coverage by role and collection, measures Recall@5 and Recall@20 on held-out scenarios, and records access checks for each role. A separate labeled query set compares a learned intent classifier with the existing adaptive routing rules.

The run writes metrics and candidate weights to `data/search-experiment.json`. Its temporary pgvector database uses a separate embedding revision for the adapted index. The optional agent trace records the test case number, intent, answer status, search-pass count, and whether the final results included a judged match. It excludes the question text, role, record IDs, excerpts, and generated answer. The experiment leaves the live service on its configured models.

The fusion sweep tests hybrid score weights of 100%, 90%, 75%, 50%, 25%, and 0% on `ranking_development.jsonl`. It selects the highest nDCG among settings that meet development baseline recall, then evaluates that setting on `ranking_evals.jsonl`. Use `--development` and `--benchmark` to supply alternate splits. The report records each split's SHA-256 hash, per-query misses, per-role results for roles present in each split, and micro-averaged recall.

Run `python full_search_eval.py` to audit the global search across configured roles and collections against a temporary synthetic database. The report includes exact ID checks, out-of-scope record checks, independently calculated counts, navigation, a routing confusion matrix, aggregate-role checks, and repeated retrieval timings. First-pass timing uses a freshly seeded database without forcing an operating-system cache reset.

Run `python full_search_eval.py --agent-only --output data/full-search-agent-evaluation.json` for the small local Ollama suite. It checks route selection, expected records, grounded answer status, search-pass limits, and elapsed time.

Run `python encoder_experiment.py` with the optional `sentence-transformers` package and a local copy of `BAAI/bge-small-en-v1.5` in the Hugging Face cache. The default CPU experiment samples up to three authorized examples per role with contrastive negatives. Use `--per-role 0` for the full synthetic training set. The comparison uses one record snapshot and rebuilds a separate pgvector index for each encoder. Model weights and the versioned evaluation report are written under `data/`.

Use `python encoder_experiment.py --calibrate-model data/full-encoder-experiment-model --output data/full-encoder-calibration.json` to tune confidence thresholds on separate development examples and evaluate the selected thresholds against the holdout. Use `python full_search_eval.py --routing-only` for the authored natural-language routing suite.

Pass both `--encoder-model` and `--encoder-calibration` to `full_search_eval.py` to run the full authorization matrix against that candidate. The command verifies that the calibration report matches the checkpoint before indexing.

Set the `rag.generate` logger to DEBUG to inspect local Ollama request outcomes, elapsed time, and provider-reported load, prompt, and generation durations in nanoseconds. The log includes token counts and derived generation speed when available.

### Phase 3 readiness and results-first answers

Send `"answer": "stream"` to `POST /api/input`. Fetch the returned `output` URL first to render the results, then open the optional `overview` URL using EventSource and the same browser session. The stream emits `pending` followed by `overview` or `unavailable`. Answers are verified against authorized excerpts before they are emitted. Exact lookups and structured searches are answered from the retrieved records.

Use `"answer": "agentic-stream"` to defer adaptive agent execution as well. The initial search receipt and matching records arrive first. A successful retry can add verified matching records to the streamed explanation.

The local Ollama runtime accepts `OLLAMA_REQUEST_TIMEOUT`, `OLLAMA_OUTPUT_TOKENS`, `OLLAMA_KEEP_ALIVE`, and optional `OLLAMA_WARM_UP`. One generation request can run at a time. Three provider failures open a 30-second circuit. Retrieval continues while generation is busy or unavailable.

Run `python phase3_readiness.py` with the optional experiment dependencies to compare the frozen encoders and reranker, fingerprint their artifacts, and measure concurrent and repeated retrieval. Use `--retrieval` and `--routing` for independently reviewed JSONL sets. The included sets are starters for the larger release benchmark.

Pass `--release-validation` to require the requested dataset sizes, balanced routing labels, role and collection coverage, and separation from the existing development and regression queries. This command checks the dataset structure. Independent label review is still required.

Use `python phase3_readiness.py --dock-only --output data/phase3-dock.json` for the collection-aware development sweep. Run `python phase3_ollama.py` to compare first-token latency and verified completion for the local 8B and 4B models on synthetic evidence.

Set `SEARCH_BGE_SHADOW=true` on a test instance to compare a sampled, authorized query against the calibrated checkpoint. Shadow logging records comparison counts and health, and the production response still comes from MiniLM. Set the flag to `false` and restart to disable the shadow worker.

Set `SEARCH_API_IDENTITIES_FILE` to enable authenticated API mode for a trusted application. The file contains a JSON array of entries with `subject`, `role`, and `tokenSha256`. Generate a random credential using `secrets.token_urlsafe(32)`, store its SHA-256 digest as a lowercase hex string in the registry, and keep the credential in your application's secret store. Your application's server sends it as an `Authorization: Bearer ...` header on both API requests. The role comes from the registry. The server denies role overrides and binds receipts to the issuing credential. Remove an entry to revoke access. Update the registry via atomic file replacement.

Authenticated mode serves the two search endpoints and disables demo pages and sample writes. Keep it on loopback behind your trusted application. Your application remains responsible for end-user sign-in and issuing or mapping credentials. Keep the registry out of version control.

Use `python phase3_readiness.py --latency-only --output data/phase3-encoder-latency.json` for fresh versus warmed encoder measurements on a prebuilt index. Use `python phase3_ollama.py --controlled --think-off --output data/phase3-ollama-controlled.json` for model-weight unload and warm-up comparisons from local synthetic evidence.

### Phase 4 release evidence

- `python phase4_validate.py --prepare-review` exports the starter cases with pending review status, provenance, and the configured synthetic authorization scope.
- `python phase4_validate.py` writes the fail-closed release decision and exits with status 2 when promotion is blocked. Candidate dataset paths can be passed with `--retrieval` and `--routing`.
- `python phase4_validate.py --diagnose` captures scoped scores and rejection reasons for the employee onboarding query. `--rollback` exercises shadow restart and receipt invalidation on a temporary authenticated service.
- `python phase4_generation.py` runs the labeled synthetic generation pilot. `python phase4_load.py` measures mixed authenticated HTTP retrieval with shadow enabled and disabled.
- `python phase4_validate.py --final-report` writes the evidence manifest and outstanding release blockers.

### Phase 5 calibration and independent review

- Run `python phase5_calibration.py` to compare development-only intermediate verification policies for moderate-confidence BGE candidates. It uses the frozen checkpoint, a locally cached cross-encoder, and temporary indexes. The earlier starter holdout is reported separately from development.
- Run `python phase5_review.py --export-drafts` to export the starter review packets. Provide independently reviewed packets with `--retrieval` and `--routing`. A review entry needs an independent reviewer, the label author in provenance, an explicit status, and an ISO timestamp with a time zone. The tool flags repeated wording and near-duplicates and freezes only review-complete datasets.
- Run `python phase5_chroma.py` to reproduce the legacy Chroma stale-ID race with concurrent synthetic reads and writes, then repeat with a shared lock. Serving pgvector follows its existing transaction path.
- Run `python phase5_load.py` for two authenticated local retrieval trials per concurrency level with shadow on and off. The report includes shadow drop counts, latency, throughput, CPU, and sampled memory. It does not use Ollama or external identity services.

### Phase 6 evaluation and reliability

- Run `python phase6_review.py` to export pending retrieval, routing, and generation drafts. The manifest fingerprints prior development and regression files and marks identical-query authorization contrasts.
- Run `python phase5_calibration.py --selective` for the frozen, unconditional, and selective reranking comparison on development and regression cases.
- Run `python phase5_chroma.py` to compare uncoordinated and locked legacy reads, test whether identical lock keys coordinate separate processes, and check readers held on an immutable namespace.
- Run `python phase5_load.py --stages` to capture request-stage timing distributions in the isolated HTTP load matrix. Worker dispatch timing begins when the server accepts a request.
- See [the staging identity plan](PHASE6_STAGING.md) for the authorization, identity, and rollback checks needed before staging can be verified.

Run retrieval evaluations with `.\.venv\Scripts\python.exe evals.py`. They use real MiniLM and pgvector with an isolated PostgreSQL database. Run the guardrail and search tests with `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`. The guardrail tests simulate provider output and require no API key.
