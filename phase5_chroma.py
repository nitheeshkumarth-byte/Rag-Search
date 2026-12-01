"""Reproduce stale vector IDs during concurrent legacy Chroma lookup."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Lock
from uuid import uuid4

import chromadb
from chromadb.errors import InternalError

from phase4_validate import DATA, write_report


def exercise(client, coordinated):
    collection = client.create_collection(f"synthetic-chroma-race-{uuid4().hex}", embedding_function=None)
    collection.upsert(ids=["anchor", "changing-0"], embeddings=[[1.0, .1], [.9, .1]])
    start = Event()
    lock = Lock() if coordinated else nullcontext()

    def writer():
        start.wait()
        for index in range(1, 81):
            with lock:
                collection.upsert(ids=[f"changing-{index}"], embeddings=[[.9, .1]])
                collection.delete(ids=[f"changing-{index - 1}"])

    def reader():
        start.wait()
        errors = []
        for _ in range(80):
            with lock:
                ids = collection.get(include=[])["ids"]
                try:
                    collection.query(ids=ids, query_embeddings=[[1.0, .1]], n_results=2)
                except InternalError as error:
                    remaining = collection.get(ids=ids, include=[])["ids"]
                    errors.append({"exception": str(error), "requestedIds": len(ids),
                                   "presentIdsAfterFailure": len(remaining), "collection": collection.name})
        return errors

    with ThreadPoolExecutor(max_workers=5) as pool:
        published = pool.submit(writer)
        reads = [pool.submit(reader) for _ in range(4)]
        start.set()
        published.result()
        failures = [error for run in reads for error in run.result()]
    return {"readerQueries": 320, "writerCycles": 80, "readers": 4, "failures": failures}


def process_lock_probe():
    # Two processes can hold identically named registry locks simultaneously.
    with TemporaryDirectory() as tmp:
        ready = Path(tmp) / "ready"
        worker = (
            "from pathlib import Path; import sys,time; from threading import RLock; "
            "from rag.search import CHROMA_LOCKS,CHROMA_LOCKS_GUARD; "
            "key=('synthetic-workspace','same-namespace'); "
            "CHROMA_LOCKS_GUARD.acquire(); lock=CHROMA_LOCKS.setdefault(key,RLock()); "
            "CHROMA_LOCKS_GUARD.release(); lock.acquire(); "
            "Path(sys.argv[1]).touch(); time.sleep(float(sys.argv[2])); lock.release()"
        )
        first = subprocess.Popen([sys.executable, "-c", worker, str(ready), "35"])
        try:
            from time import monotonic, sleep

            deadline = monotonic() + 30
            while not ready.exists() and first.poll() is None and monotonic() < deadline:
                sleep(.05)
            if not ready.exists():
                raise RuntimeError("The first worker did not acquire its registry lock.")
            other = ready.with_name("other")
            subprocess.run([sys.executable, "-c", worker, str(other), "0"], check=True, timeout=25)
            return {"bothProcessesAcquiredTheSameNamedLock": other.exists() and first.poll() is None,
                    "sharedChromaFilesOpened": False}
        finally:
            if first.poll() is None:
                first.terminate()
                first.wait(timeout=10)


def immutable_probe(client):
    reader = client.create_collection(f"synthetic-reader-{uuid4().hex}", embedding_function=None)
    writer = client.create_collection(f"synthetic-writer-{uuid4().hex}", embedding_function=None)
    reader.upsert(ids=["fixed"], embeddings=[[1., .1]])

    def read():
        count = 0
        for _ in range(40):
            result = reader.query(ids=["fixed"], query_embeddings=[[1., .1]], n_results=1)
            count += result["ids"] == [["fixed"]]
        return count

    def write():
        for index in range(40):
            key = f"staged-{index}"
            writer.upsert(ids=[key], embeddings=[[.9, .1]])
            writer.delete(ids=[key])

    with ThreadPoolExecutor(max_workers=5) as pool:
        writes = pool.submit(write)
        reads = [pool.submit(read) for _ in range(4)]
        writes.result()
        return {"readerQueries": 160, "consistentReads": sum(result.result() for result in reads),
                "writerCycles": 40, "oldReaderNamespaceRetained": True}


def main():
    client = chromadb.EphemeralClient()
    report = {"version": chromadb.__version__, "syntheticOnly": True,
              "uncoordinated": exercise(client, False), "sharedLock": exercise(client, True),
              "historicalRootCauseConfirmed": False,
              "historicalContext": "Legacy Chroma regression lookup; historical snapshot and vector state unavailable."}
    report["multiProcessCoordination"] = process_lock_probe()
    report["immutableNamespace"] = immutable_probe(client)
    output = DATA / "phase6-chroma-concurrency.json"
    write_report(output, report)
    print(f"Missing-ID failures before coordination: {len(report['uncoordinated']['failures'])}")
    print(f"Lookup failures with a shared lock: {len(report['sharedLock']['failures'])}")
    print(json.dumps(report["multiProcessCoordination"]))


if __name__ == "__main__":
    main()
