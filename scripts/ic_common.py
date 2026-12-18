"""Shared helpers for the data fetchers. Standard library only.
Every fetcher writes data/parts/<source>.json; build_conditions.py merges the parts. On failure a fetcher keeps its previous
part and marks it ok=false, so the site shows last-known data as stale instead of blank."""
import contextlib, json, os, signal, sys, time, urllib.request, urllib.parse, datetime as dt

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PARTS = os.path.join(ROOT, "data", "parts")
# NWS requires a contact (email or site) in the User-Agent. Set the real value in IC_USER_AGENT (your local env file, see secrets/.env.example; GitHub secret in Actions); this is only the fallback.
UA = os.environ.get("IC_USER_AGENT") or "idahoconditions.com (contact@idahoconditions.com)"  # "or": an unset Actions secret arrives as an empty string
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def slug(name):
    return name.lower().replace(" region", "").replace(" ", "-")


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def http_json(url, headers=None, timeout=60):
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
        return json.loads(r.read())


def http_text(url, timeout=60):
    """A plain-text download (pipe-delimited files and the like), decoded leniently: a stray odd byte must not fail the run."""
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def q(base, **params):
    return base + "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})


def load_json(rel):
    return json.load(open(os.path.join(ROOT, *rel.split("/"))))


def region_finder():
    """Returns f(lon, lat) -> region slug or None, using the official IDFG polygons."""
    from region_tools import find_region
    feats = load_json("data/idfg_regions.geojson")["features"]
    return lambda lon, lat: (lambda n: slug(n) if n else None)(find_region(feats, lon, lat))


def reading(value, unit, observed, source, provisional=False):
    """A Reading per docs/conditions-schema.md. status is re-evaluated by build_conditions.py at build time."""
    return {"value": value, "unit": unit, "observedAt": observed, "status": "fresh" if value is not None else "missing",
            "provisional": provisional, "source": source}


# Overall time limit per source, in seconds. The per-request timeout only fires after that long with no data, so a server that
# answers slowly (Dec 17: SNOTEL/AWDB) could keep a fetcher going for many minutes. Past this limit the source fails like any
# other error: run_part keeps its previous data and marks it not-ok. refresh_all.sh also kills any fetcher still running later.
SOURCE_LIMIT_S = int(os.environ.get("IC_SOURCE_LIMIT_S") or 300)  # env override is for scripts/test_refresh_limits.py


class SourceTimeout(BaseException):
    """BaseException on purpose: the many `except Exception` blocks inside fetchers (per-spot retries and the like) must not
    swallow it and carry on past the limit. run_part and fetch_nws.main catch it by name."""


@contextlib.contextmanager
def time_limit(seconds):
    """Raise SourceTimeout in the main thread once `seconds` have passed (interrupts a blocking network read). Unix only;
    a no-op where SIGALRM is missing."""
    if not seconds or not hasattr(signal, "SIGALRM"):
        yield
        return
    def on_alarm(signum, frame):
        raise SourceTimeout(f"gave up after {seconds} s")
    old = signal.signal(signal.SIGALRM, on_alarm)
    signal.alarm(int(seconds))
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def mark_failed(name, error):
    """Mark an existing data/parts/<name>.json not-ok, keeping its data (used when refresh_all.sh had to kill a fetcher).
    A missing part stays missing, as it would have after the killed run."""
    path = os.path.join(PARTS, f"{name}.json")
    if not os.path.exists(path):
        return None
    try:
        part = json.load(open(path))
    except Exception:  # unreadable: leave it; build_conditions already copes with a bad part
        return None
    part.update({"ok": False, "error": str(error)[:200]})
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(part, fh, indent=1)
    os.replace(tmp, path)
    return part


def run_part(name, fn, limit=None):
    """fn() -> {region_slug: {section: value}}. Writes data/parts/<name>.json; keeps the previous data on failure,
    including when fn runs past `limit` seconds (default SOURCE_LIMIT_S)."""
    path = os.path.join(PARTS, f"{name}.json")
    os.makedirs(PARTS, exist_ok=True)
    try:
        with time_limit(SOURCE_LIMIT_S if limit is None else limit):
            regions = fn()
        part = {"source": name, "fetchedAt": now_utc().isoformat(timespec="seconds"), "ok": True, "error": None, "regions": regions}
    except (Exception, SourceTimeout) as e:
        try:
            part = json.load(open(path)) if os.path.exists(path) else {"source": name, "fetchedAt": None, "regions": {}}
        except Exception:  # previous part is unreadable (half-written): start empty rather than crash
            part = {"source": name, "fetchedAt": None, "regions": {}}
        part.update({"ok": False, "error": f"{type(e).__name__}: {e}"[:200]})
        print("FAILED, keeping previous data:", part["error"])
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:  # write beside, then swap in, so a crash never leaves a half-written part
        json.dump(part, fh, indent=1)
    os.replace(tmp, path)
    print("wrote", path, "| ok:", part["ok"], "| regions:", {k: list(v) for k, v in part["regions"].items()})
    return part


if __name__ == "__main__":  # refresh_all.sh: python3 scripts/ic_common.py mark-failed <part> "<reason>"
    if len(sys.argv) >= 3 and sys.argv[1] == "mark-failed":
        p = mark_failed(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "killed by refresh_all.sh time limit")
        print(f"marked {sys.argv[2]} not-ok, previous data kept" if p else f"no previous {sys.argv[2]} part to mark")
