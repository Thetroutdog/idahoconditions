#!/usr/bin/env python3
"""Offline tests for scripts/publish_status.py (the /status.json builder).   python3 scripts/test_status.py"""
import json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import publish_status as ps

NAMES = ["nws", "airnow", "snotel", "usgs", "noaa", "nifc", "idaho511", "r2r", "airnow_forecast", "airnow_areas"]
GEN = "2026-12-04T17:09:02+00:00"
src = lambda fetched="2026-12-04T17:07:32+00:00", ok=True, err=None: {"ok": ok, "fetchedAt": fetched, "error": err}
cond = lambda **ov: {"generatedAt": GEN, "regions": {}, "sources": {**{n: src() for n in NAMES}, **ov}}

# all ten ok
s = ps.build_status(cond(), env={"GITHUB_SHA": "e530afb1234567", "GITHUB_REF_NAME": "main"})
assert s["status"] == "ok" and s["degraded"] == [] and s["sourcesOk"] == 10 and s["sourcesTotal"] == 10, s
assert s["generatedAt"] == GEN and s["version"] == "e530afb" and s["ref"] == "main", s
assert s["sources"]["nws"] == {"ok": True, "fetchedAt": "2026-12-04T17:07:32+00:00", "ageMinutes": 1, "stale": False}, s["sources"]["nws"]
assert ps.build_status(cond(), env={})["version"] == "local" and ps.build_status(cond(), env={})["ref"] == "local"

# one source down: still ok, named in degraded
s = ps.build_status(cond(r2r=src(ok=False, err="boom")), env={})
assert s["status"] == "ok" and s["degraded"] == ["r2r"] and s["sourcesOk"] == 9, s

# every source down
s = ps.build_status({"generatedAt": GEN, "sources": {n: src(ok=False, err="x") for n in NAMES}}, env={})
assert s["status"] == "down" and s["sourcesOk"] == 0 and len(s["degraded"]) == 10, s

# no fetchedAt: age null and stale; 4 hours old: stale; 3 hours exactly is not
s = ps.build_status(cond(nws=src(fetched=None, ok=False), usgs=src(fetched="2026-12-04T13:09:02+00:00"), noaa=src(fetched="2026-12-04T14:09:02+00:00")), env={})
assert s["sources"]["nws"]["ageMinutes"] is None and s["sources"]["nws"]["stale"] is True, s["sources"]["nws"]
assert s["sources"]["usgs"]["ageMinutes"] == 240 and s["sources"]["usgs"]["stale"] is True, s["sources"]["usgs"]
assert s["sources"]["noaa"]["ageMinutes"] == 180 and s["sources"]["noaa"]["stale"] is False, s["sources"]["noaa"]

# error text (with a URL and key) never appears; compact output; exact keyword; small
leak = "HTTPError https://example.test/x?api_key=abc123 failed"
text = ps.render(ps.build_status(cond(nifc=src(ok=False, err=leak)), env={}))
assert "abc123" not in text and "error" not in text and "example.test" not in text, text
assert ": " not in text and ", " not in text and '"status":"ok"' in text and len(text) < 3000, (len(text), text[:200])
ps.safe(text, env={})   # clean output passes the scan

# the safety scan refuses keys, local paths and secret values
for bad in ('{"a":"api_key=1"}', '{"p":"/Users/x/y"}', '{"p":"/home/runner"}', '{"t":"Bearer abc"}', '{"x":"password"}'):
    try:
        ps.safe(bad, env={}); raise SystemExit("scan missed " + bad)
    except ValueError:
        pass
try:
    ps.safe('{"x":"supersecretvalue99"}', env={"HEALTHCHECKS_PING_URL": "supersecretvalue99"}); raise SystemExit("scan missed an env value")
except ValueError:
    pass

# command line: writes the file; a missing or broken conditions.json exits non-zero and writes nothing
with tempfile.TemporaryDirectory() as d:
    good, out = os.path.join(d, "c.json"), os.path.join(d, "dist", "status.json")
    json.dump(cond(), open(good, "w"))
    run = lambda *a: subprocess.run([sys.executable, os.path.join(HERE, "publish_status.py"), *a], capture_output=True, text=True)
    r = run(good, out)
    assert r.returncode == 0 and json.load(open(out))["generatedAt"] == GEN, r
    gone = os.path.join(d, "dist2", "status.json")
    assert run(os.path.join(d, "nope.json"), gone).returncode != 0 and not os.path.exists(gone)
    open(os.path.join(d, "bad.json"), "w").write("{not json")
    assert run(os.path.join(d, "bad.json"), gone).returncode != 0 and not os.path.exists(gone)
    json.dump({"generatedAt": GEN}, open(os.path.join(d, "nosrc.json"), "w"))
    assert run(os.path.join(d, "nosrc.json"), gone).returncode != 0

print("status tests ok")
