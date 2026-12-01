"""Compare MiniLM and a contrastively fine-tuned BGE encoder on the same index snapshot."""

import argparse
import hashlib
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

from evals import DEMO_CONFIG, measure_ranking
from rag.postgres import open_store
from rag.search import MiniLM
from rag.shadow import SentenceEncoder
from rag.workplace_schema import initialize_site_sample, load_workplace_schema
from tune_search import (AdaptedMiniLM, TRAIN_SUFFIXES, benchmark_rankings, guardrail_eval,
                         make_search, role_training_data)


MODEL_NAME = "BAAI/bge-small-en-v1.5"
DEVELOPMENT_NO_EVIDENCE = (
    "What is the capital city of Iceland?",
    "How do you cook sweet potato fries?",
    "Did a meteor land in the parking lot?",
    "What is the orchestra performing this weekend?",
)


def training_subset(pairs, coverage, per_role):
    selected = []
    offset = 0
    rng = random.Random(42)
    for entry in coverage.values():
        count = entry["retrievalQueries"]
        role_pairs = pairs[offset:offset + count]
        if per_role and count > per_role:
            hard = [pair for pair in role_pairs if "-MATCH" in str(pair[1].id)]
            chosen = rng.sample(hard, min(len(hard), 1))
            selected.extend(chosen)
            remaining = [pair for pair in role_pairs if pair not in chosen]
            selected.extend(rng.sample(remaining, per_role - len(chosen)))
        else:
            selected.extend(role_pairs)
        offset += count
    rng.shuffle(selected)
    return selected


def fit_encoder(model, pairs):
    model.train()
    optimizer = torch.optim.AdamW(model.parameters(), lr=2e-5)
    for start in range(0, len(pairs), 4):
        batch = pairs[start:start + 4]
        texts = [text for query, positive, negatives in batch for text in (query, positive.text, negatives[0].text)]
        features = model.preprocess(inputs=texts)
        embeddings = torch.nn.functional.normalize(model(features)["sentence_embedding"], dim=-1)
        query, positive, negative = embeddings.reshape(len(batch), 3, -1).unbind(1)
        logits = torch.stack(((query * positive).sum(-1), (query * negative).sum(-1)), dim=1) / .07
        loss = torch.nn.functional.cross_entropy(logits, torch.zeros(len(batch), dtype=torch.long))
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        print(f"Encoder batch {start // 4 + 1} | loss={loss.item():.4f}", flush=True)
    model.eval()


def compare(database, directory, model, minilm, baseline, benchmark, revision):
    candidate = make_search(database, directory, SentenceEncoder(model, minilm), embedding_revision=revision)
    candidate.replace_records(baseline.load_records())
    return {**benchmark_rankings(candidate, benchmark), "guardrails": guardrail_eval(candidate)}


def calibrate(database, directory, model, minilm, baseline, development, benchmark, revision):
    candidate = make_search(database, directory, SentenceEncoder(model, minilm), embedding_revision=revision)
    candidate.replace_records(baseline.load_records())
    scope = DEMO_CONFIG.roles["site-admin"][1]
    variants = []
    for strong, limit in ((.58, .68), (.50, .60), (.42, .52), (.34, .44), (.26, .36)):
        candidate.strong_vector_distance, candidate.vector_distance_limit = strong, limit
        false_matches = sum(bool(candidate.search(query, scope)["results"]) for query in DEVELOPMENT_NO_EVIDENCE)
        ranking = measure_ranking(candidate, development, verbose=False)
        variants.append({"strong": strong, "limit": limit, "falseMatches": false_matches, "ranking": ranking})
    selected = min(variants, key=lambda row: (row["falseMatches"], -row["ranking"]["Recall"], -row["ranking"]["NDCG"]))
    candidate.strong_vector_distance, candidate.vector_distance_limit = selected["strong"], selected["limit"]
    result = benchmark_rankings(candidate, benchmark)
    return {"variants": variants, "selected": selected, "holdout": result, "guardrails": guardrail_eval(candidate),
            "developmentVersion": hashlib.sha256(development.read_bytes()).hexdigest()}


def main():
    root = Path(__file__).parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--per-role", type=int, default=3, help="Maximum training queries per role. Use zero for all.")
    parser.add_argument("--benchmark", type=Path, default=root / "ranking_evals.jsonl")
    parser.add_argument("--adapter-report", type=Path, default=root / "data/search-experiment-role-holdout.json")
    parser.add_argument("--output", type=Path, default=root / "data/full-encoder-experiment.json")
    parser.add_argument("--calibrate-model", type=Path, help="Calibrate a previously trained local checkpoint")
    args = parser.parse_args()
    if args.per_role < 0:
        parser.error("--per-role must be nonnegative")
    torch.manual_seed(42)
    torch.set_num_threads(2)
    model = SentenceTransformer(str(args.calibrate_model) if args.calibrate_model else MODEL_NAME,
                                device="cpu", local_files_only=True)
    model.max_seq_length = 256
    minilm = MiniLM(root / "data" / "models")
    judged = {record_id for line in args.benchmark.read_text(encoding="utf-8").splitlines() if line.strip()
              for record_id in json.loads(line)["relevance"]}
    if any(record_id.startswith("TRAIN-") or record_id.endswith(TRAIN_SUFFIXES) for record_id in judged):
        parser.error("The benchmark overlaps training records.")
    with TemporaryDirectory() as tmp, open_store(SimpleNamespace(database_url=None, data_directory=Path(tmp))) as database:
        directory = Path(tmp)
        baseline = make_search(database, directory, minilm)
        initialize_site_sample(baseline, load_workplace_schema())
        if args.calibrate_model:
            with (args.calibrate_model / "model.safetensors").open("rb") as weights_file:
                revision = hashlib.file_digest(weights_file, "sha256").hexdigest()
            calibrated = calibrate(database, directory, model, minilm, baseline,
                                   root / "ranking_development.jsonl", args.benchmark, revision)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            report = {"calibration": calibrated, "embeddingRevision": revision, "promoted": False,
                      "benchmarkVersion": hashlib.sha256(args.benchmark.read_bytes()).hexdigest()}
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(f"Calibration report saved to {args.output}")
            return
        print("MiniLM baseline")
        current = benchmark_rankings(baseline, args.benchmark)
        adapted = None
        if args.adapter_report.is_file():
            weights = np.asarray(json.loads(args.adapter_report.read_text(encoding="utf-8"))["embeddingWeights"],
                                 dtype=np.float32)
            adapter = make_search(database, directory, AdaptedMiniLM(minilm, weights),
                                  embedding_revision=hashlib.sha256(weights.tobytes()).hexdigest())
            adapter.replace_records(baseline.load_records())
            print("MiniLM adapter")
            adapted = benchmark_rankings(adapter, args.benchmark)
        print("Pretrained BGE")
        pretrained = compare(database, directory, model, minilm, baseline, args.benchmark, MODEL_NAME + "-pretrained")
        pairs, _, coverage = role_training_data(baseline, judged)
        subset = training_subset(pairs, coverage, args.per_role)
        if not subset:
            raise ValueError("No training pairs are available.")
        fit_encoder(model, subset)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        model_dir = args.output.with_suffix("").with_name(args.output.stem + "-model")
        model.save_pretrained(str(model_dir))
        with (model_dir / "model.safetensors").open("rb") as weights_file:
            revision = hashlib.file_digest(weights_file, "sha256").hexdigest()
        print("Fine-tuned BGE")
        tuned = compare(database, directory, model, minilm, baseline, args.benchmark, revision)
    report = {"baseline": current, "adapter": adapted, "pretrained": pretrained, "fineTuned": tuned,
              "baseModel": MODEL_NAME, "trainingQueries": len(subset), "embeddingRevision": revision,
              "modelDirectory": str(model_dir), "benchmarkVersion": hashlib.sha256(args.benchmark.read_bytes()).hexdigest(),
              "promoted": False}
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Encoder report saved to {args.output}")


if __name__ == "__main__":
    main()
