"""Opt-in request timings without retaining query text or results."""

from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter


STAGES = ContextVar("search_stages", default=None)


@contextmanager
def collect():
    values = defaultdict(float)
    token = STAGES.set(values)
    try:
        yield values
    finally:
        STAGES.reset(token)


def start():
    return perf_counter() if STAGES.get() is not None else None


def finish(stage, started):
    if started is not None:
        STAGES.get()[stage] += (perf_counter() - started) * 1000
