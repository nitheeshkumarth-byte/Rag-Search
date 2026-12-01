"""Repeated authenticated HTTP cold/warm shadow-capacity sweep on synthetic records."""

import argparse
from hashlib import sha256
from itertools import cycle, islice
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import torch

from api import Handler, SearchServer
from phase3_readiness import latency
from phase4_load import QUERIES, run_workload
from phase4_validate import DATA, write_report
from rag.demo import demo_records
from rag.identity import ApiIdentities
from rag.postgres import open_store
from rag.roles import load_roles
from rag.search import MiniLM, WorkplaceSearch
from rag.shadow import ShadowSearch
from rag.timing import collect


def profiled_server(completed):
    class ProfiledServer(SearchServer):
        daemon_threads = False

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.dispatched = {}
            self.dispatch_lock = Lock()

        def process_request(self, request, client_address):
            with self.dispatch_lock:
                self.dispatched[request] = perf_counter()
            return super().process_request(request, client_address)

        def process_request_thread(self, request, client_address):
            with self.dispatch_lock:
                started = self.dispatched.pop(request)
            with collect() as stages:
                stages["worker_dispatch"] = (perf_counter() - started) * 1000
                try:
                    super().process_request_thread(request, client_address)
                finally:
                    completed.append(dict(stages))

    return ProfiledServer


def stage_metrics(samples):
    buckets = {}
    for row in samples:
        for stage, sample in row.items():
            buckets.setdefault(stage, []).append(sample)
    return {stage: {**latency(values), "samples": len(values)} for stage, values in sorted(buckets.items())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stages", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    torch.set_num_threads(2)
    trials = []
    with TemporaryDirectory() as tmp, open_store(SimpleNamespace(database_url=None, data_directory=Path(tmp))) as db:
        directory = Path(tmp)
        baseline = WorkplaceSearch(directory, workplace_field="workplaceId", workplace_id="demo",
                                   embedder=MiniLM(DATA / "models"), demo_catalog=True, database_client=db)
        baseline.initialize(demo_records)
        roles = load_roles()
        token = "a" * 43
        registry = directory / "identities.json"
        write_report(registry, [{"subject": "synthetic-load", "role": "site-admin",
                                 "tokenSha256": sha256(token.encode()).hexdigest()}])
        identities = ApiIdentities(registry, roles.roles)
        shadow = ShadowSearch(baseline, DATA / "full-encoder-experiment-model",
                              DATA / "full-encoder-calibration.json", sample_every=2)
        with patch.object(Handler, "log_message"):
            for round_number in (1, 2):
                for users in (1, 4, 8, 16, 32):
                    queries = list(islice(cycle(QUERIES), max(4, users)))
                    order = (None, shadow) if round_number == 1 else (shadow, None)
                    for worker in order:
                        before = worker.status() if worker is not None else {}
                        samples = []
                        server = profiled_server(samples) if args.stages else SearchServer
                        with patch("phase4_load.SearchServer", server):
                            result = run_workload(baseline, roles, identities, token, worker, workers=users,
                                                  queries=queries, update=False,
                                                  warm_shadow=worker is not None and worker.candidate is None)
                        if args.stages:
                            result["stages"] = stage_metrics(samples)
                        if before:
                            for metric in ("admitted", "droppedBusy", "failures"):
                                result["shadow"][metric] -= before[metric]
                        trial = {"round": round_number, "shadowEnabled": worker is not None, **result}
                        trials.append(trial)
                        print(f"round={round_number} users={users} shadow={worker is not None}"
                              f" p95={trial['latency']['p95Ms']:.0f}ms errors={trial['errors']}", flush=True)
    report = {"syntheticOnly": True, "generationMeasured": False, "rounds": 2, "trials": trials,
              "scope": "mixed authenticated retrieval; input latency includes authorization and receipt creation",
              "measurementLimits": ["local single-process server", "warmed indexes", "RSS excludes PostgreSQL"]}
    output = args.output or DATA / ("phase6-stage-profile.json" if args.stages else "phase5-concurrent-load.json")
    write_report(output, report)
    print(output)


if __name__ == "__main__":
    main()
