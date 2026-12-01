"""Audit submitted benchmark labels and freeze only review-complete datasets."""

import argparse
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path

from phase4_validate import DATA, ROOT, ROUTES, fingerprint, write_report
from rag.query import normalize


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def pair_warnings(rows):
    by_id = {row["id"]: row for row in rows}
    normalized = [(row["id"], normalize(row["query"])) for row in rows]
    normalized = [(key, text, set(text.split())) for key, text in normalized]
    warnings = []
    for (left_id, left, left_terms), (right_id, right, right_terms) in combinations(normalized, 2):
        if left == right:
            first, second = by_id[left_id], by_id[right_id]
            contrast = first.get("authorizationContrast")
            intentional = (contrast and contrast == second.get("authorizationContrast")
                           and first.get("role") != second.get("role")
                           and first.get("relevance") != second.get("relevance"))
            warnings.append({"cases": [left_id, right_id],
                             "kind": "authorization_contrast" if intentional else "exact"})
        elif min(len(left), len(right)) >= 12 and SequenceMatcher(None, left, right, autojunk=False).ratio() >= .88:
            warnings.append({"cases": [left_id, right_id], "kind": "near"})
        elif min(len(left_terms), len(right_terms)) >= 5 and len(left_terms & right_terms) / len(left_terms | right_terms) >= .82:
            warnings.append({"cases": [left_id, right_id], "kind": "near"})
    return warnings


def approval(row):
    review = row.get("labelReview")
    provenance = row.get("provenance")
    if not isinstance(review, dict) or not isinstance(provenance, dict):
        return False
    reviewer, author = review.get("reviewer"), provenance.get("labelAuthor")
    if not all(isinstance(value, str) and value.strip() for value in (reviewer, author)):
        return False
    if review.get("status") != "approved" or reviewer.strip().casefold() == author.strip().casefold():
        return False
    try:
        return datetime.fromisoformat(review["reviewedAt"]).utcoffset() is not None
    except (KeyError, ValueError, TypeError):
        return False


def export_draft(path, output):
    rows = read_rows(path)
    for row in rows:
        row.setdefault("expectedRoute", row.get("expected"))
        row.setdefault("relevance", None)
        review = row["labelReview"]
        review.setdefault("reviewer", None)
        review.setdefault("reviewedAt", None)
        row["provenance"].setdefault("labelAuthor", None)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def audit(path, kind, regression):
    rows = read_rows(path)
    warnings = pair_warnings(rows)
    routes = Counter(row.get("expectedRoute", row.get("expected")) for row in rows)
    distinct = {normalize(row["query"]) for row in rows if normalize(row["query"])}
    required = {"id", "query", "userContext", "expectedScope", "provenance", "labelReview"}
    incomplete = [row["id"] for row in rows if required - row.keys()
                  or row.get("expectedRoute", row.get("expected")) not in ROUTES
                  or not isinstance(row.get("relevance"), dict)
                  or any(type(grade) is not int or not 1 <= grade <= 3 for grade in row["relevance"].values())]
    pending = [row["id"] for row in rows if not approval(row)]
    target = 300 if kind == "retrieval" else 400
    blockers = []
    if len(distinct) < target:
        blockers.append("insufficient_distinct_queries")
    if kind == "routing" and (set(routes) != ROUTES or any(count != 100 for count in routes.values())):
        blockers.append("routing_targets_not_met")
    if len({row["id"] for row in rows}) != len(rows):
        blockers.append("duplicate_case_ids")
    if distinct & regression:
        blockers.append("regression_overlap")
    if pending or incomplete:
        blockers.append("unreviewed_or_incomplete_labels")
    resolved = {row["id"] for row in rows if approval(row)
                and isinstance(row.get("duplicateReview"), str) and row["duplicateReview"].strip()}
    if any(warning["kind"] == "near" and not set(warning["cases"]) <= resolved for warning in warnings):
        blockers.append("near_duplicate_review_required")
    return {"dataset": str(path), "sha256": fingerprint(path), "cases": len(rows), "distinct": len(distinct),
            "target": target, "routes": dict(routes), "pendingReview": pending, "incompleteMetadata": incomplete,
            "duplicateWarnings": warnings, "blockers": blockers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retrieval", type=Path, default=DATA / "phase4-retrieval-review.jsonl")
    parser.add_argument("--routing", type=Path, default=DATA / "phase4-routing-review.jsonl")
    parser.add_argument("--output", type=Path, default=DATA / "phase5-review-manifest.json")
    parser.add_argument("--export-drafts", action="store_true")
    args = parser.parse_args()
    regression = {normalize(row["query"]) for filename in ("ranking_evals.jsonl", "ranking_development.jsonl")
                  for row in read_rows(ROOT / filename)}
    if args.export_drafts:
        for kind in ("retrieval", "routing"):
            draft = args.output.parent / f"phase5-{kind}-review.jsonl"
            export_draft(getattr(args, kind), draft)
            setattr(args, kind, draft)
    datasets = {kind: audit(path, kind, regression)
                for kind, path in (("retrieval", args.retrieval), ("routing", args.routing))}
    ready = all(not item["blockers"] for item in datasets.values())
    if ready:
        frozen = args.output.parent / "phase5-approved-datasets"
        frozen.mkdir(parents=True, exist_ok=True)
        for kind, status in datasets.items():
            raw = Path(status["dataset"]).read_bytes()
            if sha256(raw).hexdigest() != status["sha256"]:
                parser.error(f"The {kind} dataset changed during review.")
            copy = frozen / f"{kind}-{status['sha256']}.jsonl"
            copy.write_bytes(raw)
            status["frozenArtifact"] = str(copy)
    write_report(args.output, {"status": "frozen" if ready else "blocked", "approvedDatasetFrozen": ready,
                               "datasets": datasets})
    print(f"{'Frozen' if ready else 'Blocked'}: {args.output}")
    return 0 if ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
