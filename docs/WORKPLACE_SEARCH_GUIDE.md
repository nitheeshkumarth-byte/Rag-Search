# Workplace Global Search

Module guide and demo runbook

3 December 2026

Use this module to search workplace operations from a single interface. The demo covers visitors, gate passes, material movements, contractors and permits, reception, guard patrols, enterprise assets, and service tickets. The seed records are synthetic.

## Start the demo

From the project folder, activate the Python environment, install the pinned dependencies and start the FastAPI app.

```powershell
python -m pip install -r requirements.txt
python api.py --port 8775
```

Open the [search demo](http://127.0.0.1:8775/search) or the [interactive API reference](http://127.0.0.1:8775/docs). The app also serves [ReDoc](http://127.0.0.1:8775/redoc) and the [OpenAPI contract](http://127.0.0.1:8775/openapi.json).

## How retrieval works

**Direct and structured search.** Exact IDs and supported counts, dates and status filters run through deterministic retrieval.

**Hybrid search.** In-memory BM25 ranks keyword matches. MiniLM generates 384-dimensional embeddings. pgvector compares eligible chunks by cosine distance, and reciprocal rank fusion combines the lists. Record text uses non-overlapping chunks of up to 240 MiniLM tokens.

**Graph search.** The module follows explicit relationships for up to five hops. It enforces permissions at every hop and ranks the eligible endpoints.

**Agentic search.** When evidence is weak, Ollama can propose one scoped rewrite. Optional HyDE embeds a hypothetical passage for the retry. The answer uses verified excerpts from authorized records.

[README.md](../README.md) · [MODULE_API.md](../MODULE_API.md) · [rag/search.py](../rag/search.py) · [rag/minilm.py](../rag/minilm.py)

## Run a short live demonstration

**1. Show a linked ticket.** Select Super Admin and ask “Service tickets linked to AST-OPS-001”. The result explains that ticket ST-OPS-001 is closed and that the inspection laptop failed to install antivirus definitions. Open the pinned full passage.

**2. Cross three record types.** Ask “Which vendors delivered parts for assets with open service tickets?” The path starts at open service tickets, reaches the affected asset, and finds received material deliveries. The sample vendors are Quartz Office Systems and Demo Orchard Supplies.

**3. Follow five relationships.** Ask “Worker attendance linked to ST-MODULE-002 via assets, materials, contractor companies, and contractors”. The last record shows the contractor’s attendance. Try a role with narrower access and compare the evidence.

**4. Verify an exact count.** Ask “How many entry passes were issued?” and then ask “How many QR codes were generated for entry?” Both questions use the same issuance events within the role’s scope.

**5. Show insufficient evidence.** Ask “Did the warehouse catch fire?” The MiniLM baseline evaluation expects the module to abstain when authorized records do not establish a fire.

## Inspect the local database

PostgreSQL stores the document snapshots and pgvector chunks. The normalized demo tables are under ifms_demo. In pgAdmin, use host 127.0.0.1 and database and user postgres. With bundled PostgreSQL, read the active port from line four of data/postgres/postmaster.pid after startup. Use the password from data/postgres.password locally.

```sql
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'ifms_demo'
ORDER BY table_name
```

[README.md](../README.md) · [rag/collection_samples.py](../rag/collection_samples.py) · [rag/ifms_demo.sql](../rag/ifms_demo.sql) · [evals.py](../evals.py)

## Integrate an existing frontend

**Submit the query.** Send POST /api/input with query and optional answer, limit, filters or conversation_id. The limit accepts 1 through 20. The server returns HTTP 201 with requestId, output and, when available, overview.

```json
{"query":"Service tickets linked to AST-OPS-001","answer":"agentic-stream","limit":10}
```

**Fetch results.** Call the returned output URL as supplied. It uses GET /api/output and returns the retrieval intent, authorized records, a summary, and an exact total when supported. Render the records immediately.

**Stream an overview.** Open the returned overview URL when present. Handle pending, overview and unavailable events. Keep the original results visible if the overview fails.

**Handle follow-ups.** Send conversation_id as null to start and reuse the returned ID with the same session and role. Conversation state expires after inactivity and clears on restart. Omit the field for stateless requests.

## Set the trust boundary

Resolve identity on the trusted application backend. Configure SEARCH_API_IDENTITIES_FILE for the module’s credential registry and send the bearer credential on input, output and overview requests. Keep that credential server-side. Authenticated mode disables the demo pages and sample writes.

Map host records into the verified field projection and publish snapshots through a trusted writer. Set SEARCH_DATABASE_URL for an external PostgreSQL instance with pgvector. The normalized demo schema is an example data set. Host applications remain responsible for their own source records and identity mappings.

[README.md](../README.md) · [MODULE_API.md](../MODULE_API.md) · [.env.example](../.env.example) · [rag/identity.py](../rag/identity.py)

## Evaluation and release status

The 3 December 2026 run passed all 66 automated tests and all 49 baseline retrieval evaluations. The BGE v2 experiment trained on 153 role-scoped pairs, including 69 pairs from newer workflow fixtures.

**MiniLM serving baseline.** Recall at 5 was 87.5% and Recall at 20 was 93.8% on the eight-query synthetic holdout.

**Experimental BGE v2.** Recall at 5 was 93.8% and Recall at 20 was 100.0% on the same holdout. The candidate passed 19 of 20 guardrail checks.

**Remaining failure.** BGE returned a match for the warehouse-fire query despite insufficient evidence. Development-only threshold calibration did not resolve that case. MiniLM continues to serve search.

These results describe a small synthetic holdout and a local regression suite. Release decisions require independently reviewed, broader evaluations and deployment-specific identity and rollback checks.

## Repeat the checks

```powershell
python -m unittest discover -s tests
python evals.py
```

Use the same evaluation inputs and record snapshot for encoder comparisons. Keep experimental weights and reports versioned, and keep development tuning separate from held-out evaluation.

## Runtime settings

**Search.** MiniLM serves the embedding path. PostgreSQL holds search records and vectors. Graph queries use the same authorized data.

**Answers.** The local configuration uses Ollama llama3.1:8b with generation temperature 0. SEARCH_ENABLE_HYDE controls the optional passage on agentic retries.

The versioned local report is `data/bge-workflow-2026-12-03-v2.json`. [Evaluation runner](../evals.py)
