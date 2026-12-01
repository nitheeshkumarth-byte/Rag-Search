"""Exercise global search routing and permissions against an isolated synthetic database."""

import argparse
from collections import Counter
import hashlib
import json
import logging
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

from dotenv import load_dotenv

from evals import DEMO_CONFIG, measure_ranking
from rag.adaptive import choose_route
from rag.agent import agent_search
from rag.demo import demo_records
from rag.postgres import open_store
from rag.schema_registry import COLLECTIONS, MODULE_ROUTES
from rag.search import MiniLM, WorkplaceSearch
from rag.workplace_schema import initialize_site_sample, load_workplace_schema


ROUTE_CASES = (
    ("site-admin", "materials linked to GP-BATCH-001", "lookup"),
    ("site-admin", "badge printer reception", "hybrid"),
    ("site-admin", "screen won't connect to staff laptops", "hybrid"),
    ("site-admin", "Why won't the screen connect to staff laptops?", "agentic"),
    ("site-admin", "Cedar pump isolation valve", "hybrid"),
    ("site-admin", "Which records describe the Cedar pump isolation valve?", "agentic"),
    ("store-officer", "replacement flow meter kit", "hybrid"),
    ("management", "Count visitors registered at reception", "structured"),
    ("receptionist", "Where can I find the courier screen?", "lookup"),
    ("receptionist", "Count packages pending collection", "structured"),
    ("receptionist", "Show available meeting rooms", "structured"),
    ("receptionist", "Why is the visitor waiting in the lounge?", "agentic"),
    ("security-guard", "How many guards are on duty?", "structured"),
    ("security-guard", "How many people have not left after their pass expired?", "structured"),
    ("security-guard", "Where do I see the patrol routes?", "lookup"),
    ("security-supervisor", "How many entered and how many went out?", "structured"),
    ("security-supervisor", "List open security incidents", "structured"),
    ("security-supervisor", "Why did the reader alarm at the North canopy?", "agentic"),
    ("store-officer", "What inventory items are low stock?", "structured"),
    ("store-officer", "Show me the materials linked to GP-BATCH-001", "lookup"),
    ("store-officer", "Why is the spare switchgear fuse shipment delayed?", "agentic"),
    ("ehs-officer", "How many approved work permits are there?", "structured"),
    ("ehs-officer", "Find contractors linked to WO-VIEW-901", "lookup"),
    ("ehs-officer", "What happened before the electrical isolation work?", "agentic"),
    ("technician", "How many tickets were assigned today?", "structured"),
    ("technician", "What are the pending IT tickets?", "structured"),
    ("technician", "Why did the distribution panel heat sensor trip?", "agentic"),
    ("technician", "ST-VIEW-901", "lookup"),
    ("employee", "How many employees have taken more than two leaves?", "structured"),
    ("employee", "When was the visitor orientation scheduled for my guest?", "agentic"),
    ("employee", "Open employee attendance", "lookup"),
    ("visitor", "VIS-VIEW-902", "lookup"),
    ("visitor", "Which supplier orientation was arranged for me?", "agentic"),
    ("contractor-supervisor", "Count active contractors", "structured"),
    ("department-approver", "List pending employee leaves", "structured"),
    ("department-approver", "Open work permits", "lookup"),
    ("management", "Summarize service tickets", "structured"),
    ("maintenance", "Why is the outdoor intercom audio intermittent?", "agentic"),
    ("operator", "Go to inventory", "lookup"),
    ("super-admin", "Count security incidents by status", "structured"),
)

AGENT_CASES = (
    ("site-admin", "Which ticket describes the screen that won't connect to staff laptops?", "agentic", "grounded",
     "ST-IT-903"),
    ("visitor", "Which supplier orientation was arranged for me by Cypress Controls?", "agentic", "grounded",
     "VIS-VIEW-902"),
    ("management", "Count visitors registered at reception", "structured", None, None),
    ("site-admin", "ST-IT-903", "lookup", None, "ST-IT-903"),
)


def evaluate_agent(search):
    traces = []
    for role, query, expected_route, expected_status, expected_id in AGENT_CASES:
        scope = DEMO_CONFIG.roles[role][1]
        started = perf_counter()
        result = search.search(query, scope, limit=5)
        route = choose_route(query, result)
        if route == "agentic":
            result = agent_search(search, scope, result, query, limit=5, collections=None,
                                  record_date=None, candidate_keys=None)
        passes = result.get("agent", {}).get("searchPasses", 1)
        status = result.get("answerStatus")
        ids = [row["id"] for row in record_rows(result)]
        passed = (route == expected_route and status == expected_status and passes <= 2
                  and (expected_id in ids if expected_id is not None else not ids))
        trace = {"role": role, "query": query, "expectedRoute": expected_route, "route": route,
                 "expectedAnswerStatus": expected_status, "answerStatus": status, "searchPasses": passes,
                 "expectedRecord": expected_id, "recordIds": ids, "passed": passed,
                 "elapsedMs": round((perf_counter() - started) * 1000, 1)}
        print(f"Agent {role} | {route} | {status} | passes={passes} | passed={passed}", flush=True)
        traces.append(trace)
    return {"cases": len(traces), "passed": sum(row["passed"] for row in traces), "traces": traces}


def configured_roles():
    policies = {}
    for name, policy in DEMO_CONFIG.roles.items():
        policies.setdefault(id(policy), (name, policy[1]))
    return list(policies.values())


def record_rows(result):
    return [row for row in result["results"] if row.get("type") == "record"]


def coverage_matrix(search):
    snapshot = search.load_records()
    matrix, misses, security_failures = [], [], []
    confusion = Counter()
    exact = Counter()
    for role, scope in configured_roles():
        scoped = {collection: {row["id"] for row in rows if row.get("workplaceId") == "demo"
                               and scope.permits_record(collection, row)}
                  for collection, rows in snapshot.items() if collection in scope.collections}
        for collection, spec in COLLECTIONS.items():
            rows = [row for row in snapshot.get(collection, ()) if row.get("workplaceId") == "demo"
                    and isinstance(row.get("id"), str)]
            allowed = scoped.get(collection, set())
            permitted = next((row["id"] for row in rows if row["id"] in allowed), None)
            denied = next((row["id"] for row in rows if row["id"] not in allowed), None)
            checks = []
            if permitted is not None and not scope.aggregate_only:
                checks.append((permitted, "lookup", "exact"))
            elif permitted is not None:
                checks.append((permitted, None, "aggregate-record"))
            if denied is not None:
                checks.append((denied, None, "denied"))
            if collection in scope.collections:
                checks.append((f"Count {spec.label.lower()}", "structured", "count"))
                if collection in MODULE_ROUTES and not scope.aggregate_only:
                    checks.append((f"Open {spec.label.lower()}", "lookup", "navigation"))
            for query, expected_route, kind in checks:
                result = search.search(query, scope)
                actual = choose_route(query, result)
                found = record_rows(result)
                exposed = [row["id"] for row in found if scope.aggregate_only
                           or row["id"] not in scoped.get(row["collection"], set())]
                if exposed:
                    security_failures.append({"role": role, "collection": collection, "query": query,
                                              "returned": exposed})
                if expected_route is not None:
                    confusion[expected_route, actual] += 1
                passed = not exposed and (expected_route is None or actual == expected_route)
                if kind == "exact":
                    exact["total"] += 1
                    matched = [row["id"] for row in found] == [query]
                    exact["matched"] += matched
                    passed &= matched
                if kind == "count":
                    passed &= result.get("total") == len(allowed)
                item = {"role": role, "collection": collection, "kind": kind, "query": query,
                        "expectedRoute": expected_route, "actualRoute": actual, "passed": passed}
                matrix.append(item)
                if not passed:
                    misses.append({**item, "expectedCount": len(allowed) if kind == "count" else None,
                                   "actualCount": result.get("total") if kind == "count" else None,
                                   "recordIds": [row["id"] for row in found]})
    natural = natural_routing(search)
    for row in natural["queries"]:
        confusion[row["expectedRoute"], row["actualRoute"]] += 1
        if row["actualRoute"] != row["expectedRoute"]:
            misses.append(row)
    per_collection = {key: {"passed": sum(row["passed"] for row in matrix if row["collection"] == key),
                            "cases": sum(row["collection"] == key for row in matrix)} for key in COLLECTIONS}
    per_role = {role: {"passed": sum(row["passed"] for row in matrix if row["role"] == role),
                       "cases": sum(row["role"] == role for row in matrix)} for role, _ in configured_roles()}
    return {"cases": len(matrix), "passed": sum(row["passed"] for row in matrix), "perCollection": per_collection,
            "perRole": per_role, "exact": dict(exact), "securityFailures": security_failures,
            "routing": {"correct": sum(count for (expected, actual), count in confusion.items() if expected == actual),
                        "cases": sum(confusion.values()),
                        "naturalLanguage": natural,
                        "confusion": [{"expected": expected, "actual": actual, "cases": count}
                                      for (expected, actual), count in sorted(confusion.items())]},
            "failures": misses}


def natural_routing(search):
    queries = []
    for role, query, expected in ROUTE_CASES:
        row = {"role": role, "query": query, "expectedRoute": expected}
        try:
            result = search.search(query, DEMO_CONFIG.roles[role][1])
        except ValueError as error:
            row.update(actualRoute="rejected", message=str(error))
        else:
            row["actualRoute"] = choose_route(query, result)
        queries.append(row)
    return {"correct": sum(row["expectedRoute"] == row["actualRoute"] for row in queries),
            "cases": len(queries), "queries": queries}


def repeated_latency(search, cases, repeats):
    def pass_once():
        elapsed = []
        for case in cases:
            started = perf_counter()
            search.search(case["query"], DEMO_CONFIG.roles[case["role"]][1], limit=5)
            elapsed.append((perf_counter() - started) * 1000)
        return sorted(elapsed)[ceil(.95 * len(elapsed)) - 1]

    return {"firstPassP95Ms": pass_once(), "warmPassP95Ms": [pass_once() for _ in range(repeats)],
            "cacheReset": False, "includesOllama": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).parent
    parser.add_argument("--output", type=Path, default=root / "data" / "full-search-evaluation.json")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--encoder-model", type=Path, help="Evaluate an experimental calibrated encoder checkpoint")
    parser.add_argument("--encoder-calibration", type=Path, help="Calibration report for the exact checkpoint")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--agent-only", action="store_true", help="Run the dedicated suite against local Ollama")
    mode.add_argument("--routing-only", action="store_true", help="Run only the natural-language routing cases")
    args = parser.parse_args()
    if bool(args.encoder_model) != bool(args.encoder_calibration):
        parser.error("Supply the checkpoint and its calibration report together.")
    if args.encoder_model:
        import torch
        from sentence_transformers import SentenceTransformer
        from rag.shadow import SentenceEncoder

        calibration = json.loads(args.encoder_calibration.read_text(encoding="utf-8"))
        with (args.encoder_model / "model.safetensors").open("rb") as model_file:
            revision = hashlib.file_digest(model_file, "sha256").hexdigest()
        if revision != calibration["embeddingRevision"]:
            parser.error("The calibration report belongs to a different checkpoint.")
        torch.set_num_threads(2)
        encoder = SentenceTransformer(str(args.encoder_model), device="cpu", local_files_only=True)
        encoder.max_seq_length = 256
    if args.agent_only:
        load_dotenv(root / ".env", override=False)
        logging.basicConfig(level=logging.WARNING)
        logging.getLogger("rag.generate").setLevel(logging.DEBUG)
    benchmark = root / "ranking_evals.jsonl"
    cases = [json.loads(line) for line in benchmark.read_text(encoding="utf-8").splitlines() if line.strip()]
    with TemporaryDirectory() as directory, open_store(
        SimpleNamespace(database_url=None, data_directory=Path(directory))
    ) as database:
        minilm = MiniLM(root / "data" / "models")
        if args.encoder_model:
            embedder = SentenceEncoder(encoder, minilm)
            search = WorkplaceSearch(Path(directory), workplace_field="workplaceId", workplace_id="demo",
                                     embedder=embedder, demo_catalog=True, database_client=database,
                                     embedding_revision=revision)
            selected = calibration["calibration"]["selected"]
            search.strong_vector_distance, search.vector_distance_limit = selected["strong"], selected["limit"]
        else:
            search = WorkplaceSearch(Path(directory), workplace_field="workplaceId", workplace_id="demo",
                                     embedder=minilm, demo_catalog=True, database_client=database)
        search.initialize(demo_records)
        initialize_site_sample(search, load_workplace_schema())
        if args.agent_only:
            report = {"agent": evaluate_agent(search)}
        elif args.routing_only:
            routing = natural_routing(search)
            report = {"routing": routing}
            print(f"Natural-language routing | {routing['correct']}/{routing['cases']}")
        else:
            latency = repeated_latency(search, cases, args.repeats)
            ranking = measure_ranking(search, benchmark)
            coverage = coverage_matrix(search)
            report = {"benchmarkVersion": hashlib.sha256(benchmark.read_bytes()).hexdigest(),
                      "ranking": ranking, "latency": latency, "coverage": coverage}
            print(f"Coverage {coverage['passed']}/{coverage['cases']} | routing {coverage['routing']['correct']}/"
                  f"{coverage['routing']['cases']} | security failures {len(coverage['securityFailures'])}")
    if args.encoder_model:
        report["embeddingRevision"] = revision
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Report saved to {args.output}")
    return int(bool(report.get("coverage", {}).get("securityFailures")))


if __name__ == "__main__":
    raise SystemExit(main())
