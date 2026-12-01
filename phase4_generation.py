"""Run an equivalent-evidence local generation comparison on labeled synthetic tasks."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from phase3_ollama import load_model, measure
from rag.guardrails import prepare_excerpts
from rag.query import normalize


def main():
    root = Path(__file__).parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=root / "phase4_generation.jsonl")
    parser.add_argument("--output", type=Path, default=root / "data/phase4-generation-comparison.json")
    parser.add_argument("--release-validation", action="store_true")
    args = parser.parse_args()
    raw = args.dataset.read_bytes()
    cases = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    if not cases or len({case["id"] for case in cases}) != len(cases):
        parser.error("Supply a nonempty dataset with unique case IDs.")
    distinct = len({normalize(case["query"]) for case in cases if normalize(case["query"])})
    if args.release_validation and distinct < 100:
        parser.error(f"Generation release validation requires 100 distinct tasks. Found {distinct}.")
    reports = {}
    for model in ("llama3.1:8b", "qwen3.5:4b"):
        load_model(model, "5m")
        rows = []
        for case in cases:
            excerpts = prepare_excerpts(case["records"])
            expected = case["expected"]
            if set(expected) - excerpts.keys():
                raise ValueError(f"{case['id']} labels cite unavailable evidence.")
            evidence = measure(model, excerpts, 65, think_off=True, query=case["query"],
                               expected=next(iter(expected), ""))
            actual = evidence["verifiedEvidence"]
            passed = (set(evidence["verifiedSources"]) == set(expected)
                      and all(any(item["id"] == source and fragment.casefold() in item["quote"].casefold()
                                  for item in actual) for source, fragment in expected.items())
                      if expected else evidence["explicitAbstention"])
            row = {"id": case["id"], "category": case["category"], "passed": passed, **evidence}
            print(json.dumps(row), flush=True)
            rows.append(row)
        reports[model] = {"passes": sum(row["passed"] for row in rows), "rows": rows,
                          "outcomes": dict(Counter(row["outcome"] for row in rows))}
    report = {"datasetSha256": hashlib.sha256(raw).hexdigest(), "tasks": len(cases), "distinctTasks": distinct,
              "targetTasks": 100,
              "equivalentEvidence": True, "think": False, "models": reports, "promotionEvidenceComplete": False}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
