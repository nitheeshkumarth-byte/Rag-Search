# Phase 6 staging identity plan

The authorized scope is the isolated test runner. Super Admin is the requested test role. An actual staging provider, issuer, audience, tenant claim, and credential-access process have yet to be supplied.

## Integration contract

The trusted application passes a bearer credential to the two existing search endpoints. The identity adapter verifies the credential and returns a server-resolved principal and role scope. The scope must bind tenant, site, user ownership, and assignments using trusted claims and current server policy. Resolve the tenant and credential before retrieval. Bind receipts, conversation state, and streamed answers to that identity and policy revision. Recheck permissions before releasing a stored result or verified answer.

The local credential registry supports synthetic testing. Staging integration requires the actual provider's credential format, issuer or discovery URL, audience, role and tenant mapping, revocation semantics, and approved secret-store or access procedure. Start staging tests only after the owner authorizes that environment and test identities.

## Staging checks

| Scenario | Expected result |
|---|---|
| Super Admin in the assigned tenant | Approved cross-site records are visible within the tenant. |
| Same search as Site Admin | Records outside the assigned site stay hidden. |
| Super Admin from another tenant | Exact IDs, counts, hybrid results, and streaming reveal no records from the first tenant. |
| Expired or revoked credential | Both endpoints reject it. A stream in flight emits no protected evidence after revocation. |
| Client supplies an elevated role | The trusted mapping governs access and the override is rejected. |
| A second user reads a receipt or conversation | The service rejects the request, even when both users have the same role. |
| Assignment or ownership changes | A stale receipt stops serving data and a new search uses the updated scope. |
| Provider keys rotate or introspection is unavailable | Verification follows the provider's documented rotation and failure rules. |
| Rollback to the frozen baseline | Baseline results and permissions pass the same checks. Previous valid credentials follow the provider's policy. |

## External dependencies

- The project owner supplies the staging URL, authorizes access, and shares the non-secret integration specification.
- An authorized credential holder provisions staged Super Admin, Site Admin, and restricted identities through the approved secret store.
- Independent reviewers approve the retrieval, routing, and generation labels. Reviewed final cases stay disjoint from development and regression cases.
- Release owners agree the evaluation and latency thresholds and approve a production-equivalent rollback drill.
