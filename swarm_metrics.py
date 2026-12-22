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
_local = threading.local()
_counts = {}


def summary():
    free = _counts.get("OpenRouter worker", 0)
    flash = _counts.get("Flash worker", 0)
    share = f"{free/(free+flash):.1%}" if free+flash else "unknown"
    print(f"Codex calls: {_counts.get('Codex CLI', 0)}. Reported direct worker output "
          f"(excluding known reasoning): OpenRouter {free}, Flash {flash}, free share {share}. "
          f"Unmeasured worker calls: {_counts.get('unknown', 0)}.", flush=True)


@contextmanager
def track(job):
    _local.calls = []
    start_time = monotonic()
    try:
        yield
    finally:
        job["_timing"] = {"seconds":round(monotonic()-start_time, 3), "calls":_local.calls}
        del _local.calls



def start(folder):
    global _run, _path
    _run = uuid.uuid4().hex[:10]
    _counts.clear()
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
        if hasattr(_local,"calls") and stage in {"OpenRouter worker","Flash worker","Aider CLI","Gemini review"}:
            _local.calls.append(dict(row))
        if _path is not None:
            with _lock:
                if stage == "Codex CLI":
                    _counts[stage] = _counts.get(stage, 0) + 1
                if stage in ("OpenRouter worker", "Flash worker"):
                    output = row.get("output")
                    thoughts = (row.get("reasoning") or 0) if stage == "OpenRouter worker" else 0
                    if type(output) is int and type(thoughts) is int and 0 <= thoughts <= output:
                        _counts[stage] = _counts.get(stage, 0) + output - thoughts
                    else:
                        _counts["unknown"] = _counts.get("unknown", 0) + 1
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


class LimitReached(RuntimeError):
    """Stop dispatch without counting a budget stop as a bad patch."""


class Budget:
    def __init__(self, tokens, seconds, calls):
        self.remaining = tokens
        self.deadline = monotonic() + seconds
        self.calls = calls
        self.lock = threading.Lock()

    def timeout(self, default):
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise LimitReached("Time budget exhausted. No further model requests.")
        return min(default, remaining)

    @contextmanager
    def reserve(self, cap):
        # Reserve under the lock before dispatching parallel work. Unknown usage,
        # including ambiguous transport failures, consumes the reservation.
        with self.lock:
            self.timeout(1)
            if self.calls <= 0:
                raise LimitReached("Model call budget exhausted.")
            allowed = min(self.remaining, cap)
            if cap and allowed < 128:
                raise LimitReached("Direct API output budget exhausted or reserved.")
            self.remaining -= allowed
            self.calls -= 1
        receipt = {"cap":allowed}
        try:
            yield receipt
        finally:
            used = receipt.get("used")
            if type(used) is int and 0 <= used <= allowed:
                with self.lock:
                    self.remaining += allowed-used


budget = None


def timeout(default):
    return budget.timeout(default) if budget else default


@contextmanager
def reservation(cap):
    if budget is None:
        yield {"cap":cap}
    else:
        with budget.reserve(cap) as ticket:
            yield ticket


def account(ticket, row):
    if type(row.get("total")) is int and type(row.get("input")) is int:
        ticket["used"] = row["total"] - row["input"]
    elif type(row.get("output")) is int and type(row.get("reasoning")) is int:
        ticket["used"] = row["output"] + row["reasoning"]
