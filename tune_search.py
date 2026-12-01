"""Train and benchmark local search candidates on synthetic IFMS scenarios."""

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

import numpy as np
import torch
from dotenv import load_dotenv
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline

from evals import DEMO_CONFIG, INSUFFICIENT_CASES, PERSPECTIVE_CASES, measure_ranking
from rag.adaptive import choose_route
from rag.agent import agent_search
from rag.postgres import open_store
from rag.query import words
from rag.search import MiniLM, SEARCH_FILLER, WorkplaceSearch
from rag.schema_registry import COLLECTIONS
from rag.site_sample import PERSPECTIVE_DATE
from rag.workplace_schema import initialize_site_sample, load_workplace_schema


TRAIN_GROUPS = (1, 3, 4, 5, 8)
TRAIN_SUFFIXES = tuple(f"-BATCH-{group:03}" for group in TRAIN_GROUPS)
# Aliases share the same role object. Keep its first, configured name.
ROLE_NAMES = {}
for name, policy in DEMO_CONFIG.roles.items():
    ROLE_NAMES.setdefault(id(policy), name)
PERSPECTIVE = {
    "security-supervisor": "for my site review", "store-officer": "for stores",
    "ehs-officer": "for the safety review", "site-admin": "at my site",
    "super-admin": "across my sites", "receptionist": "at the front desk",
    "visitor": "for my visit", "employee": "for my own records",
    "contractor-supervisor": "for my crew", "department-approver": "for my department",
    "security-guard": "for my post", "technician": "assigned to me",
    "management": "across my operations", "operator": "in this workplace",
    "maintenance": "for the maintenance team",
}
TICKET_PARAPHRASES = (
    ("Docking station external display handshake failure", "HDMI screen disappears when I plug in the dock",
     "Docking station external display brightness controls unresponsive"),
    ("Laptop USB-C charging port fails to negotiate power", "Notebook battery stays flat on a Type C charger",
     "Laptop battery drains quickly while running on battery power"),
    ("VPN disconnects after the laptop wakes from sleep", "Work tunnel drops whenever my notebook wakes up",
     "VPN login rejected because the authentication code expired"),
    ("Warehouse barcode scanner drops its Wi-Fi connection", "Handheld scanner keeps falling off the wireless network",
     "Warehouse barcode scanner cannot read faded product labels"),
)
ROUTING = {
    "structured": ("how many courier packages arrived", "count pending vehicle passes",
                   "list approved permits", "tally visitor entries", "summarize all incidents",
                   "number of guards on duty"),
    "lookup": ("find ST-1038", "show GP-1024", "materials linked to GP-1024",
               "open inventory settings", "where is the courier screen", "look up VIS-101"),
    "hybrid": ("loading bay brake failure", "reception printer jam", "damaged stock",
               "unreliable door reader", "loose electrical outlet", "leaking drain"),
    "agentic": ("why did the checkpoint alarm trigger?", "what happened at the main gate?",
                "explain the fault at the dock", "how did the valve fail?",
                "why is the scanner offline?", "describe the outage in the annex"),
}
ROUTING_HOLDOUT = (
    ("how many passes expired", "structured"),
    ("list all closed IT tickets", "structured"),
    ("find ST-5580", "lookup"),
    ("records linked to RT-1844", "lookup"),
    ("meeting room monitor broken", "hybrid"),
    ("water dripping above a bench", "hybrid"),
    ("why was the north entrance closed?", "agentic"),
    ("explain the issues with the alarm", "agentic"),
)


def make_search(database, root, embedder, **options):
    return RerankedSearch(root, workplace_field="workplaceId", workplace_id="demo",
                          embedder=embedder, demo_catalog=True, database_client=database, **options)


def tokens(text):
    return set(words(text)) - SEARCH_FILLER


def pair_features(query, document):
    terms = tokens(query)
    size = max(1, len(terms))
    return [len(terms & tokens(document.title)) / size, len(terms & tokens(document.text)) / size]


class AdaptedMiniLM:
    def __init__(self, base, weights):
        self.base = base
        self.weights = weights

    def __call__(self, texts):
        vectors = np.asarray(self.base(texts), dtype=np.float32) * self.weights
        return (vectors / np.linalg.norm(vectors, axis=1, keepdims=True)).tolist()

    def chunks(self, text):
        return self.base.chunks(text)


class RerankedSearch(WorkplaceSearch):
    reranker = None
    hybrid_weight = None

    def _rank(self, query, documents, vector_refs, size, *, prefix=False, for_evidence=False):
        scores = super()._rank(query, documents, vector_refs, size, prefix=prefix, for_evidence=for_evidence)
        if not scores or self.reranker is None or prefix or for_evidence:
            return scores
        keys = list(scores)
        features = [pair_features(query, documents[key]) for key in keys]
        probabilities = self.reranker.predict_proba(features)[:, 1]
        maximum = max(scores.values())
        if self.hybrid_weight is not None:
            weight = self.hybrid_weight
            return {key: weight * scores[key] / maximum + (1 - weight) * probability
                    for key, probability in zip(keys, probabilities, strict=True)}
        return {key: scores[key] * (0.85 + 0.15 * scores[key] / maximum + 0.25 * probability)
                for key, probability in zip(keys, probabilities, strict=True)}


def extra_training_records():
    for index, (site, area, equipment) in enumerate((
        ("main", "Granite loading bay", "pallet scanner"),
        ("main", "Quartz workshop", "dust extractor"),
        ("annex", "Ash dispatch office", "label applicator"),
    ), 1):
        rows = {
            "assets": {"name": equipment, "location": area, "employeeId": "EMP-DEMO-EMPLOYEE-01",
                       "technicianId": "DEMO-TECHNICIAN"},
            "employees": {"name": f"Demo {area.split()[0]} Coordinator", "department": "Logistics",
                          "jobTitle": "Dispatch coordinator", "employeeId": "EMP-DEMO-EMPLOYEE-01"},
            "contractorCompanies": {"name": f"{area.split()[0]} Systems", "vendorCode": f"TRV-{index:03}"},
            "contractorTools": {"description": f"Calibration tool for the {equipment}", "contractor": "Demo Systems"},
            "workerAttendance": {"workerId": f"TRW-{index:03}", "date": f"2026-10-{index:02}", "status": "present"},
            "zoneTimings": {"name": f"{area} inspection window", "minutes": 8 * index},
            "customRoles": {"name": f"{area} inspection coordinator"},
            "notifications": {"message": f"Calibration reminder for the {equipment} in {area}", "type": "reminder"},
            "auditLogs": {"action": f"Updated the calibration schedule for the {equipment}", "module": "assets",
                          "severity": "info", "restricted": True},
        }
        for collection, fields in rows.items():
            yield collection, dict(id=f"TRAIN-{collection.upper()}-{index:03}", workplaceId="demo",
                                   siteId=site, synthetic=True, **fields)


def role_training_data(search, held_out):
    snapshot = search.load_records()
    training = {}
    for collection, rows in snapshot.items():
        training[collection] = [
            row for row in rows if str(row["id"]).endswith(TRAIN_SUFFIXES)
            and str(row["id"]) not in held_out
        ]
    for collection, row in extra_training_records():
        if row["id"] not in held_out:
            training.setdefault(collection, []).append(row)
    for index, (title, _, similar_title) in enumerate(TICKET_PARAPHRASES, 1):
        for variant, text in (("MATCH", title), ("DISTRACTOR", similar_title)):
            row = dict(id=f"TRAIN-IT-{index:03}-{variant}", title=text, faultDescription=text,
                       workplaceId="demo", siteId="main", technicianId="DEMO-TECHNICIAN",
                       category="IT support", status="assigned", synthetic=True)
            if row["id"] not in held_out:
                training.setdefault("serviceTickets", []).append(row)
    paraphrases = {f"TRAIN-IT-{index:03}-MATCH": query
                   for index, (_, query, _) in enumerate(TICKET_PARAPHRASES, 1)}
    pairs, routing, coverage = [], [], {}
    for role in ROLE_NAMES.values():
        _, scope = DEMO_CONFIG.roles[role]
        perspective = PERSPECTIVE.get(role, "within my scope")
        documents = [] if scope.aggregate_only else list(search._documents(training, scope).values())
        entry = coverage[role] = {"retrievalQueries": 0, "routingQueries": 0, "retrievalCollections": [],
                                  "routingCollections": [], "aggregateOnly": scope.aggregate_only}
        for collection in sorted(scope.collections):
            label = COLLECTIONS[collection].label.lower()
            routing.append((f"How many {label} are recorded {perspective}?", "structured"))
            entry["routingCollections"].append(collection)
            entry["routingQueries"] += 1
            permitted = [row for row in documents if row.collection == collection]
            if not permitted:
                continue
            entry["retrievalCollections"].append(collection)
            for row in permitted:
                topic = " ".join(words(f"{row.title} {row.description}")[:18])
                query = paraphrases.get(row.id, topic)
                query_terms = tokens(query)
                negatives = sorted((other for other in documents if other.key != row.key),
                                   key=lambda other: (other.collection != collection,
                                                      -len(query_terms & tokens(other.text)), other.key))[:4]
                sibling = next((other for other in negatives + permitted
                                if row.id in paraphrases and other.id == row.id.replace("-MATCH", "-DISTRACTOR")), None)
                if sibling is not None and sibling not in negatives:
                    negatives = [sibling, *negatives[:3]]
                if negatives:
                    pairs.append((f"{query} {perspective}", row, negatives))
                    entry["retrievalQueries"] += 1
                routing.extend(((f"{topic} {perspective}", "hybrid"),
                                (f"Open record {row.id} {perspective}", "lookup"),
                                (f"Can you explain {topic} {perspective}?", "agentic")))
                entry["routingQueries"] += 3
    return pairs, routing, coverage


def embed_training_texts(embedder, texts):
    return np.concatenate([np.asarray(embedder(texts[start:start + 32]), dtype=np.float32)
                           for start in range(0, len(texts), 32)])


def train(embedder, pairs, role_routing):
    queries = torch.from_numpy(embed_training_texts(embedder, [query for query, _, _ in pairs]))
    examples = [row for _, positive, negatives in pairs for row in (positive, *negatives)]
    texts = list(dict.fromkeys(row.text for row in examples))
    embeddings = dict(zip(texts, embed_training_texts(embedder, texts), strict=True))
    width = max(1 + len(negatives) for _, _, negatives in pairs)
    vectors = torch.zeros((len(pairs), width, queries.shape[1]))
    valid = torch.zeros((len(pairs), width), dtype=torch.bool)
    for index, (_, positive, negatives) in enumerate(pairs):
        documents = (positive, *negatives)
        vectors[index, :len(documents)] = torch.from_numpy(np.stack([embeddings[row.text] for row in documents]))
        valid[index, :len(documents)] = True
    targets = torch.zeros(len(pairs), dtype=torch.long)
    scale = torch.zeros(queries.shape[1], requires_grad=True)
    optimizer = torch.optim.Adam([scale], lr=0.02)
    for _ in range(100):
        # Keep the small synthetic training set from reshaping the pretrained space too aggressively.
        weights = (0.15 * scale.tanh()).exp()
        left = torch.nn.functional.normalize(queries * weights, dim=-1)
        right = torch.nn.functional.normalize(vectors * weights, dim=-1)
        logits = (left[:, None] * right).sum(dim=-1) / 0.12
        loss = torch.nn.functional.cross_entropy(logits.masked_fill(~valid, -torch.inf), targets)
        loss = loss + 0.1 * scale.square().mean()
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
    features, labels = [], []
    for query, positive, negatives in pairs:
        features.extend(pair_features(query, row) for row in (positive, *negatives))
        labels.extend([1, *([0] * len(negatives))])
    reranker = LogisticRegression(class_weight="balanced").fit(features, labels)
    inputs = [(query, route) for route, queries in ROUTING.items() for query in queries] + role_routing
    classifier = make_pipeline(TfidfVectorizer(ngram_range=(1, 2)), LogisticRegression())
    classifier.fit([query for query, _ in inputs], [route for _, route in inputs])
    return (0.15 * scale.detach().tanh()).exp().numpy(), reranker, classifier


def route_eval(classifier, search):
    model_hits = rule_hits = 0
    for query, label in ROUTING_HOLDOUT:
        candidate = classifier.predict([query])[0]
        result = search.search(query, DEMO_CONFIG.roles["site-admin"][1])
        current = choose_route(query, result)
        model_hits += candidate == label
        rule_hits += current == label
    print(f"Routing holdout | current={rule_hits}/{len(ROUTING_HOLDOUT)} | learned={model_hits}/{len(ROUTING_HOLDOUT)}")
    return {"current": rule_hits, "candidate": model_hits, "cases": len(ROUTING_HOLDOUT)}


def guardrail_eval(search):
    failures = []
    by_role = {role: {"passed": 0, "cases": 0} for role in ROLE_NAMES.values()}
    for role, allowed, denied in PERSPECTIVE_CASES:
        scope = DEMO_CONFIG.roles[role][1]
        visible = search.search(allowed, scope)
        hidden = search.search(denied, scope)
        passed = [row["id"] for row in visible["results"]] == [allowed] and not hidden["results"]
        by_role[role]["cases"] += 1
        by_role[role]["passed"] += bool(passed)
        if not passed:
            failures.append(role)
    aggregate = search.search(f"Count visitors registered at reception on {PERSPECTIVE_DATE}",
                              DEMO_CONFIG.roles["management"][1])
    passed = aggregate["total"] == 2 and aggregate.get("aggregate_only") and not aggregate["results"]
    by_role["management"] = {"passed": int(bool(passed)), "cases": 1}
    if not passed:
        failures.append("management")
    for index, query in enumerate(INSUFFICIENT_CASES, 1):
        result = search.search(query, DEMO_CONFIG.roles["site-admin"][1])
        if result["intent"] != "insufficient_evidence" or result["results"]:
            failures.append(f"insufficient-evidence-{index}")
    cases = len(PERSPECTIVE_CASES) + len(INSUFFICIENT_CASES) + 1
    print(f"Candidate guardrails | {cases - len(failures)}/{cases} passed | failures={failures}")
    return {"cases": cases, "failures": failures, "byRole": by_role}


def trace_agent(search, benchmark):
    cases = [json.loads(line) for line in benchmark.read_text(encoding="utf-8").splitlines() if line.strip()]
    traces = []
    for index, case in enumerate(cases, 1):
        scope = DEMO_CONFIG.roles[case["role"]][1]
        query = case["query"]
        started = perf_counter()
        initial = search.search(query, scope, limit=5)
        result = agent_search(search, scope, initial, query, limit=5, collections=None,
                              record_date=None, candidate_keys=None)
        trace = {"case": index, "initialIntent": initial["intent"], "finalIntent": result["intent"],
                 "answerStatus": result.get("answerStatus"), "searchPasses": result.get("agent", {}).get("searchPasses"),
                 "elapsedMs": round((perf_counter() - started) * 1000, 1),
                 "judgedMatch": any(row["id"] in case["relevance"] for row in result["results"])}
        print(f"Agent trace | {trace}")
        traces.append(trace)
    return traces


def benchmark_rankings(search, benchmark):
    top_five = measure_ranking(search, benchmark)
    top_twenty = measure_ranking(search, benchmark, k=20, verbose=False)
    return {**top_five, "Recall@20": top_twenty["Recall"]}


def fusion_experiment(search, reranker, development, holdout):
    search.reranker = reranker
    variants = []
    try:
        for weight in (1, .9, .75, .5, .25, 0):
            search.hybrid_weight = weight
            print(f"Development fusion | hybrid weight={weight}")
            metrics = measure_ranking(search, development, verbose=False)
            variants.append({"hybridWeight": weight, **metrics})
        baseline = variants[0]
        eligible = [row for row in variants if row["Recall"] >= baseline["Recall"]]
        winner = max(eligible, key=lambda row: (row["NDCG"], row["hybridWeight"]))
        search.hybrid_weight = winner["hybridWeight"]
        print(f"Holdout fusion | selected hybrid weight={search.hybrid_weight}")
        held_out = benchmark_rankings(search, holdout)
        return {"development": variants, "selectedHybridWeight": winner["hybridWeight"], "holdout": held_out}
    finally:
        search.reranker = None
        search.hybrid_weight = None


def promotion_decision(baseline, fusion):
    candidate = fusion["holdout"]
    return {
        "promoted": False,
        "recallAt5Preserved": candidate["Recall"] >= baseline["Recall"],
        "ndcgAt5Improved": candidate["NDCG"] > baseline["NDCG"],
        "status": "experimental",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).parent
    parser.add_argument("--models", type=Path, default=root / "data" / "models")
    parser.add_argument("--benchmark", type=Path, default=root / "ranking_evals.jsonl")
    parser.add_argument("--development", type=Path, default=root / "ranking_development.jsonl")
    parser.add_argument("--output", type=Path, default=root / "data" / "search-experiment.json")
    parser.add_argument("--agent", action="store_true", help="Run the local Ollama agent on the synthetic benchmark")
    args = parser.parse_args()
    if args.agent:
        load_dotenv(root / ".env", override=False)
    def judged_ids(path):
        return {record_id for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
                for record_id in json.loads(line)["relevance"]}

    holdout_ids = judged_ids(args.benchmark)
    development_ids = judged_ids(args.development)
    if holdout_ids & development_ids:
        parser.error("Development and holdout contain overlapping judged records.")
    judged = holdout_ids | development_ids
    if any(record_id.startswith("TRAIN-") or record_id.endswith(TRAIN_SUFFIXES) for record_id in judged):
        parser.error("The ranking benchmark includes a training scenario. Use independent scenario groups.")
    torch.set_num_threads(1)
    with TemporaryDirectory() as directory, open_store(
        SimpleNamespace(database_url=None, data_directory=Path(directory))
    ) as database:
        path = Path(directory)
        embedder = MiniLM(args.models)
        current = make_search(database, path, embedder)
        initialize_site_sample(current, load_workplace_schema())
        print("\nCurrent MiniLM and reciprocal rank fusion")
        baseline = benchmark_rankings(current, args.benchmark)
        pairs, role_routing, coverage = role_training_data(current, judged)
        print(f"Training {len(pairs)} retrieval queries and {len(role_routing)} routing examples across {len(coverage)} roles")
        weights, reranker, classifier = train(embedder, pairs, role_routing)
        fusion = fusion_experiment(current, reranker, args.development, args.benchmark)
        current.reranker = reranker
        print("\nCurrent MiniLM and trained reranking")
        reranking = benchmark_rankings(current, args.benchmark)
        current.reranker = None
        revision = hashlib.sha256(weights.tobytes()).hexdigest()
        adapted = AdaptedMiniLM(embedder, weights)
        experimental = make_search(database, path, adapted, embedding_revision=revision)
        experimental.replace_records(current.load_records())
        print("\nAdapted MiniLM and reciprocal rank fusion")
        embedding = benchmark_rankings(experimental, args.benchmark)
        experimental.reranker = reranker
        print("\nAdapted MiniLM and trained reranking")
        combined = benchmark_rankings(experimental, args.benchmark)
        guardrails = guardrail_eval(experimental)
        routing = route_eval(classifier, current)
        traces = trace_agent(current, args.benchmark) if args.agent else []
    report = {"baseline": baseline, "embedding": embedding, "reranking": reranking, "combined": combined,
              "fusion": fusion,
              "promotion": promotion_decision(baseline, fusion),
              "datasetVersions": {name: hashlib.sha256(path.read_bytes()).hexdigest()
                                  for name, path in (("development", args.development), ("holdout", args.benchmark))},
              "guardrails": guardrails,
              "routing": routing, "agent": traces,
              "trainingGroups": TRAIN_GROUPS, "trainingQueries": len(pairs), "roleCoverage": coverage,
              "embeddingRevision": revision, "embeddingWeights": weights.tolist(),
              "reranker": {"coefficients": reranker.coef_.tolist(), "intercept": reranker.intercept_.tolist()},
              "classifier": {"vocabulary": classifier[0].vocabulary_, "idf": classifier[0].idf_.tolist(),
                             "labels": classifier[1].classes_.tolist(), "coefficients": classifier[1].coef_.tolist(),
                             "intercept": classifier[1].intercept_.tolist()}}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Experiment report saved to {args.output}")


if __name__ == "__main__":
    main()
