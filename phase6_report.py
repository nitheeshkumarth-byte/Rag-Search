"""Assemble Phase 6 evidence without treating isolated tests as release approval."""

import json

from phase4_validate import DATA, ROOT, fingerprint, write_report


def artifact(path):
    return {"file": str(path), "sha256": fingerprint(path)} if path.is_file() else None


def main():
    names = {
        "reviewDrafts": "phase6-review-manifest.json",
        "selectiveReranking": "phase6-selective-reranking.json",
        "chromaConcurrency": "phase6-chroma-concurrency.json",
        "firstStageProfile": "phase6-stage-profile.json",
        "drainedStageProfile": "phase6-stage-profile-drained.json",
        "localSuperAdminValidation": "phase6-super-admin-identity.json",
        "historicalGenerationPilot": "phase4-generation-comparison.json",
        "syntheticRollback": "phase4-rollback-validation.json",
    }
    evidence = {name: artifact(DATA / filename) for name, filename in names.items()}
    evidence["stagingPlan"] = artifact(ROOT / "PHASE6_STAGING.md")
    reports = {}
    for name in ("firstStageProfile", "drainedStageProfile"):
        if evidence[name]:
            source = json.loads((DATA / names[name]).read_text(encoding="utf-8"))
            trials = source["trials"]
            reports[name] = {"requests": sum(row["requests"] for row in trials),
                             "timeouts": sum(row["timeouts"] for row in trials),
                             "errors": sum(row["errors"] for row in trials)}
    result = {
        "releaseDecision": "blocked",
        "liveServiceChanged": False,
        "promoted": False,
        "evidence": evidence,
        "profileTotals": reports,
        "gates": {
            "approvedIndependentDatasets": "blocked_pending_completion_and_independent_review",
            "fullGenerationBenchmark": "blocked_pending_reviewed_100_task_dataset",
            "productionIdentity": "blocked_pending_authorized_staging_environment_and_provider",
            "productionPerformance": "unverified_isolated_retrieval_only",
            "productionRollback": "unverified_isolated_rollback_only",
            "promotion": "blocked",
        },
    }
    output = DATA / "phase6-release-gate.json"
    write_report(output, result)
    print(output)


if __name__ == "__main__":
    main()
