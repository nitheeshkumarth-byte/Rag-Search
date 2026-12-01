"""Produce a fail-closed release decision or a synthetic ranking diagnosis."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace


ROOT = Path(__file__).parent
DATA = ROOT / "data"
QUERY = "Visitor check-in for my guest at the vendor onboarding session"
RECORD = "VIS-VIEW-901"
ROUTES = {"lookup", "structured", "hybrid", "agentic"}


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def fingerprint(path):
    return sha256(path.read_bytes()).hexdigest()


def dataset_status(path, *, routing=False):
    from rag.query import normalize

    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    grouped = Counter(row.get("expected") for row in rows) if routing else Counter()
    target = 400 if routing else 300
    distinct = len({normalize(row["query"]) for row in rows if normalize(row["query"])})
    required = {"id", "query", "userContext", "expectedScope", "collections", "labelReview", "provenance",
                "expected" if routing else "relevance"}
    complete = [row for row in rows if required <= row.keys()]
    identifiers = [row["id"] for row in complete]
    reviewed_ids = {row["id"] for row in complete if isinstance(row["labelReview"], dict)
                    and row["labelReview"].get("status") == "approved"
                    and row["labelReview"].get("reviewer") and row["provenance"]}
    balanced = (set(grouped) == ROUTES and len(set(grouped.values())) == 1) if routing else None
    return {"cases": len(rows), "distinct": distinct, "target": target, "completeMetadata": len(complete),
            "claimedApprovals": len(reviewed_ids), "uniqueCaseIds": len(set(identifiers)) == len(rows),
            "balanced": balanced, "countsByRoute": dict(grouped), "sha256": fingerprint(path),
            "reviewVerified": False}


def review_packets(retrieval_path, routing_path, output):
    from rag.collection_samples import collection_samples
    from rag.ifms_samples import register_samples
    from rag.site_sample import perspective_records, security_records, site_sample
    from rag.workplace_schema import load_workplace_schema

    models = load_workplace_schema()["models"]
    known = {}
    for fixture in (site_sample(models), perspective_records(), security_records(models),
                    collection_samples(), register_samples()):
        for collection, rows in fixture.items():
            known.update({row["id"]: collection for row in rows if "id" in row})
    roles = json.loads((ROOT / "rag" / "roles.json").read_text(encoding="utf-8"))["roles"]
    output.mkdir(parents=True, exist_ok=True)
    summary = {}
    for category, path in (("retrieval", retrieval_path), ("routing", routing_path)):
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        target = output / f"phase4-{category}-review.jsonl"
        packet = []
        for index, row in enumerate(rows, 1):
            role = row["role"]
            policy = roles[role]
            label_collections = sorted({known[key] for key in row.get("relevance", {}) if key in known})
            packet.append({**row, "id": f"P4-{category.upper()}-{index:03}",
                           "userContext": {"role": role, "environment": "synthetic fixture"},
                           "expectedScope": {key: value for key, value in policy.items()
                                             if key not in {"label", "visible"}},
                           "collections": label_collections,
                           "labelReview": {"status": "pending"},
                           "provenance": {"source": path.name, "sourceSha256": fingerprint(path),
                                          "sourceCase": index, "purpose": "starter for independent review"}})
        target.write_text("".join(json.dumps(row) + "\n" for row in packet), encoding="utf-8")
        summary[category] = dataset_status(target, routing=category == "routing")
    write_report(output / "phase4-label-review.json", {"datasets": summary, "independentReviewComplete": False})


def release_decision(retrieval, routing):
    gates = {
        "retrievalDataset": {"status": "fail" if retrieval["distinct"] < 300 else "unverified"},
        "routingDataset": {"status": "fail" if routing["distinct"] < 400 or not routing["balanced"] else "unverified"},
        "independentLabelReview": {"status": "unverified", "reason": "No independent review record supplied."},
        "productionIdentity": {"status": "unverified", "reason": "Only the isolated local credential registry was tested."},
        "authorization": {"status": "unverified", "reason": "Synthetic coverage does not establish production authorization."},
        "regressions": {"status": "unverified", "reason": "A release-specific regression attestation is required."},
        "retrievalAcceptance": {"status": "unverified", "reason": "Independent evaluation and agreed thresholds required."},
        "generationAcceptance": {"status": "unverified", "reason": "100-task controlled suite and agreed thresholds required."},
        "performanceAcceptance": {"status": "unverified", "reason": "Production-like workload and agreed latency limits required."},
        "rollback": {"status": "unverified", "reason": "A production-equivalent rollback has not been validated."},
    }
    eligible = all(gate["status"] == "pass" for gate in gates.values())
    return {"decision": "eligible_for_manual_review" if eligible else "blocked", "eligibleForPromotion": eligible,
            "servingBaseline": "MiniLM hybrid",
            "datasets": {"retrieval": retrieval, "routing": routing}, "gates": gates}


def rank_of(items, target):
    return next((index for index, key in enumerate(items, 1) if key == target), None)


def capture(search, scope):
    from rag.search import WorkplaceSearch

    with search._transaction():
        snapshot = search._snapshot()
        documents = search._documents(snapshot["collections"], scope)
        target = next(row.key for row in documents.values() if row.id == RECORD)
        audit = {}
        scores = WorkplaceSearch._rank(search, QUERY, documents, snapshot["vectorRefs"], 20, audit=audit)
        semantic = dict(audit["rawSemantic"])
        distance = semantic.get(target)
        if distance is None:
            ids = snapshot["vectorRefs"].get(target, {}).get("ids", ())
            if ids:
                target_result = search.vectors.query(ids=list(ids), query_embeddings=search.embed([QUERY]),
                                                     n_results=1, include=["distances"])
                values = target_result["distances"][0]
                distance = values[0] if values else None
    rank = rank_of(sorted(scores, key=lambda key: (-scores[key], key)), target)
    if rank is not None:
        reason = None if rank <= 5 else "outside_top_five"
    elif target not in semantic:
        reason = "outside_semantic_candidate_pool_and_no_keyword_admission"
    elif distance > search.vector_distance_limit:
        reason = "above_vector_distance_limit_and_no_keyword_admission"
    elif target not in audit["semantic"]:
        reason = "weak_semantic_match_without_required_keyword_support_or_clear_lead"
    else:
        reason = "outside_fusion_candidate_limit"
    return {"rawCosineSimilarity": None if distance is None else 1 - distance, "rawCosineDistance": distance,
            "rawSemanticRank": rank_of(semantic, target), "keywordScore": audit["keywordScores"].get(target, 0),
            "fullKeywordSupport": target in audit["lexicalSupported"],
            "keywordRank": rank_of(audit["keywords"], target), "semanticRankAfterThresholds": rank_of(audit["semantic"], target),
            "combinedScore": scores.get(target, 0), "hybridRank": rank, "rejectionReason": reason,
            "thresholds": {"strong": search.strong_vector_distance, "limit": search.vector_distance_limit}}


def diagnose():
    import torch
    from sentence_transformers import SentenceTransformer
    from evals import DEMO_CONFIG
    from rag.postgres import open_store
    from rag.query import plan_query
    from rag.search import MiniLM, STRONG_VECTOR_DISTANCE, VECTOR_DISTANCE_LIMIT
    from rag.shadow import SentenceEncoder, checkpoint_signature
    from rag.workplace_schema import initialize_site_sample, load_workplace_schema
    from tune_search import make_search

    torch.set_num_threads(2)
    checkpoint = DATA / "full-encoder-experiment-model"
    calibration_path = DATA / "full-encoder-calibration.json"
    calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
    signature = checkpoint_signature(checkpoint)
    if signature.get("model.safetensors") != calibration["embeddingRevision"]:
        raise ValueError("Calibration and BGE checkpoint do not match.")
    scope = DEMO_CONFIG.roles["employee"][1]
    with TemporaryDirectory() as tmp, open_store(SimpleNamespace(database_url=None, data_directory=Path(tmp))) as db:
        directory = Path(tmp)
        mini = MiniLM(DATA / "models")
        baseline = make_search(db, directory, mini)
        initialize_site_sample(baseline, load_workplace_schema())
        baseline_result = baseline.search(QUERY, scope, limit=5)
        plan = plan_query(QUERY, baseline.now().date())
        results = {"minilm": capture(baseline, scope)}
        for label, name, revision in (
            ("pretrainedBge", "BAAI/bge-small-en-v1.5", "bge-small-pretrained-phase4"),
            ("frozenBge", str(checkpoint), calibration["embeddingRevision"] + ":phase4"),
        ):
            model = SentenceTransformer(name, device="cpu", local_files_only=True)
            model.max_seq_length = 256
            search = make_search(db, directory, SentenceEncoder(model, mini), embedding_revision=revision)
            search.replace_records(baseline.load_records())
            search.strong_vector_distance, search.vector_distance_limit = STRONG_VECTOR_DISTANCE, VECTOR_DISTANCE_LIMIT
            before = capture(search, scope)
            selected = calibration["calibration"]["selected"]
            search.strong_vector_distance, search.vector_distance_limit = selected["strong"], selected["limit"]
            results[label] = {"beforeCalibration": before, "afterCalibration": capture(search, scope),
                              "topFive": [row["id"] for row in search.search(QUERY, scope, limit=5)["results"]]}
    return {"query": QUERY, "record": RECORD, "role": "employee", "queryPlan": {"intent": plan.intent,
             "collection": plan.collection}, "authorization": {"collection": "visitors", "targetPermitted": True},
            "minilmTopFive": [row["id"] for row in baseline_result["results"]], "ranking": results,
            "modelWeightsSha256": calibration["embeddingRevision"], "calibrationSha256": fingerprint(calibration_path)}


def rollback_smoke():
    from threading import Thread
    from urllib.error import HTTPError
    from urllib.request import Request, urlopen
    import torch
    from api import SearchServer
    from rag.demo import demo_records
    from rag.identity import ApiIdentities
    from rag.postgres import open_store
    from rag.roles import load_roles
    from rag.search import MiniLM, WorkplaceSearch
    from rag.shadow import ShadowSearch

    torch.set_num_threads(2)
    token = "a" * 43
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    request_body = json.dumps({"query": "Tata Steel", "answer": False}).encode()
    roles = load_roles()
    with TemporaryDirectory() as tmp, open_store(SimpleNamespace(database_url=None, data_directory=Path(tmp))) as db:
        directory = Path(tmp)
        baseline = WorkplaceSearch(directory, workplace_field="workplaceId", workplace_id="demo",
                                   embedder=MiniLM(DATA / "models"), demo_catalog=True, database_client=db)
        baseline.initialize(demo_records)
        registry = directory / "identities.json"
        write_report(registry, [{"subject": "synthetic-rollback", "role": "receptionist",
                                 "tokenSha256": sha256(token.encode()).hexdigest()}])
        identities = ApiIdentities(registry, roles.roles)
        shadow = ShadowSearch(baseline, DATA / "full-encoder-experiment-model",
                              DATA / "full-encoder-calibration.json", sample_every=1)

        def serve_once(worker, old_receipt=None):
            with SearchServer(0, baseline, False, role_config=roles, shadow=worker, identities=identities) as server:
                server.ready.set()
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                origin = f"http://127.0.0.1:{server.server_port}"
                try:
                    if old_receipt is not None:
                        try:
                            with urlopen(Request(origin + old_receipt, headers=headers), timeout=10):
                                raise AssertionError("A receipt survived server restart.")
                        except HTTPError as error:
                            if error.code != 404:
                                raise
                    with urlopen(Request(origin + "/api/input", data=request_body, headers=headers), timeout=20) as response:
                        receipt = json.load(response)["output"]
                    with urlopen(Request(origin + receipt, headers=headers), timeout=20) as response:
                        output = json.load(response)
                    if worker is not None:
                        if not worker.slot.acquire(timeout=120):
                            raise TimeoutError("The synthetic shadow worker did not finish.")
                        worker.slot.release()
                        if worker.candidate is None or worker.candidate.load_records() != baseline.load_records():
                            raise RuntimeError("The synthetic shadow candidate did not index the snapshot.")
                    return [row["id"] for row in output["results"]], receipt
                finally:
                    server.shutdown()
                    thread.join()

        enabled, receipt = serve_once(shadow)
        disabled, _ = serve_once(None, old_receipt=receipt)
        if enabled != disabled or not enabled or shadow.candidate.vectors.namespace == baseline.vectors.namespace:
            raise AssertionError("Shadow rollback changed baseline results or shared the index.")
        return {"status": "passed", "environment": "temporary synthetic HTTP and pgvector",
                "baselineRecords": enabled, "separateIndexes": True, "oldReceiptRejected": True,
                "resultsPreservedAfterDisablingShadow": True, "productionRollbackVerified": False}


def final_report():
    names = {
        "releaseDecision": "phase4-release-decision.json",
        "labelReview": "phase4-label-review.json",
        "rankingDiagnostic": "phase4-onboarding-diagnostic.json",
        "modelComparison": "phase3-production-readiness.json",
        "developmentCalibration": "full-encoder-calibration.json",
        "developmentFusion": "search-experiment-phase2.json",
        "generation": "phase4-generation-comparison.json",
        "syntheticAuthenticationAudit": "phase3-auth-shadow-smoke.json",
        "concurrentPerformance": "phase4-concurrent-performance.json",
        "rollbackValidation": "phase4-rollback-validation.json",
    }
    evidence = {name: {"file": file, "sha256": fingerprint(DATA / file)} if (DATA / file).is_file() else None
                for name, file in names.items()}
    return {"productionRelease": "blocked", "liveServiceModified": False, "experimentalModelPromoted": False,
            "productionIdentityIntegrated": False, "evidence": evidence,
            "remainingBlockers": ["Independent retrieval and routing dataset coverage and label review",
                                  "Integration and audit of the application's actual identity provider",
                                  "Full generation suite and agreed production acceptance thresholds",
                                  "Production-equivalent workload, security, and rollback validation"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--diagnose", action="store_true")
    mode.add_argument("--rollback", action="store_true")
    mode.add_argument("--prepare-review", action="store_true")
    mode.add_argument("--final-report", action="store_true")
    parser.add_argument("--retrieval", type=Path, default=ROOT / "phase3_retrieval.jsonl")
    parser.add_argument("--routing", type=Path, default=ROOT / "phase3_routing.jsonl")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.final_report:
        output = args.output or DATA / "phase4-final-report.json"
        write_report(output, final_report())
        print(output)
        return 0
    if args.prepare_review:
        review_packets(args.retrieval, args.routing, args.output or DATA)
        return 0
    if args.diagnose:
        output = args.output or DATA / "phase4-onboarding-diagnostic.json"
        write_report(output, diagnose())
        print(output)
        return 0
    if args.rollback:
        output = args.output or DATA / "phase4-rollback-validation.json"
        write_report(output, rollback_smoke())
        print(output)
        return 0
    output = args.output or DATA / "phase4-release-decision.json"
    decision = release_decision(dataset_status(args.retrieval), dataset_status(args.routing, routing=True))
    write_report(output, decision)
    print(f"Release blocked. Report written to {output}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
