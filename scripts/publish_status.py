#!/usr/bin/env python3
"""Write dist/status.json: a tiny health summary of the build, served at /status.json for external uptime monitors.
Run by the refresh workflow after `npm run build` and before the deploy (a failed run only skips this file; the site still deploys).

  python3 scripts/publish_status.py [conditions.json] [output.json]

Reads data/conditions.json and keeps, per source, only ok / fetchedAt / ageMinutes / stale. The `error` text is never copied: errors can contain URLs and the repo is public.
"status" is "ok" when at least one source is ok and "down" when every source is down (the same rule as source_health.py). A partial outage stays "ok" with the
failed names in "degraded", because one source down is routine. The file is compact JSON with no spaces, so a keyword check can match "status":"ok" exactly.

IMPORTANT: ageMinutes and stale are true only at BUILD time. A static file cannot age. Consumers judge freshness by comparing generatedAt to the current time.
The "refresh stopped" alert comes from the healthchecks.io heartbeat in the workflow, not from this file.

A missing or unreadable conditions.json fails loudly (exit 1). That leaves no status.json, and the external monitor then alerts, which is what we want."""
import json, os, re, sys, datetime as dt

STALE_MIN = 180   # a source whose last good fetch is more than this many minutes before the build counts as stale
BAD = [r"/Users/", r"/home/", r"[A-Za-z]:\\", r"api[_-]?key", r"secret", r"password", r"bearer\s", r"authorization"]
ENV_KEYS = ("IDAHO511_API_KEY", "AIRNOW_API_KEY", "USGS_API_KEY", "CLOUDFLARE_API_TOKEN", "HEALTHCHECKS_PING_URL", "GH_DISPATCH_TOKEN")


def _iso(ts):
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def build_status(cond, env=None):
    """conditions dict -> the status dict. Raises ValueError when generatedAt or sources are missing."""
    env = os.environ if env is None else env
    gen, srcs = cond.get("generatedAt"), cond.get("sources")
    if not gen or not isinstance(srcs, dict):
        raise ValueError("conditions.json has no generatedAt or sources")
    gen_t = _iso(gen)
    out, degraded = {}, []
    for name in sorted(srcs):
        s = srcs[name] or {}
        ok, fetched = bool(s.get("ok")), s.get("fetchedAt")
        try:
            age = max(0, int((gen_t - _iso(fetched)).total_seconds() // 60)) if fetched else None
        except Exception:
            age, fetched = None, None
        out[name] = {"ok": ok, "fetchedAt": fetched, "ageMinutes": age, "stale": age is None or age > STALE_MIN}
        if not ok:
            degraded.append(name)
    n_ok = len(out) - len(degraded)
    sha = (env.get("GITHUB_SHA") or "")[:7]
    return {"status": "ok" if n_ok > 0 else "down", "generatedAt": gen, "version": sha or "local", "ref": env.get("GITHUB_REF_NAME") or "local",
            "sourcesOk": n_ok, "sourcesTotal": len(out), "degraded": degraded, "sources": out}


def render(status):
    return json.dumps(status, ensure_ascii=False, separators=(",", ":"))


def safe(text, env=None):
    """Raise ValueError when the text looks like it holds a key, a password, a local path, or the value of a secret env var."""
    env = os.environ if env is None else env
    for pat in BAD:
        m = re.search(pat, text, re.I)
        if m:
            raise ValueError(f"found '{m.group(0)}' in the status output")
    for name in ENV_KEYS:
        v = env.get(name, "")
        if len(v) >= 8 and v in text:
            raise ValueError(f"the value of {name} appears in the status output")


def main(argv):
    src = argv[1] if len(argv) > 1 else "data/conditions.json"
    dest = argv[2] if len(argv) > 2 else "dist/status.json"
    try:
        cond = json.load(open(src, encoding="utf-8"))
        text = render(build_status(cond))
        safe(text)
    except Exception as e:
        sys.exit(f"publish_status: {type(e).__name__}: {e}; not writing {dest}")
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"publish_status: wrote {dest} ({len(text)} bytes)")


if __name__ == "__main__":
    main(sys.argv)
