#!/usr/bin/env python3
"""Offline test of the refresh time limits (no network, about 15 s):
  1. A server that trickles a byte a second (the Dec 17 SNOTEL pattern) never trips the per-request timeout, but run_part
     gives up at its overall limit and keeps the previous data, marked not-ok.
  2. refresh_all.sh with stand-in fetchers: one hangs inside run_part (stopped by the source limit), one hangs and ignores
     the alarm (killed by the shell's hard limit). Both keep their previous data marked not-ok, the others are written ok,
     each block is printed with its time, and the build step still runs, well inside the limit.
    python3 scripts/test_refresh_limits.py"""
import http.server, json, os, shutil, subprocess, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
fails = []
def check(name, ok, extra=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({extra})" if extra else ""))
    if not ok: fails.append(name)

# 1. slow trickle against the real http_json + run_part
with tempfile.TemporaryDirectory() as tmp:
    os.environ["IC_SOURCE_LIMIT_S"] = "2"
    sys.path.insert(0, HERE)
    import ic_common as c
    c.PARTS = tmp
    class Trickle(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            try:
                for _ in range(30):
                    self.wfile.write(b" "); self.wfile.flush(); time.sleep(0.5)
            except Exception:
                pass
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Trickle)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    json.dump({"source": "slow", "fetchedAt": "2026-12-17T14:08:59+00:00", "ok": True, "error": None, "regions": {"southwest": {"snow": "old"}}},
              open(os.path.join(tmp, "slow.json"), "w"))
    t0 = time.time()
    part = c.run_part("slow", lambda: c.http_json(f"http://127.0.0.1:{srv.server_address[1]}/", timeout=60))
    took = time.time() - t0
    srv.shutdown()
    check("trickling server: gives up at the source limit", 1.5 < took < 5, f"{took:.1f} s")
    check("trickling server: not-ok, previous data kept", part["ok"] is False and part["regions"] == {"southwest": {"snow": "old"}}
          and part["fetchedAt"] == "2026-12-17T14:08:59+00:00" and "gave up" in (part["error"] or ""), part.get("error"))

# 2. refresh_all.sh with stand-in fetchers in a scratch copy
QUICK = 'import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import ic_common as c\nc.run_part("{part}", lambda: {{"southwest": {{"x": "new"}}}})\n'
SOFT_HANG = 'import sys, os, time; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import ic_common as c\nc.run_part("usgs", lambda: time.sleep(600))\n'
HARD_HANG = 'import signal, time\nsignal.signal(signal.SIGALRM, signal.SIG_IGN)\nprint("stuck", flush=True)\ntime.sleep(600)\n'
NWS = 'import json, os\nd = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "parts")\nos.makedirs(d, exist_ok=True)\njson.dump({"source": "nws", "ok": True, "forecast": {}, "alerts": {}}, open(os.path.join(d, "nws.json"), "w"))\n'
BUILD = 'import glob, json, os\nfor p in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "parts", "*.json"))):\n    print("part", os.path.basename(p), json.load(open(p))["ok"])\n'
parts = {"fetch_snotel": "snotel", "fetch_usgs": "usgs", "fetch_noaa": "noaa", "fetch_airnow": "airnow", "fetch_airnow_forecast": "airnow_forecast",
         "fetch_airnow_areas": "airnow_areas", "fetch_nifc": "nifc", "fetch_511": "idaho511", "fetch_r2r": "r2r"}
with tempfile.TemporaryDirectory() as root:
    sd, pd = os.path.join(root, "scripts"), os.path.join(root, "data", "parts")
    os.makedirs(sd); os.makedirs(pd)
    shutil.copy(os.path.join(HERE, "refresh_all.sh"), sd); shutil.copy(os.path.join(HERE, "ic_common.py"), sd)
    for s, p in parts.items():
        open(os.path.join(sd, s + ".py"), "w").write(SOFT_HANG if s == "fetch_usgs" else HARD_HANG if s == "fetch_snotel" else QUICK.format(part=p))
    open(os.path.join(sd, "fetch_nws.py"), "w").write(NWS)
    open(os.path.join(sd, "build_conditions.py"), "w").write(BUILD)
    for p in ("snotel", "usgs"):
        json.dump({"source": p, "fetchedAt": "2026-12-17T14:08:59+00:00", "ok": True, "error": None, "regions": {"southwest": {"x": "old"}}},
                  open(os.path.join(pd, p + ".json"), "w"))
    env = dict(os.environ, IC_SOURCE_LIMIT_S="2", IC_HARD_LIMIT_S="4", IC_USER_AGENT="test")
    t0 = time.time()
    r = subprocess.run(["bash", os.path.join(sd, "refresh_all.sh")], env=env, capture_output=True, text=True, timeout=60)
    took = time.time() - t0
    out = r.stdout
    check("refresh_all finishes well inside the limit", took < 15 and r.returncode == 0, f"{took:.1f} s, exit {r.returncode}")
    check("build step still runs", "== build" in out and "part nws.json True" in out)
    sn, us = (json.load(open(os.path.join(pd, p + ".json"))) for p in ("snotel", "usgs"))
    check("hung fetcher ignoring the alarm is killed, previous data kept, not-ok",
          sn["ok"] is False and sn["regions"] == {"southwest": {"x": "old"}} and "killed" in (sn["error"] or ""), sn.get("error"))
    check("hung fetcher inside run_part stops at the source limit, previous data kept, not-ok",
          us["ok"] is False and us["regions"] == {"southwest": {"x": "old"}} and "gave up" in (us["error"] or ""), us.get("error"))
    others = [json.load(open(os.path.join(pd, p + ".json")))["ok"] for s, p in parts.items() if s not in ("fetch_snotel", "fetch_usgs")]
    check("the other sources are written ok", all(others) and len(others) == 7)
    order = [l.split()[1] for l in out.splitlines() if l.startswith("== fetch_")]
    check("blocks print as fetchers finish, with times", order[-1] == "fetch_snotel" and "fetch_snotel (" in out and " s)" in out
          and "!! fetch_snotel killed after 4 s" in out, " ".join(order))
    if fails: print(out, r.stderr)
# 3. fetch_nws has its own limit around the whole fetch (it doesn't use run_part)
with tempfile.TemporaryDirectory() as tmp:
    os.environ["IC_NWS_LIMIT_S"] = "1"
    import fetch_nws as nws
    nws.NWS_LIMIT_S = 1
    nws.PART = os.path.join(tmp, "nws.json")
    prev = {"source": "nws", "fetchedAt": "2026-12-17T14:08:59+00:00", "ok": True, "error": None, "forecast": {"southwest": "old"}, "alerts": {}}
    json.dump(prev, open(nws.PART, "w"))
    def slow_forecasts(*a, **k):
        for _ in range(100):
            try:
                time.sleep(0.1)  # an inner `except Exception` (like the per-spot retries) must not swallow the limit
            except Exception:
                pass
    nws.forecasts = slow_forecasts
    t0 = time.time(); nws.main(); took = time.time() - t0
    p = json.load(open(nws.PART))
    check("NWS: whole fetch stops at its limit, previous data kept, not-ok", took < 3 and p["ok"] is False and p["forecast"] == {"southwest": "old"}, f"{took:.1f} s, {p.get('error')}")

print("all passed" if not fails else f"{len(fails)} failed")
sys.exit(1 if fails else 0)
