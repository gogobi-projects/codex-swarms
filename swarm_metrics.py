"""Per-run timing and provider counters. Never log source, prompts or credentials."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import threading
from time import monotonic
import uuid

_lock = threading.Lock()
_path = None
_run = None


def start(folder):
    global _run, _path
    _run = uuid.uuid4().hex[:10]
    _path = folder / "swarm-metrics.jsonl"
    print(f"Run {_run}. Timing log: {_path}", flush=True)


@contextmanager
def measure(stage):
    start_time = monotonic()
    row = dict(run=_run, stage=stage, utc=datetime.now(timezone.utc).isoformat())
    try:
        yield row
    except BaseException as exc:
        row["error"] = type(exc).__name__
        raise
    finally:
        row["seconds"] = round(monotonic() - start_time, 2)
        if _path is not None:
            with _lock:
                try:
                    with _path.open("a", encoding="utf-8") as stream:
                        print(json.dumps(row), file=stream)
                except OSError:
                    print("Timing log unavailable.")
                counters = " ".join(f"{k}={row[k]}" for k in ("input", "output", "reasoning", "error")
                                    if row.get(k) is not None)
                print(f"{stage} {row['seconds']}s {counters}", flush=True)


def gemini(row, result):
    usage = result.get("usageMetadata") or {}
    row.update(input=usage.get("promptTokenCount"), output=usage.get("candidatesTokenCount"),
               reasoning=usage.get("thoughtsTokenCount"), total=usage.get("totalTokenCount"))


def router(row, result):
    usage = result.get("usage") or {}
    row.update(model=result.get("model"), input=usage.get("prompt_tokens"),
               output=usage.get("completion_tokens"), total=usage.get("total_tokens"),
               reasoning=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens"))
