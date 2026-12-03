# Workplace Global Search module

This module indexes workplace records in PostgreSQL with pgvector. It resolves exact identifiers and structured counts directly, and combines keyword matching with vector similarity for free-text searches. Role policy scopes records before retrieval. Optional local Ollama answers verify citations against authorized excerpts.

Graph retrieval supports up to five recorded relationships, with up to four intermediate collections listed in order after `via`. Try `Worker attendance linked to ST-MODULE-002 via assets, materials, contractor companies, contractors` for five hops. The two-hop vendor query `Which vendors delivered parts for assets with open service tickets?` starts from unresolved tickets and selects received inward deliveries. Every step uses authorized records, and hybrid ranking orders eligible graph matches within the requested result limit. Live integrations need to include `assetId` in their verified projections for tickets and material deliveries to enable the asset links.

When an agentic search needs a second pass, Ollama can rewrite the question into workplace search terms. Set `SEARCH_ENABLE_HYDE=true` to also have that same planner call generate a hypothetical passage. The retry uses the rewrite for keyword matching and embeds the hypothetical passage for vector matching. The original question is answered using authorized records, and exact lookups and structured queries continue to use their direct routes.

## Run locally

```powershell
python -m pip install -r requirements.txt
python api.py --port 8775
```

For development reload, run `uvicorn api:app --reload --port 8775`. Omit `--port 8775` to use Uvicorn's default port and open `http://127.0.0.1:8000/docs`.

Open the [search demo](http://127.0.0.1:8775/search), [Swagger UI](http://127.0.0.1:8775/docs), [ReDoc](http://127.0.0.1:8775/redoc), or the [OpenAPI schema](http://127.0.0.1:8775/openapi.json).

The service starts its bundled PostgreSQL database unless you set `SEARCH_DATABASE_URL`. `SEARCH_DATA_DIR` holds local index and model data. Set `SEARCH_ENABLE_OLLAMA=false` for retrieval without model-generated answers. See [.env.example](.env.example) for settings.

## Search endpoints

| Endpoint | Purpose |
|---|---|
| `POST /api/input` | Submit a query. HTTP 201 returns a request ID, the `output` URL, and an optional `overview` URL. |
| `GET /api/output` | Read the results or a verified overview at the URL returned by the input endpoint. |

The input accepts `query`, optional `limit` from 1–20, `mode`, `answer`, `filters`, `role`, and `conversation_id`. Filters support collection IDs, such as `serviceTickets`, and dates in `YYYY-MM-DD` format. Output includes the intent, authorized records, a summary, and an exact total when supported.

## Connect a frontend

For a same-origin demo page, use the URLs in the receipt and let the browser carry the session cookie.

```javascript
async function workplaceSearch(query) {
  const submitted = await fetch("/api/input", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query, answer: "agentic-stream" })
  });
  const receipt = await submitted.json();
  if (!submitted.ok) throw new Error(receipt.error);

  const response = await fetch(receipt.output);
  const results = await response.json();
  if (!response.ok) throw new Error(results.error);
  return { results, overviewUrl: receipt.overview };
}
```

Render the records as soon as the output request completes. If an overview URL is present, open it with `EventSource` and handle `pending`, `overview`, and `unavailable`. Close the stream after its final event, and keep the results visible if generation fails. Use `"answer": false` for results only or `"answer": "stream"` for a verified explanation without an agent refinement pass.

For follow-ups, send `"conversation_id": null` on the first request and the returned ID on subsequent requests. Keep the same session and role. Omit the field for stateless search.

## Authenticated applications

Set `SEARCH_API_IDENTITIES_FILE` to enable the module's trusted credential registry. Your application server sends `Authorization: Bearer <credential>` on both requests and any overview request. Keep the credential server-side and forward the stream through your application backend where needed. The credential sets the role. Use the receipt URLs unchanged. A receipt stops working if the credential or authorized snapshot changes.

Authenticated mode disables demo pages and sample writes. The module enforces loopback Host and Origin rules. A separate website can call it from a trusted backend or through a same-origin proxy that supplies the expected upstream Host.

## Errors

| Status | Meaning |
|---|---|
| 400 | Invalid search input or request ID |
| 401 | Bearer credential missing or invalid |
| 403 | Origin, role, or action denied |
| 404 | Receipt, conversation, or overview unavailable |
| 503 | Search, identity verification, or scope verification unavailable |

Error responses include an `error` message and may include a machine-readable `code`.
