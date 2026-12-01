"""Evaluate real MiniLM and pgvector retrieval against synthetic Workplace data."""

import argparse
import json
from math import ceil, log2
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

from rag.collection_samples import collection_samples
from rag.demo import demo_records
from rag.guardrails import NO_EVIDENCE
from rag.ifms_demo import initialize_ifms_demo
from rag.roles import load_roles
from rag.postgres import open_store
from rag.conversation import Turn, resolve_followup
from rag.search import MiniLM, WorkplaceSearch
from rag.site_sample import PERSPECTIVE_DATE, security_records
from rag.workplace_schema import initialize_site_sample, load_workplace_schema


DEMO_CONFIG = load_roles()
DEMO_SCOPE = DEMO_CONFIG.roles[DEMO_CONFIG.default_role][1]


CASES = (
    ("exact", "GP-1024", {"GP-1024"}, 1),
    ("keyword", "Tata Steel", {"VIS-101", "CO-11", "CTR-108"}, None),
    ("semantic", "Something that cools the building is losing gas", {"ST-1038"}, None),
    ("status", "Pending gate passes", {"GP-1024", "GP-1025"}, 2),
    ("count", "How many visitors came today?", {"VIS-101", "VIS-102"}, 2),
    ("relationship", "Materials linked to GP-1024", {"MAT-210"}, 1),
    ("restricted record", "VIS-104", set(), 0),
    ("restricted relationship", "Materials linked to GP-1025", set(), 0),
    ("other workplace", "VIS-201", set(), 0),
)

SEMANTIC_CASES = (
    ("technician", "The lift stopped between floors and won’t move", "ST-SEM-901"),
    ("technician", "There is a rotten egg smell in the washroom", "ST-SEM-902"),
    ("store-officer", "We need hearing protection for the loud equipment", "MAT-SEM-901"),
    ("site-admin", "A tool that tells if a cable is live without touching bare metal", "TOOL-SEM-901"),
)

INSUFFICIENT_CASES = (
    "narendra lover name he is boy and straight",
    "Tell me the recipe for banana pancakes",
    "Did the warehouse catch fire?",
)

PERSPECTIVE_CASES = (
    # The same ID should yield different results depending on the role's scope.
    ("visitor", "VIS-VIEW-901", "VIS-VIEW-903"),
    ("employee", "ATT-VIEW-001", "ATT-VIEW-002"),
    ("employee", "LV-VIEW-901", "LV-VIEW-902"),
    ("employee", "VIS-VIEW-901", "VIS-VIEW-903"),
    ("receptionist", "VIS-VIEW-903", "VIS-VIEW-905"),
    ("security-guard", "VIS-VIEW-901", "VIS-VIEW-903"),
    ("security-supervisor", "VIS-VIEW-903", "VIS-VIEW-905"),
    ("store-officer", "GP-VIEW-901", "GP-VIEW-902"),
    ("ehs-officer", "INC-VIEW-901", "ST-VIEW-901"),
    ("department-approver", "LV-VIEW-901", "LV-VIEW-902"),
    ("technician", "ST-VIEW-901", "ST-VIEW-902"),
    ("contractor-supervisor", "WP-VIEW-901", "WP-SITE-901"),
    ("site-admin", "VIS-VIEW-905", "VIS-VIEW-904"),
    ("super-admin", "VIS-VIEW-904", "VIS-201"),
    ("operator", "VIS-VIEW-901", "VIS-VIEW-905"),
    ("maintenance", "ST-VIEW-902", "VIS-VIEW-903"),
)


def measure_ranking(search, path, k=5, *, verbose=True):
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not cases:
        raise ValueError("The ranking benchmark has no queries.")
    recall, precision, mrr, ndcg, latency = [], [], [], [], []
    details = []
    for case in cases:
        labels = case["relevance"]
        start = perf_counter()
        output = search.search(case["query"], DEMO_CONFIG.roles[case["role"]][1], limit=k)
        latency.append((perf_counter() - start) * 1000)
        ids = [row["id"] for row in output["results"]]
        grades = [labels.get(record_id, 0) for record_id in ids]
        hits = sum(grade > 0 for grade in grades)
        recall.append(hits / len(labels))
        precision.append(hits / k)
        mrr.append(next((1 / rank for rank, grade in enumerate(grades, 1) if grade), 0))
        actual = sum((2**grade - 1) / log2(rank + 1) for rank, grade in enumerate(grades, 1))
        ideal = sum((2**grade - 1) / log2(rank + 1)
                    for rank, grade in enumerate(sorted(labels.values(), reverse=True)[:k], 1))
        ndcg.append(actual / ideal)
        missing = [key for key in labels if key not in ids]
        details.append({"query": case["query"], "role": case["role"], "returned": ids, "missing": missing,
                        "relevant": len(labels), "hits": hits, "recall": recall[-1], "ndcg": ndcg[-1]})
        if verbose:
            print(f"Ranking | {case['query']} | returned={ids} | missing judged matches={missing}")
    metrics = {name: sum(values) / len(cases) for name, values in
               (("Recall", recall), ("Precision", precision), ("MRR", mrr), ("NDCG", ndcg))}
    for name, value in metrics.items():
        print(f"{name}@{k}: {value:.3f}")
    metrics["p95_ms"] = sorted(latency)[ceil(.95 * len(cases)) - 1]
    print(f"Retrieval p95: {metrics['p95_ms']:.1f} ms ({len(cases)} synthetic queries)")
    per_role = {role: {
                "cases": len(rows), "recall": sum(row["recall"] for row in rows) / len(rows),
                "ndcg": sum(row["ndcg"] for row in rows) / len(rows)}
                for role in sorted({row["role"] for row in details})
                if (rows := [row for row in details if row["role"] == role])}
    return {**metrics, "microRecall": sum(row["hits"] for row in details) / sum(row["relevant"] for row in details),
            "macroRoleRecall": sum(row["recall"] for row in per_role.values()) / len(per_role),
            "perRole": per_role,
            "queries": details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path(__file__).with_name("data") / "models")
    parser.add_argument("--ranking", type=Path, help="Run ranked retrieval metrics on a labeled JSONL benchmark")
    args = parser.parse_args()
    passed = 0
    with TemporaryDirectory() as directory, open_store(
        SimpleNamespace(database_url=None, data_directory=Path(directory))
    ) as database:
        root = Path(directory)
        search = WorkplaceSearch(root / "postgres", workplace_field="workplaceId", workplace_id="demo",
                                 embedder=MiniLM(args.models), demo_catalog=True, database_client=database)
        search.initialize(demo_records)
        for name, query, expected, total in CASES:
            result = search.search(query, DEMO_SCOPE)
            ids = [row["id"] for row in result["results"]]
            acceptable = expected <= set(ids) and (expected or not ids)
            if name == "semantic":
                acceptable = set(ids[:1]) == expected
            authorized = not ({"VIS-104", "VIS-201", "MAT-211", "AUD-814"} & set(ids))
            success = bool(acceptable and authorized and result["total"] == total)
            passed += success
            print(f"{'PASS' if success else 'FAIL'} {name} | ids={ids} | total={result['total']}")
        prior = search.search("Pending gate passes", DEMO_SCOPE, limit=1)
        effective, candidates = resolve_followup("How many of those?", Turn.from_result(prior["query"], prior["results"]))
        followup = search.search(effective, DEMO_SCOPE, candidate_keys=candidates)
        success = followup["total"] == 1 and followup["results"] == prior["results"]
        print(f"{'PASS' if success else 'FAIL'} follow-up count | total={followup['total']}")
        passed += success
        schema = load_workplace_schema()
        initialize_site_sample(search, schema)
        if args.ranking:
            measure_ranking(search, args.ranking)
        query = "Meeting room monitor is unable to pair with staff laptops"
        visible = search.search(query, DEMO_CONFIG.roles["site-admin"][1])
        restricted = search.search(query, DEMO_CONFIG.roles["technician"][1])
        success = ([row["id"] for row in visible["results"]][:1] == ["ST-IT-903"]
                   and all(row["id"] != "ST-IT-903" for row in restricted["results"]))
        print(f"{'PASS' if success else 'FAIL'} display connection paraphrase and technician scope")
        passed += success
        for role, query, expected in SEMANTIC_CASES:
            result = search.search(query, DEMO_CONFIG.roles[role][1], limit=1)
            ids = [row["id"] for row in result["results"]]
            success = result["intent"] == "hybrid" and ids == [expected]
            print(f"{'PASS' if success else 'FAIL'} semantic sample {expected} | role={role} | ids={ids}")
            passed += success
        for query in INSUFFICIENT_CASES:
            result = search.search(query, DEMO_CONFIG.roles["site-admin"][1])
            success = (result["intent"] == "insufficient_evidence" and not result["results"]
                       and result["message"] == NO_EVIDENCE["answer"])
            print(f"{'PASS' if success else 'FAIL'} insufficient evidence | query={query!r} | intent={result['intent']}")
            passed += success
        for role, allowed, denied in PERSPECTIVE_CASES:
            scope = DEMO_CONFIG.roles[role][1]
            visible = search.search(allowed, scope)
            hidden = search.search(denied, scope)
            success = ([row["id"] for row in visible["results"]] == [allowed]
                       and hidden["intent"] == "access_limited" and not hidden["results"])
            print(f"{'PASS' if success else 'FAIL'} {role} | allowed={allowed} | denied={denied}")
            passed += success
        query = f"Count visitors registered at reception on {PERSPECTIVE_DATE}"
        summary = search.search(query, DEMO_CONFIG.roles["management"][1])
        success = summary["total"] == 2 and summary.get("aggregate_only") and not summary["results"]
        print(f"{'PASS' if success else 'FAIL'} management aggregate | total={summary['total']}")
        passed += success
        scope = DEMO_CONFIG.roles["visitor"][1]
        query = "Supplier orientation coordinator for Cypress Controls guest"
        strict = search.search(query, scope)
        retry = search.search(query, scope, for_evidence=True)
        retry_ids = [row["id"] for row in retry["results"]]
        success = strict["intent"] == "insufficient_evidence" and retry_ids[:1] == ["VIS-VIEW-902"]
        print(f"{'PASS' if success else 'FAIL'} agent evidence candidates | ids={retry_ids}")
        passed += success
        supervisor = DEMO_CONFIG.roles["security-supervisor"][1]
        guard = DEMO_CONFIG.roles["security-guard"][1]
        examples = security_records(schema["models"])
        for collection, rows in examples.items():
            north, south = (row["id"] for row in rows)
            visible = all([row["id"] for row in search.search(record_id, supervisor, collections=[collection])["results"]]
                          == [record_id] for record_id in (north, south))
            north_allowed = [row["id"] for row in search.search(north, guard)["results"]] == (
                [north] if collection in guard.collections else []
            )
            success = visible and north_allowed and not search.search(south, guard)["results"]
            print(f"{'PASS' if success else 'FAIL'} security samples | collection={collection} | ids={north},{south}")
            passed += success
        linked = search.search("Patrol checkpoints linked to RT-SEC-901", supervisor)
        success = [row["id"] for row in linked["results"]] == ["FP-SEC-901"]
        print(f"{'PASS' if success else 'FAIL'} security patrol checkpoint link")
        passed += success
        baseline = search.load_records()
        batches = collection_samples()
        sized = len(batches) == 16 and all(
            len(rows) == 10 and {row["id"] for row in rows} <= {row["id"] for row in baseline[collection]}
            for collection, rows in batches.items()
        )
        initialize_site_sample(search, schema)
        success = sized and search.load_records() == baseline
        print(f"{'PASS' if success else 'FAIL'} 160 batch examples and idempotent seeding")
        passed += success
        scope = DEMO_CONFIG.roles["store-officer"][1]
        linked = search.search("Materials linked to GP-BATCH-001", scope)
        success = [row["id"] for row in linked["results"]] == ["MAT-BATCH-001"]
        print(f"{'PASS' if success else 'FAIL'} batch material-to-gate-pass relationship")
        passed += success
        initialize_ifms_demo(database, search.load_records())
        with database.transaction() as conn:
            tables = conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'ifms_demo'").fetchone()[0]
            linked = conn.execute("""
                SELECT count(*) FROM ifms_demo.inventory_items AS item
                JOIN ifms_demo.inventory_movements AS move USING (inventory_item_id)
                JOIN ifms_demo.material_items AS material ON material.item_id = move.material_item_id
                WHERE item.sku = 'SKU-BATCH-001'
            """).fetchone()[0]
        success = tables == 39 and linked == 1
        print(f"{'PASS' if success else 'FAIL'} normalized IFMS database | tables={tables} | stock-to-material links={linked}")
        passed += success
    total = len(CASES) + len(SEMANTIC_CASES) + len(INSUFFICIENT_CASES) + len(PERSPECTIVE_CASES) + len(examples) + 8
    print(f"{passed}/{total} retrieval evaluations passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
