"""Direct worker deadlines and free model selection. No project data in shared history."""
from contextlib import contextmanager, closing
import io
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
from time import monotonic, time, sleep
from math import ceil
import urllib.request
import urllib.error

FREE = "openrouter/free"
_local = threading.local()
SECONDS = 60


def error_info(exc):
    """Only pass timing and fixed categories back. Never echo provider text."""
    headers = exc.headers or {}
    info = {}
    for name in ("Retry-After", "X-RateLimit-Reset"):
        value = headers.get(name, "")
        if re.fullmatch(r"[0-9]{1,15}", value):
            info[name] = value
    try:
        err = json.loads(exc.read(16384)).get("error", {})
        message = str(err.get("message", "")).lower()
        if exc.code == 429:
            if "per-day" in message or "daily" in message or "per day" in message:
                info["scope"] = "daily"
            elif "upstream" in message or (err.get("metadata") or {}).get("provider_name"):
                info["scope"] = "upstream"
        elif exc.code == 400:
            for key in ("reasoning", "max_tokens", "tools", "context length", "messages"):
                if key in message:
                    info["field"] = key
                    break
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return info


def _child():
    url, data, headers, seconds = json.load(sys.stdin.buffer)
    req = urllib.request.Request(url, data.encode() if data is not None else None, headers)
    try:
        # Never forward a request containing an API key to a redirect target.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None
        with urllib.request.build_opener(NoRedirect).open(req, timeout=seconds) as response:
            raw = response.read(8_000_001)
            if len(raw) > 8_000_000:
                raise ValueError("Response too large")
            sys.stdout.buffer.write(b"200" + raw)
    except urllib.error.HTTPError as exc:
        sys.stdout.buffer.write(str(exc.code).encode() + json.dumps(error_info(exc)).encode())
    except TimeoutError:
        sys.stdout.buffer.write(b"000")


if __name__ == "__main__":
    _child()
    sys.exit(0)


class Deadline(ValueError):
    pass


@contextmanager
def attempt(label, options=None, seconds=None):
    _local.options = options or {}
    _local.end = monotonic() + min(SECONDS, seconds or SECONDS)
    try:
        with progress(label):
            yield
    finally:
        del _local.end, _local.options


@contextmanager
def progress(label, interval=10):
    stop = threading.Event()
    start = monotonic()
    def tick():
        while not stop.wait(interval):
            print(f"{label} still working ({monotonic()-start:.0f}s)", flush=True)
    thread = threading.Thread(target=tick, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def remaining():
    import swarm_metrics as metrics
    left = _local.end - monotonic() if hasattr(_local, "end") else SECONDS
    if left <= 0:
        raise Deadline("Worker deadline reached")
    return metrics.timeout(left)


def fetch(request, limit=None):
    """Bound the entire exchange including slow streams, DNS and TLS on Windows."""
    import workers
    seconds = remaining() if limit is None else min(limit, remaining())
    payload = json.dumps([request.full_url, request.data.decode() if request.data else None,
                          dict(request.header_items()), seconds]).encode()
    try:
        proc = subprocess.run([sys.executable, "-I", str(Path(__file__).resolve())],
                              input=payload, capture_output=True, env=workers.env(), timeout=seconds)
    except subprocess.TimeoutExpired:
        raise Deadline(f"Worker deadline reached ({seconds:.1f}s remaining at dispatch)") from None
    status = proc.stdout[:3]
    if proc.returncode or not status.isdigit():
        raise OSError("Worker transport failed")
    if status == b"000":
        raise Deadline("Worker deadline reached")
    if status != b"200":
        info = json.loads(proc.stdout[3:] or b"{}")
        raise urllib.error.HTTPError(request.full_url, int(status), "HTTP failure", info, None)
    return io.BytesIO(proc.stdout[3:])


def options():
    return getattr(_local,"options",{})


class Throttle:
    """Share a provider's retry window across all workers in one run."""
    def __init__(self):
        self.lock = threading.Lock()
        self.until = 0
        self.daily = False

    def notice(self, headers):
        delay = int(headers.get("Retry-After") or 0)
        reset = int(headers.get("X-RateLimit-Reset") or 0)
        if reset > 10**12:
            reset /= 1000
        delay = max(delay, ceil(reset - time()), 2)
        with self.lock:
            self.daily |= headers.get("scope") == "daily"
            self.until = max(self.until, monotonic()+delay)
        return delay

    def wait(self):
        while True:
            with self.lock:
                delay = self.until - monotonic()
                if self.daily:
                    raise ValueError("OpenRouter HTTP 429: daily limit reported. Wait for reset.")
            if delay <= 0:
                return
            if delay > 10 or delay >= remaining():
                raise ValueError(f"OpenRouter HTTP 429: retry in {ceil(delay)}s or later.")
            print(f"OpenRouter cooling down for {ceil(delay)}s", flush=True)
            sleep(delay)


throttle = Throttle()


def candidates(data, settings=None):
    models = []
    for item in data:
        name = item.get("id", "")
        price = item.get("pricing") or {}
        arch = item.get("architecture") or {}
        if (not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+:free", name)
                or "text" not in arch.get("input_modalities", [])
                or "text" not in arch.get("output_modalities", [])
                or item.get("context_length", 0) < 32768
                or any(price.get(k) not in ("0", "0.0", 0) for k in ("prompt","completion"))):
            continue
        params = item.get("supported_parameters") or []
        # Tool-only routers can advertise text output without accepting plain chat.
        if re.search(r"tool[-_]?call|function[-_]?call|embedder|reranker|moderation", name, re.I):
            continue
        limit = (item.get("top_provider") or {}).get("max_completion_tokens")
        if type(limit) is int and 0 < limit < 2048:
            continue
        if settings is not None:
            settings[name] = dict(reasoning="reasoning" in params,
                                  cap=limit if type(limit) is int and limit > 0 else 6144)
        # Favor models without an explicit reasoning mode on the first run.
        models.append((int("reasoning" in params), int("code" not in name.lower()),
                       int("response_format" not in params), name))
    return list(dict.fromkeys([m[-1] for m in sorted(models)] + [FREE]))


class Pool:
    def __init__(self, models, path, settings=None):
        self.settings = settings or {}
        self.models = models
        self.path = path
        self.stats = {}
        self.lock = threading.Lock()
        self.cool = set()
        self.used = set()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(path, timeout=1)) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS samples(
                    model TEXT, kind TEXT, seconds REAL, ok INTEGER)""")
                for row in db.execute("SELECT * FROM samples ORDER BY rowid DESC LIMIT 500").fetchall()[::-1]:
                    self._add(*row)
        except (OSError, sqlite3.Error):
            self.path = None
            print("Shared routing history unavailable. Using this run only.", flush=True)

    def _add(self, model, kind, seconds, ok):
        for key in [(model,kind),(model,"*")]:
            samples = self.stats.setdefault(key, [])
            samples.append(seconds if ok else 90)
            del samples[:-12]

    def proven(self, model, kind):
        with self.lock:
            # Rejected samples carry a 90-second penalty. Keep the full window
            # for a model with a recent approved edit for this file type.
            return any(t < 90 for t in self.stats.get((model,kind), [])[-3:])

    def pick(self, kind, avoid=None):
        with self.lock:
            def rank(model):
                samples = self.stats.get((model,kind)) or self.stats.get((model,"*"), [])
                score = (sum(samples)+30)/(len(samples)+1)
                return (model == avoid, model in self.cool, score, model in self.used)
            choice = min(self.models, key=rank)
            self.used.add(choice)
            return choice

    def record(self, model, kind, seconds, ok):
        with self.lock:
            self._add(model,kind,seconds,ok)
            if not ok:
                self.cool.add(model)
            if self.path:
                try:
                    with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
                        db.execute("INSERT INTO samples VALUES(?,?,?,?)",(model,kind,seconds,int(ok)))
                        db.execute("DELETE FROM samples WHERE rowid <= (SELECT max(rowid)-500 FROM samples)")
                except sqlite3.Error:
                    self.path = None
                    print("Routing statistics will stay in memory.", flush=True)


def discover():
    settings = {}
    try:
        req = urllib.request.Request("https://openrouter.ai/api/v1/models")
        with fetch(req, limit=5) as response:
            models = candidates(json.load(response)["data"], settings)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        models = [FREE]
    print(f"Free routing: {len(models)-1} named models plus {FREE}", flush=True)
    return Pool(models, Path.home()/".codex-swarms"/"routing.sqlite", settings)
