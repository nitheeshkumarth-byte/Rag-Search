"""Measure mixed authenticated HTTP retrieval and shadow overhead on synthetic records."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter
from types import SimpleNamespace

import psutil
import torch

from api import SearchServer
from phase3_readiness import latency
from phase4_validate import DATA, write_report
from rag.demo import demo_records
from rag.identity import ApiIdentities
from rag.postgres import open_store
from rag.roles import load_roles
from rag.search import MiniLM, WorkplaceSearch
from rag.shadow import ShadowSearch


QUERIES = ("GP-1024", "Count visitors", "Tata Steel", "Which record covers refrigerant leaking?")


def request(port, token, path, payload=None):
    client = HTTPConnection("127.0.0.1", port, timeout=15)
    try:
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        client.request("POST" if payload is not None else "GET", path,
                       body=json.dumps(payload) if payload is not None else None, headers=headers)
        response = client.getresponse()
        return response.status, json.loads(response.read())
    finally:
        client.close()


def receipt(port, token, query):
    status, data = request(port, token, "/api/input", {"query": query, "answer": False})
    if status != 201:
        raise ValueError(f"Unexpected search input status {status}")
    return data["output"]


def run_workload(baseline, roles, identities, token, shadow, *, workers=4, queries=None,
                 warm_shadow=True, update=True):
    with SearchServer(0, baseline, False, role_config=roles, identities=identities, shadow=shadow) as server:
        server.ready.set()
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port
        process = psutil.Process()

        def search(query):
            started = perf_counter()
            input_ms = None
            try:
                output_url = receipt(port, token, query)
                input_ms = (perf_counter() - started) * 1000
                status, _ = request(port, token, output_url)
                outcome = "ok" if status == 200 else "error"
            except TimeoutError:
                outcome = "timeout"
            except (OSError, ValueError):
                outcome = "error"
            return (perf_counter() - started) * 1000, outcome, process.memory_info().rss, input_ms

        try:
            if shadow is not None and warm_shadow:
                for _ in range(shadow.sample_every):
                    request(port, token, receipt(port, token, "Tata Steel"))
                if not shadow.slot.acquire(timeout=120):
                    raise TimeoutError("Shadow warm-up did not finish.")
                shadow.slot.release()
                if shadow.candidate is None or not shadow.candidate.load_records():
                    raise RuntimeError("Shadow warm-up failed.")
            started = perf_counter()
            cpu_start = process.cpu_times()
            with ThreadPoolExecutor(max_workers=workers) as pool:
                rows = list(pool.map(search, queries or QUERIES * 6))
            elapsed = perf_counter() - started
            cpu_end = process.cpu_times()
            if shadow is not None:
                if not shadow.slot.acquire(timeout=30):
                    raise TimeoutError("The final shadow comparison did not finish.")
                shadow.slot.release()
            first_hops = [row[3] for row in rows if row[3] is not None]
            report = {"requests": len(rows), "workers": workers, "latency": latency([row[0] for row in rows]),
                      "inputLatency": latency(first_hops) if first_hops else {},
                      "cpuCoreEquivalents": (cpu_end.user - cpu_start.user + cpu_end.system - cpu_start.system) / elapsed,
                      "requestsPerSecond": len(rows) / elapsed, "peakSampledProcessRssBytes": max(row[2] for row in rows),
                      "errors": sum(row[1] == "error" for row in rows), "timeouts": sum(row[1] == "timeout" for row in rows)}
            if shadow is not None:
                report["shadow"] = shadow.status()
            if shadow is None and update:
                before = receipt(port, token, "Count visitors")
                baseline.add_record_if_missing("visitors", {
                    "id": "VIS-PHASE4-UPDATE", "name": "Synthetic Index Update", "workplaceId": "demo",
                    "siteId": "main", "visitDate": "2026-12-02", "status": "expected",
                })
                expired = request(port, token, before)[0] == 404
                status, result = request(port, token, receipt(port, token, "VIS-PHASE4-UPDATE"))
                visible = status == 200 and any(row["id"] == "VIS-PHASE4-UPDATE" for row in result["results"])
                report["indexUpdate"] = {"oldReceiptInvalidated": expired, "newRecordVisible": visible}
            return report
        finally:
            server.shutdown()
            thread.join()


def main():
    torch.set_num_threads(2)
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
        enabled = run_workload(baseline, roles, identities, token, shadow)
        disabled = run_workload(baseline, roles, identities, token, None)
    results = {"shadowOff": disabled, "shadowOn": enabled, "syntheticOnly": True,
               "generationMeasured": False, "shadowSampleEvery": 2, "hostCacheFlushed": False,
               "rssExcludesPostgres": True, "trialOrder": ["shadowOn", "shadowOff"]}
    output = DATA / "phase4-concurrent-performance.json"
    write_report(output, results)
    print(output)


if __name__ == "__main__":
    main()
