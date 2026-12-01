"""Freeze model revisions and benchmark isolated search configurations for Phase 3."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from math import ceil, log2
from pathlib import Path
from random import Random
from statistics import mean
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

from evals import DEMO_CONFIG
from full_search_eval import ROUTE_CASES, record_rows
from rag.adaptive import choose_route
from rag.postgres import open_store
from rag.query import normalize
from rag.schema_registry import COLLECTIONS
from rag.search import MiniLM
from rag.shadow import SentenceEncoder
from rag.workplace_schema import initialize_site_sample, load_workplace_schema
from tune_search import guardrail_eval, make_search


LIMITATIONS = [
    "Starter labels have not received independent human review.",
    "Authenticated API mode requires a trusted application's identity mapping for production.",
    "Load measurements exercise in-process retrieval and do not reset OS caches.",
    "Verified answer events are streamed, not raw Ollama tokens.",
    "The experimental shadow worker has not been enabled on a live service.",
]


def read_cases(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def release_coverage(retrieval_cases, routing_cases, snapshot):
    role_names = {id(policy): role for role, policy in reversed(list(DEMO_CONFIG.roles.items()))}
    applicable = {role for role in role_names.values() if not DEMO_CONFIG.roles[role][1].aggregate_only}
    eligible_ids = {str(row["id"]): collection for collection, rows in snapshot.items()
                    if collection in COLLECTIONS for row in rows if row.get("workplaceId") == "demo" and "id" in row}
    positive = [case for case in retrieval_cases if case["relevance"]]
    counts = Counter(case["expected"] for case in routing_cases)
    covered = {eligible_ids[key] for case in positive for key in case["relevance"] if key in eligible_ids}
    return {
        "uniqueRetrievalQueries": len({normalize(case["query"]) for case in retrieval_cases}),
        "uniqueRoutingQueries": len({normalize(case["query"]) for case in routing_cases}),
        "missingRetrievalRoles": sorted(applicable - {case["role"] for case in positive}),
        "missingCollections": sorted(set(COLLECTIONS) - covered),
        "routes": dict(counts),
        "balancedRoutingTargetMet": (set(counts) == {"lookup", "structured", "hybrid", "agentic"}
                                     and len(set(counts.values())) == 1 and min(counts.values()) >= 100),
    }


def release_errors(retrieval_cases, routing_cases, regression_queries):
    retrieval_queries = {normalize(case["query"]) for case in retrieval_cases}
    routing_queries = {normalize(case["query"]) for case in routing_cases}
    counts = Counter(case["expected"] for case in routing_cases)
    errors = []
    if len(retrieval_queries) < 300:
        errors.append(f"{len(retrieval_queries)} of 300 distinct retrieval queries")
    if len(routing_queries) < 400:
        errors.append(f"{len(routing_queries)} of 400 distinct routing queries")
    if not (set(counts) == {"lookup", "structured", "hybrid", "agentic"} and len(set(counts.values())) == 1):
        errors.append("routing queries are not balanced across the four required routes")
    if (retrieval_queries | routing_queries) & regression_queries:
        errors.append("release queries overlap the development or regression sets")
    return errors

def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def percentile(values, percentile_value):
    return sorted(values)[ceil(len(values) * percentile_value) - 1]


def latency(values):
    return {f"p{pct}Ms": percentile(values, pct / 100) for pct in (50, 95, 99)}


def cold_encoder_latency(database, directory, model_dir, baseline, cases):
    cold, warm = [], []
    for case in cases:
        fresh = make_search(database, directory, MiniLM(model_dir))
        cold.append(run_search(fresh, case)[1])
        warm.append(run_search(baseline, case)[1])
    return {"cases": len(cases), "coldEncoder": latency(cold), "warmEncoder": latency(warm),
            "databasePreseeded": True, "osCacheReset": False}


def run_search(search, case, limit=20):
    scope = DEMO_CONFIG.roles[case["role"]][1]
    started = perf_counter()
    result = search.search(case["query"], scope, limit=limit)
    return result, (perf_counter() - started) * 1000


def score(labels, rows):
    selected = [row["id"] for row in rows[:5]]
    if not labels:
        return {"falsePositive": bool(rows)}
    grades = [labels.get(key, 0) for key in selected]
    dcg = sum((2**grade - 1) / log2(rank + 1) for rank, grade in enumerate(grades, 1))
    best = sum((2**grade - 1) / log2(rank + 1)
               for rank, grade in enumerate(sorted(labels.values(), reverse=True)[:5], 1))
    return {"recall5": sum(grade > 0 for grade in grades) / len(labels),
            "recall20": sum(row["id"] in labels for row in rows) / len(labels),
            "precision5": sum(grade > 0 for grade in grades) / 5,
            "mrr5": next((1 / rank for rank, grade in enumerate(grades, 1) if grade), 0),
            "ndcg5": dcg / best}


def summarize(rows):
    positive = [row for row in rows if "recall5" in row]
    negative = [row for row in rows if "falsePositive" in row]
    return {"positiveQueries": len(positive), "noResultQueries": len(negative),
            "falsePositives": sum(row["falsePositive"] for row in negative),
            **{key: mean(row[key] for row in positive)
               for key in ("recall5", "recall20", "precision5", "mrr5", "ndcg5") if positive}}


def retrieval(search, cases):
    rows = []
    for case in cases:
        result, elapsed = run_search(search, case)
        found = record_rows(result)
        rows.append({**case, **score(case["relevance"], found), "elapsedMs": elapsed,
                     "returned": [row["id"] for row in found]})
    dock, _ = run_search(search, {"role": "site-admin", "query": "dock leveller"})
    ids = [row["id"] for row in record_rows(dock)]
    return {**summarize(rows), "latency": latency([row["elapsedMs"] for row in rows]), "queries": rows,
            "perRole": {role: summarize([row for row in rows if row["role"] == role])
                        for role in sorted({row["role"] for row in rows})},
            "dockLevellerMaterialRank": ids.index("MAT-BATCH-002") + 1 if "MAT-BATCH-002" in ids else None}


def previous_evidence(data, filename, key):
    path = data / filename
    if not path.is_file():
        return None
    return {"source": filename, "sha256": digest(path),
            "result": json.loads(path.read_text(encoding="utf-8"))[key]}


def compare_intervals(reference, candidate):
    rng = Random(42)
    result = {}
    for key in ("recall5", "recall20", "ndcg5"):
        differences = [right[key] - left[key] for left, right in zip(reference["queries"], candidate["queries"], strict=True)
                       if key in left]
        if not differences:
            continue
        resamples = [mean(rng.choices(differences, k=len(differences))) for _ in range(2000)]
        result[key] = {"difference": mean(differences), "interval95": [percentile(resamples, .025),
                                                                     percentile(resamples, .975)]}
    return result


def diversify(rows, weight):
    remaining = list(rows)
    counts = Counter()
    ordered = []
    while remaining:
        best = max(range(len(remaining)), key=lambda index: (remaining[index].get("score") or 0)
                   / (1 + weight * counts[remaining[index]["collection"]]))
        row = remaining.pop(best)
        counts[row["collection"]] += 1
        ordered.append(row)
    return ordered


def dock_diagnostic(search, development):
    query = {"role": "site-admin", "query": "dock leveller"}
    initial = record_rows(run_search(search, query)[0])
    dev = [(case["relevance"], record_rows(run_search(search, case)[0])) for case in development]
    variants = [{"collectionPenalty": weight,
                 **summarize([score(labels, diversify(rows, weight)) for labels, rows in dev])}
                for weight in (0, .1, .25, .5)]
    eligible = [row for row in variants if row["recall5"] >= variants[0]["recall5"]]
    selected = max(eligible, key=lambda row: (row["ndcg5"], -row["collectionPenalty"]))
    candidate = diversify(initial, selected["collectionPenalty"])
    return {"query": query["query"], "selected": selected, "development": variants,
            "baselineRanking": [{key: row[key] for key in ("id", "collection", "score")} for row in initial],
            "selectedRanking": [row["id"] for row in candidate]}


def routing(search, cases):
    details = []
    for case in cases:
        try:
            result, _ = run_search(search, case, limit=5)
            actual = choose_route(case["query"], result)
        except ValueError:
            actual = "rejected"
        details.append({**case, "actual": actual})
    confusion = Counter((row["expected"], row["actual"]) for row in details)
    metrics = {}
    for route in sorted({row["expected"] for row in details}):
        tp = confusion[route, route]
        predictions = sum(n for (_, actual), n in confusion.items() if actual == route)
        support = sum(n for (expected, _), n in confusion.items() if expected == route)
        precision, recall = (tp / predictions if predictions else 0), tp / support
        metrics[route] = {"precision": precision, "recall": recall, "support": support,
                          "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0}
    return {"cases": len(details), "correct": sum(row["actual"] == row["expected"] for row in details),
            "macroF1": mean(row["f1"] for row in metrics.values()) if metrics else 0,
            "perRoute": metrics, "queries": details,
            "confusion": [{"expected": expected, "actual": actual, "count": count}
                          for (expected, actual), count in sorted(confusion.items())]}


class FrozenReranker:
    def __init__(self, weights):
        self.coefficients = np.asarray(weights["coefficients"])[0]
        self.intercept = weights["intercept"][0]

    def predict_proba(self, features):
        score = np.asarray(features) @ self.coefficients + self.intercept
        positive = 1 / (1 + np.exp(-score))
        return np.column_stack((1 - positive, positive))


def main():
    root = Path(__file__).parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retrieval", type=Path, default=root / "phase3_retrieval.jsonl")
    parser.add_argument("--routing", type=Path, default=root / "phase3_routing.jsonl")
    parser.add_argument("--output", type=Path, default=root / "data/phase3-production-readiness.json")
    parser.add_argument("--dock-only", action="store_true", help="Run the collection-aware development sweep")
    parser.add_argument("--latency-only", action="store_true", help="Compare cold and warm encoder instances")
    parser.add_argument("--release-validation", action="store_true",
                        help="Require release-size, balanced datasets with no regression-query overlap")
    args = parser.parse_args()
    cases, intents = read_cases(args.retrieval), read_cases(args.routing)
    if not cases or not intents:
        parser.error("Both benchmarks must contain queries.")
    previous_cases = read_cases(root / "ranking_evals.jsonl") + read_cases(root / "ranking_development.jsonl")
    regression = {normalize(case["query"]) for case in previous_cases} | {normalize(query) for _, query, _ in ROUTE_CASES}
    dataset_errors = release_errors(cases, intents, regression)
    if args.release_validation and dataset_errors:
        parser.error("; ".join(dataset_errors))
    torch.set_num_threads(2)
    data = root / "data"
    checkpoint = data / "full-encoder-experiment-model"
    calibration_path = data / "full-encoder-calibration.json"
    reranker_path = data / "search-experiment-role-holdout.json"
    calibration = json.loads(calibration_path.read_text(encoding="utf-8"))
    revision = digest(checkpoint / "model.safetensors")
    if calibration["embeddingRevision"] != revision:
        raise ValueError("The calibration does not match the frozen encoder.")
    model_paths = (checkpoint, data / "models" / "all-MiniLM-L6-v2")
    hashes = {str(path.relative_to(root)): digest(path) for folder in model_paths
              for path in folder.rglob("*") if path.is_file()}
    for path in (calibration_path, reranker_path, root / "rag/search.py", root / "rag/roles.json",
                 root / "ranking_evals.jsonl", root / "ranking_development.jsonl"):
        hashes[str(path.relative_to(root))] = digest(path)
    hashes.update(retrievalDataset=digest(args.retrieval), routingDataset=digest(args.routing))
    with TemporaryDirectory() as tmp, open_store(SimpleNamespace(database_url=None, data_directory=Path(tmp))) as db:
        path = Path(tmp)
        embedder = MiniLM(data / "models")
        baseline = make_search(db, path, embedder)
        initialize_site_sample(baseline, load_workplace_schema())
        if args.latency_only:
            measured = cold_encoder_latency(db, path, data / "models", baseline, cases[:6])
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(measured, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(measured))
            return
        if args.dock_only:
            diagnostic = dock_diagnostic(baseline, read_cases(root / "ranking_development.jsonl"))
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(diagnostic, indent=2) + "\n", encoding="utf-8")
            print(f"Dock ranking report saved to {args.output}")
            return
        snapshot = baseline.load_records()
        coverage = release_coverage(cases, intents, snapshot)
        if args.release_validation and (coverage["missingRetrievalRoles"] or coverage["missingCollections"]):
            parser.error("Retrieval labels must cover all applicable roles and all searchable collections.")
        role_config = DEMO_CONFIG.roles
        for case in cases:
            scope = role_config[case["role"]][1]
            authorized = {str(row.id) for row in baseline._documents(snapshot, scope).values()}
            if set(case["relevance"]) - authorized:
                raise ValueError(f"Benchmark labels include unavailable records for {case['role']}: {case['query']}")
        first = retrieval(baseline, cases)
        first["indexNamespace"] = baseline.vectors.namespace
        with ThreadPoolExecutor(max_workers=4) as pool:
            concurrent = list(pool.map(lambda case: run_search(baseline, case), cases))
        repeats = [[run_search(baseline, case)[1] for case in cases] for _ in range(3)]
        reports = {"hybrid": first}
        for name, model_name, index_revision in (
            ("pretrainedBge", "BAAI/bge-small-en-v1.5", "BAAI/bge-small-en-v1.5-pretrained"),
            ("frozenBge", str(checkpoint), revision + ":" + digest(calibration_path)),
        ):
            model = SentenceTransformer(model_name, device="cpu", local_files_only=True)
            model.max_seq_length = 256
            candidate = make_search(db, path, SentenceEncoder(model, embedder), embedding_revision=index_revision)
            selected = calibration["calibration"]["selected"]
            candidate.strong_vector_distance, candidate.vector_distance_limit = selected["strong"], selected["limit"]
            candidate.replace_records(snapshot)
            reports[name] = retrieval(candidate, cases)
            reports[name]["indexNamespace"] = candidate.vectors.namespace
            reports[name]["guardrails"] = guardrail_eval(candidate)
        candidate.reranker = FrozenReranker(json.loads(reranker_path.read_text(encoding="utf-8"))["reranker"])
        candidate.hybrid_weight = .9
        reports["frozenBgeWithReranker"] = retrieval(candidate, cases)
        reports["frozenBgeWithReranker"]["indexNamespace"] = candidate.vectors.namespace
        route_report = routing(baseline, intents)
    report = {"artifacts": hashes, "snapshotVersion": hashlib.sha256(
                  json.dumps(snapshot, sort_keys=True).encode()).hexdigest(),
              "retrieval": reports, "routing": route_report,
              "pairedIntervals": {name: compare_intervals(first, result)
                                  for name, result in reports.items() if name != "hybrid"},
              "load": {"workers": 4, "requests": len(concurrent),
                       "concurrentLatency": latency([elapsed for _, elapsed in concurrent]),
                       "warmPasses": [latency(values) for values in repeats], "osCacheReset": False},
              "previousSyntheticEvidence": {
                  "security": previous_evidence(data, "full-search-calibrated-evaluation.json", "coverage"),
                  "agent": previous_evidence(data, "full-search-agent-diagnostics.json", "agent"),
              },
              "phase3Ollama": previous_evidence(data, "phase3-ollama.json", "runs"),
              "controlledOllama": previous_evidence(data, "phase3-ollama-controlled.json", "runs"),
              "knownLimitations": LIMITATIONS,
              "releaseCoverage": coverage,
              "releaseDatasetErrors": dataset_errors,
              "deployment": {"promoted": False, "retrievalCaseTarget": 300, "routingCaseTarget": 400,
                             "retrievalCases": len(cases), "routingCases": len(intents),
                             "productionIdentityIntegration": False,
                             "recommendation": "Keep the current hybrid baseline and validate BGE in an isolated shadow deployment."}}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Phase 3 report saved to {args.output}")


if __name__ == "__main__":
    main()
