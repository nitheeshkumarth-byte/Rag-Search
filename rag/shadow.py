"""Run a calibrated encoder beside the baseline without serving its results."""

import hashlib
import json
import logging
from threading import BoundedSemaphore, Lock, Thread
from time import perf_counter

from .search import WorkplaceSearch


LOGGER = logging.getLogger(__name__)


def checkpoint_signature(folder):
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            with path.open("rb") as handle:
                files[path.relative_to(folder).as_posix()] = hashlib.file_digest(handle, "sha256").hexdigest()
    return files


class SentenceEncoder:
    def __init__(self, model, chunker):
        self.model = model
        self.chunker = chunker

    def __call__(self, texts):
        return self.model.encode(list(texts), batch_size=16, normalize_embeddings=True,
                                 show_progress_bar=False).tolist()

    def chunks(self, text):
        return self.chunker.chunks(text)


class ShadowSearch:
    def __init__(self, baseline, checkpoint, calibration_path, *, sample_every=20):
        self.baseline = baseline
        self.checkpoint = checkpoint
        self.calibration_path = calibration_path
        self.sample_every = sample_every
        self.calls = 0
        self.slot = BoundedSemaphore(1)
        self.candidate = None
        self.metrics_lock = Lock()
        self.metrics = {"admitted": 0, "droppedBusy": 0, "maxInFlight": 0, "failures": 0, "queueCapacity": 0}

    def status(self):
        with self.metrics_lock:
            return dict(self.metrics)

    def submit(self, query, scope, baseline_result, options):
        if baseline_result["intent"] not in {"hybrid", "insufficient_evidence"} or scope.aggregate_only:
            return
        if not self.slot.acquire(blocking=False):
            with self.metrics_lock:
                self.metrics["droppedBusy"] += 1
            return
        self.calls += 1
        if self.calls % self.sample_every:
            self.slot.release()
            return
        baseline_ids = {(row["collection"], row["id"]) for row in baseline_result["results"]
                        if row.get("type") == "record"}
        try:
            Thread(target=self.compare, args=(query, scope, baseline_ids, options),
                   daemon=True, name="search-shadow").start()
            with self.metrics_lock:
                self.metrics["admitted"] += 1
                self.metrics["maxInFlight"] = 1
        except RuntimeError:
            self.slot.release()
            with self.metrics_lock:
                self.metrics["failures"] += 1
            LOGGER.warning("BGE shadow worker could not start.")

    def load(self):
        from sentence_transformers import SentenceTransformer

        config_bytes = self.calibration_path.read_bytes()
        calibration = json.loads(config_bytes)
        signature = checkpoint_signature(self.checkpoint)
        if signature.get("model.safetensors") != calibration["embeddingRevision"]:
            raise ValueError("The calibration report does not match the checkpoint.")
        revision = hashlib.sha256(json.dumps(signature, sort_keys=True).encode() + config_bytes).hexdigest()
        model = SentenceTransformer(str(self.checkpoint), device="cpu", local_files_only=True)
        model.max_seq_length = 256
        projection = None if self.baseline.demo_catalog else self.baseline.projection
        candidate = WorkplaceSearch(
            self.baseline.path, workplace_field=self.baseline.workplace_field, workplace_id=self.baseline.workplace_id,
            embedder=SentenceEncoder(model, self.baseline.embed), demo_catalog=self.baseline.demo_catalog,
            projection=projection, database_client=self.baseline.database_client,
            embedding_revision=revision,
        )
        selected = calibration["calibration"]["selected"]
        candidate.strong_vector_distance = selected["strong"]
        candidate.vector_distance_limit = selected["limit"]
        if not 0 <= candidate.strong_vector_distance <= candidate.vector_distance_limit <= 2:
            raise ValueError("Invalid calibrated confidence thresholds.")
        return candidate

    def compare(self, query, scope, baseline_ids, options):
        started = perf_counter()
        try:
            if self.candidate is None:
                self.candidate = self.load()
            snapshot = self.baseline.load_records()
            if self.candidate.load_records() != snapshot:
                self.candidate.replace_records(snapshot)
            result = self.candidate.search(query, scope, **options)
            candidate_ids = {(row["collection"], row["id"]) for row in result["results"]
                             if row.get("type") == "record"}
            LOGGER.info("BGE shadow ready elapsed_ms=%.1f baseline=%d candidate=%d overlap=%d",
                        (perf_counter() - started) * 1000, len(baseline_ids), len(candidate_ids),
                        len(baseline_ids & candidate_ids))
        except Exception as error:
            with self.metrics_lock:
                self.metrics["failures"] += 1
            LOGGER.warning("BGE shadow unavailable error_type=%s", type(error).__name__)
        finally:
            self.slot.release()
