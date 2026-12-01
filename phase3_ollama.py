"""Benchmark local Ollama first-token latency and grounded completion on synthetic evidence."""

import argparse
import json
from pathlib import Path
from time import perf_counter
from urllib.error import URLError
from urllib.request import Request, urlopen

from rag.generate import OLLAMA_CHAT_URL, SYSTEM_PROMPT, evidence_schema
from rag.guardrails import ground_answer


QUERY = "Which work item records a failed connection from staff laptops?"
EXPECTED = "serviceTickets:BENCH-DISPLAY"
EVIDENCE = {
    EXPECTED: "Title: Staff display pairing failure\nFault: The meeting room display cannot pair with staff laptops.",
    "serviceTickets:BENCH-IMAGING": "Title: Laptop battery warning\nFault: The battery is not holding charge.",
    "assets:BENCH-STORE": "Name: Barcode printer\nLocation: Stores dispatch desk.",
    "incidents:BENCH-READER": "Description: The badge reader alarm sounded after a power interruption.",
}


def measure(model, excerpts, timeout, *, think_off=False, query=QUERY, expected=None):
    body = {"model": model, "stream": True, "keep_alive": "5m", "format": evidence_schema(excerpts),
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": json.dumps({"query": query, "excerpts": excerpts})}],
            "options": {"temperature": 0, "num_predict": 160}}
    if think_off:
        body["think"] = False
    request = Request(OLLAMA_CHAT_URL, data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
    started = perf_counter()
    first = None
    parts = []
    timing = {}
    outcome = "incomplete"
    sources = []
    verified = []
    abstained = False
    try:
        with urlopen(request, timeout=timeout) as response:
            for line in response:
                if perf_counter() - started > timeout:
                    raise TimeoutError
                event = json.loads(line)
                content = event.get("message", {}).get("content", "")
                if content:
                    if first is None:
                        first = (perf_counter() - started) * 1000
                    parts.append(content)
                if event.get("done"):
                    timing = {key: event[key] for key in ("load_duration", "prompt_eval_count", "prompt_eval_duration",
                                                         "eval_count", "eval_duration") if key in event}
                    if event.get("done_reason") == "stop":
                        raw = "".join(parts)
                        try:
                            abstained = json.loads(raw) == {"evidence": []}
                        except json.JSONDecodeError:
                            pass
                        answer = ground_answer(raw, excerpts)
                        sources = answer["sources"]
                        verified = [{key: item[key] for key in ("id", "quote")} for item in answer.get("evidence", ())]
                        outcome = ("grounded" if answer["answerStatus"] == "grounded"
                                   and (EXPECTED if expected is None else expected) in sources
                                   else "insufficient_evidence")
                    break
    except (TimeoutError, URLError, OSError, ValueError) as error:
        outcome = "timeout" if isinstance(error, TimeoutError) or isinstance(
            getattr(error, "reason", None), TimeoutError) else "unavailable"
    return {"model": model, "evidenceCount": len(excerpts), "timeToFirstTokenMs": first,
            "thinkingDisabled": think_off,
            "explicitAbstention": abstained,
            "verifiedSources": sources, "verifiedEvidence": verified,
            "elapsedMs": (perf_counter() - started) * 1000, "outcome": outcome, "ollama": timing}


def load_model(model, keep_alive):
    request = Request(OLLAMA_CHAT_URL, data=json.dumps({"model": model, "messages": [],
                                                       "keep_alive": keep_alive}).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=65) as response:
        return json.load(response).get("done") is True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("data") / "phase3-ollama.json")
    parser.add_argument("--controlled", action="store_true",
                        help="Unload and reload model weights for cold and warm comparisons")
    parser.add_argument("--think-off", action="store_true")
    args = parser.parse_args()
    runs = []
    for model in ("llama3.1:8b", "qwen3.5:4b"):
        contexts = (EVIDENCE, {EXPECTED: EVIDENCE[EXPECTED]})
        trials = (("cold", contexts[0]), ("warm", contexts[0]), ("cold", contexts[1]), ("warm", contexts[1])
                  if args.controlled else tuple(("uncontrolled", excerpts) for excerpts in contexts))
        for state, excerpts in trials:
            if state in {"cold", "warm"}:
                load_model(model, 0)
            if state == "warm":
                load_model(model, "5m")
            result = measure(model, excerpts, 65, think_off=args.think_off)
            result["modelState"] = state
            print(json.dumps(result), flush=True)
            runs.append(result)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"syntheticOnly": True, "runs": runs}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
