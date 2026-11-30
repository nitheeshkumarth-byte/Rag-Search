"""Evaluate real MiniLM and Chroma retrieval against synthetic Workplace data."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import chromadb

from rag.demo import demo_records
from rag.guardrails import NO_EVIDENCE
from rag.roles import load_roles
from rag.conversation import Turn, resolve_followup
from rag.search import MiniLM, WorkplaceSearch
from rag.site_sample import PERSPECTIVE_DATE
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=Path(__file__).with_name("data") / "models")
    args = parser.parse_args()
    passed = 0
    with TemporaryDirectory() as directory:
        root = Path(directory)
        search = WorkplaceSearch(root / "eval.chroma", workplace_field="workplaceId", workplace_id="demo",
                                 embedder=MiniLM(args.models), demo_catalog=True, vector_client=chromadb.EphemeralClient())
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
        initialize_site_sample(search, load_workplace_schema())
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
    total = len(CASES) + len(SEMANTIC_CASES) + len(INSUFFICIENT_CASES) + len(PERSPECTIVE_CASES) + 3
    print(f"{passed}/{total} retrieval evaluations passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
