"""Evaluate confidence-aware admission on scoped, temporary BGE indexes."""

import argparse
from collections import Counter
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import torch
from sentence_transformers import CrossEncoder

from evals import DEMO_CONFIG
from full_search_eval import record_rows
from phase3_readiness import compare_intervals, read_cases, retrieval, score, summarize
from phase4_validate import DATA, ROOT, QUERY, RECORD, fingerprint, write_report
from rag.postgres import open_store
from rag.query import plan_query
from rag.search import MiniLM, WorkplaceSearch
from rag.shadow import ShadowSearch, checkpoint_signature
from rag.timing import finish, start
from rag.workplace_schema import initialize_site_sample, load_workplace_schema


CROSS_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
DEVELOPMENT_NEGATIVES = (
    "Which album did the orchestra record in Reykjavik?",
    "What spices go into a homemade pumpkin pie?",
    "Which drone landed on the rooftop basketball court?",
)


def verifier(policy, encoder, score_cache, today):
    def verify(query, candidates):
        collection = plan_query(query, today).collection
        eligible = [(row, coverage, margin) for row, _, coverage, margin in candidates
                    if (collection is None or row.collection == collection) and coverage >= policy["keywordCoverage"]
                    and margin <= policy["maxDistanceBehindLeader"]]
        if not eligible or policy["crossScore"] is None:
            return [row.key for row, _, _ in eligible]
        scores = cross_scores(encoder, score_cache, query, [row for row, _, _ in eligible])
        return [key for key, score in scores.items() if score >= policy["crossScore"]]
    return verify


def cross_scores(encoder, cache, query, documents):
    pairs = [(query, row.text) for row in documents]
    missing = list(dict.fromkeys(pair for pair in pairs if pair not in cache))
    if missing:
        started = start()
        try:
            outputs = encoder.predict(missing, show_progress_bar=False, activation_fn=torch.nn.Identity())
        finally:
            finish("cross_encoder_inference", started)
        cache.update(zip(missing, outputs, strict=True))
    return {row.key: float(cache[pair]) for row, pair in zip(documents, pairs, strict=True)}


def ranking_policy(base_rank, policy, encoder, cache, today):
    rank = partial(base_rank, verify_moderate=verifier(policy, encoder, cache, today))
    if not policy.get("rerank"):
        return rank

    def rerank(query, documents, refs, size, **options):
        scores = rank(query, documents, refs, size, **options)
        if len(scores) < 2 or options.get("prefix") or options.get("for_evidence"):
            return scores
        return rerank_scores(query, documents, scores, encoder, cache)

    return rerank


def selective_policy(base_rank, policy, encoder, cache, today, counters):
    score_only = partial(base_rank, verify_moderate=verifier(policy, encoder, cache, today))

    def selective(query, documents, refs, size, **options):
        audit = {}
        scores = score_only(query, documents, refs, size, audit=audit, **options)
        if options.get("prefix") or options.get("for_evidence") or len(scores) < 2:
            counters["insufficient_candidates"] += 1
            return scores
        top = sorted(scores, key=lambda key: (-scores[key], key))[:5]
        raw = dict(audit.get("rawSemantic", ()))
        if top[0] in raw and .42 < raw[top[0]] <= .52:
            reason = "moderate_semantic_lead"
        elif (scores[top[0]] - scores[top[1]]) / scores[top[0]] <= .05:
            reason = "close_rank_margin"
        elif len({documents[key].collection for key in top[:3]}) > 1 and not plan_query(query, today).collection:
            reason = "unscoped_cross_collection"
        elif top[0] not in audit.get("lexicalSupported", ()) and len(audit.get("terms", ())) <= 3:
            reason = "short_query_with_weak_keyword_support"
        else:
            counters["bypassed"] += 1
            return scores
        counters[reason] += 1
        return rerank_scores(query, documents, scores, encoder, cache)

    return selective


def rerank_scores(query, documents, scores, encoder, cache):
    keys = sorted(scores, key=lambda key: (-scores[key], key))[:20]
    logits = cross_scores(encoder, cache, query, [documents[key] for key in keys])
    order = sorted(keys, key=lambda key: (-logits[key], key))
    return {**scores, **{key: scores[key] + .005 / position for position, key in enumerate(order, 1)}}


def compare_selective(candidate, base_rank, policy, encoder, development, regression):
    from huggingface_hub import snapshot_download

    groups = {}
    for label, cases in (("development", development), ("regression", regression)):
        counters = Counter()
        group = groups[label] = {}
        for mode in ("frozen", "unconditional", "selective"):
            cache = {}
            if mode == "selective":
                candidate._rank = selective_policy(base_rank, policy, encoder, cache, candidate.now().date(), counters)
            elif mode == "unconditional":
                candidate._rank = ranking_policy(base_rank, policy, encoder, cache, candidate.now().date())
            else:
                candidate._rank = base_rank
            group[mode] = retrieval(candidate, cases)
            group[mode]["crossEncodedPairs"] = len(cache)
        group["selectiveTriggers"] = dict(counters)
        group["pairedIntervals"] = {mode: compare_intervals(group["frozen"], group[mode])
                                    for mode in ("unconditional", "selective")}
    artifact = snapshot_download(CROSS_MODEL, local_files_only=True)
    return {"results": groups, "policy": policy, "crossEncoder": CROSS_MODEL,
            "crossEncoderFiles": checkpoint_signature(Path(artifact)),
            "calibrationSha256": fingerprint(DATA / "full-encoder-calibration.json"),
            "frozenEncoderFiles": checkpoint_signature(DATA / "full-encoder-experiment-model"),
            "developmentSha256": fingerprint(ROOT / "ranking_development.jsonl"),
            "regressionSha256": fingerprint(ROOT / "phase3_retrieval.jsonl"),
            "independentFinalEvaluationRun": False, "promoted": False}


def collection_metrics(report, snapshot):
    collections = {row["id"]: collection for collection, rows in snapshot.items() for row in rows}
    grouped = {}
    for row in report["queries"]:
        relevant = {}
        for key, grade in row["relevance"].items():
            if key in collections:
                relevant.setdefault(collections[key], {})[key] = grade
        for collection, labels in relevant.items():
            metrics = score(labels, [{"id": key} for key in row["returned"]])
            grouped.setdefault(collection, []).append(metrics)
    return {collection: summarize(metrics) for collection, metrics in sorted(grouped.items())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selective", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(2)
    development = read_cases(ROOT / "ranking_development.jsonl")
    holdout = read_cases(ROOT / "phase3_retrieval.jsonl")
    extra = [{"role": "site-admin", "query": question, "relevance": {}} for question in DEVELOPMENT_NEGATIVES]
    policies = (
        {"name": "keyword_and_margin", "keywordCoverage": .5, "maxDistanceBehindLeader": .08, "crossScore": None},
        {"name": "cross_encoder", "keywordCoverage": .25, "maxDistanceBehindLeader": .12, "crossScore": 0},
        {"name": "cross_encoder_strict", "keywordCoverage": .25, "maxDistanceBehindLeader": .1, "crossScore": 2},
        {"name": "cross_encoder_rerank", "keywordCoverage": .25, "maxDistanceBehindLeader": .12,
         "crossScore": 0, "rerank": True},
    )
    encoder = CrossEncoder(CROSS_MODEL, device="cpu", local_files_only=True, max_length=256)
    search_cache = {}
    with TemporaryDirectory() as tmp, open_store(SimpleNamespace(database_url=None, data_directory=Path(tmp))) as db:
        path = Path(tmp)
        chunker = MiniLM(DATA / "models")
        baseline = WorkplaceSearch(path, workplace_field="workplaceId", workplace_id="demo",
                                   embedder=chunker, demo_catalog=True, database_client=db)
        initialize_site_sample(baseline, load_workplace_schema())
        shadow = ShadowSearch(baseline, DATA / "full-encoder-experiment-model", DATA / "full-encoder-calibration.json")
        candidate = shadow.load()
        snapshot = baseline.load_records()
        candidate.replace_records(snapshot)
        base_rank = candidate._rank
        if args.selective:
            report = compare_selective(candidate, base_rank, policies[-1], encoder, development + extra, holdout)
            output = DATA / "phase6-selective-reranking.json"
            write_report(output, report)
            print(output)
            return
        reports = {"frozenBaseline": retrieval(candidate, development + extra)}
        for policy in policies:
            print(f"Development calibration: {policy['name']}", flush=True)
            candidate._rank = ranking_policy(base_rank, policy, encoder, search_cache, candidate.now().date())
            reports[policy["name"]] = retrieval(candidate, development + extra)
        baseline_report = reports["frozenBaseline"]
        eligible = [name for name, result in reports.items()
                    if result["falsePositives"] <= baseline_report["falsePositives"]
                    and result["recall5"] >= baseline_report["recall5"]]
        selected = max(eligible, key=lambda name: (reports[name]["ndcg5"], name == "frozenBaseline"))
        base = candidate._rank = base_rank
        frozen = retrieval(candidate, holdout)
        alternatives = {}
        for policy in policies:
            if policy["name"] == selected:
                candidate._rank = ranking_policy(base, policy, encoder, search_cache, candidate.now().date())
                alternatives[selected] = retrieval(candidate, holdout)
        scope = DEMO_CONFIG.roles["employee"][1]
        onboarding = [row["id"] for row in record_rows(candidate.search(QUERY, scope, limit=5))]
        authorized = candidate._documents(candidate.load_records(), scope)
        target = next(row for row in authorized.values() if row.id == RECORD)
        target_score = cross_scores(encoder, search_cache, QUERY, [target])[target.key]
        frozen["perCollection"] = collection_metrics(frozen, snapshot)
        for result in alternatives.values():
            result["perCollection"] = collection_metrics(result, snapshot)
        report = {"selectionSource": "development_only", "policies": list(policies), "development": reports,
                  "selected": selected, "starterHoldoutFrozenBge": frozen, "starterHoldoutSelected": alternatives,
                  "pairedIntervals": {name: compare_intervals(frozen, result) for name, result in alternatives.items()},
                  "onboarding": {"target": RECORD, "returned": onboarding, "rawCrossEncoderLogit": target_score},
                  "promoted": False,
                  "approvedHoldoutAvailable": False}
    output = DATA / "phase5-calibration.json"
    write_report(output, report)
    print(output)


if __name__ == "__main__":
    main()
