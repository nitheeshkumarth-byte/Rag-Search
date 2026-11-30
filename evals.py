"""Evaluate real MiniLM and Chroma retrieval against synthetic Workplace data."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import chromadb

from rag.demo import demo_records
from rag.roles import load_roles
from rag.conversation import Turn, resolve_followup
from rag.search import MiniLM, WorkplaceSearch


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
    total = len(CASES) + 1
    print(f"{passed}/{total} retrieval evaluations passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
