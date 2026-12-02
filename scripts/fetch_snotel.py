#!/usr/bin/env python3
"""SNOTEL snow depth, 24 h depth change and typical depth for the stations in data/selected_stations.json (plus backcountry peak and ski/Nordic area stations) -> data/parts/snotel.json.
Source: NRCS AWDB REST (no key). Daily values lag about a day, so depth and the 24 h change come from the HOURLY series when it is there (provisional, a few hours old),
from the same hour. Daily values are the fallback.
Typical depth is the period-of-record median depth for that calendar day, from data/snotel_typical_depth.json (built by fetch_snotel_typical.py); it is labeled typical depth, never an official normal.
Water content (SWE) is kept in the data only to judge sensor noise; no page or the Brief shows it. The 24 h change is flagged `noise` when it is +/-1 in and water content did not also rise (ultrasonic depth sensors bounce about an inch)."""
import datetime as dt
from ic_common import *

AWDB = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1"


def daily(item, code):
    for el in item.get("data", []):
        if el["stationElement"]["elementCode"] == code:
            return [v for v in el.get("values", []) if v.get("value") is not None], el
    return [], None


NOISE_IN = 2     # a 24 h depth change smaller than this (i.e. +/-1 in; depth is whole inches) is sensor jitter...
SWE_REAL_IN = 0.2  # ...unless water content rose by at least this much over the same 24 h, which makes it real new snow
JUMP_IN = 6  # a one-hour step this big is a sensor jump (snow does not vanish or arrive in an hour); the 24 h change is then flagged, not trusted
PST = "-08:00"  # SNOTEL timestamps are station standard time (PST) with no zone in the text


def hourly(item, code):
    """[(naive datetime in PST, value)] oldest first, nulls dropped."""
    for el in item.get("data", []):
        if el["stationElement"]["elementCode"] == code:
            out = []
            for v in el.get("values", []):
                if v.get("value") is None:
                    continue
                try:
                    out.append((dt.datetime.strptime(v["date"], "%Y-%m-%d %H:%M"), v["value"]))
                except ValueError:
                    pass
            return sorted(out)
    return []


def is_noise(change, swe_change):
    """True when a 24 h depth change is only sensor jitter: +/-1 in with no matching rise in water content (unknown water content counts as no rise)."""
    return change is not None and 0 < abs(change) < NOISE_IN and not (swe_change is not None and swe_change >= SWE_REAL_IN)


def snow_hourly(it):
    """Depth, water content, 24 h depth change and 24 h water-content change from the latest hourly SNWD reading. None when this station has no hourly depth."""
    h = hourly(it, "SNWD")
    if not h:
        return None
    t, depth = h[-1]
    byt = dict(h)
    prev = next((byt[t - dt.timedelta(hours=k)] for k in (24, 23, 25) if t - dt.timedelta(hours=k) in byt), None)  # the hour a day earlier (or an hour either side)
    last24 = [(a, b) for a, b in zip(h, h[1:]) if b[0] - a[0] == dt.timedelta(hours=1) and b[0] > t - dt.timedelta(hours=24)]
    suspect = any(abs(b[1] - a[1]) > JUMP_IN for a, b in last24)
    w = hourly(it, "WTEQ")
    swe_change = None
    if w:
        wt, wv = w[-1]
        wb = dict(w)
        wprev = next((wb[wt - dt.timedelta(hours=k)] for k in (24, 23, 25) if wt - dt.timedelta(hours=k) in wb), None)
        swe_change = round(wv - wprev, 2) if wprev is not None else None
    return {"t": t, "depth": depth, "change": (depth - prev) if prev is not None else None, "suspect": suspect, "swe": w[-1][1] if w else None, "swe_t": w[-1][0] if w else None, "swe_change": swe_change}


def snow_values(hit, dit):
    """(depth, swe, change, obs, wobs, suspect, basis, noise) for one station: the hourly series (hit) if it has depth, else the daily series (dit)."""
    hs = snow_hourly(hit)
    iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:00") + PST
    w, _ = daily(dit, "WTEQ")
    if hs:
        swe, wobs = (hs["swe"], iso(hs["swe_t"])) if hs["swe"] is not None else ((w[-1]["value"], f"{w[-1]['date']}T23:59:00{PST}") if w else (None, None))
        return hs["depth"], swe, hs["change"], iso(hs["t"]), wobs, hs["suspect"], "hourly", is_noise(hs["change"], hs["swe_change"])
    d, _ = daily(dit, "SNWD")
    obs = f"{d[-1]['date']}T23:59:00{PST}" if d else None
    wobs = f"{w[-1]['date']}T23:59:00{PST}" if w else None
    change = (d[-1]["value"] - d[-2]["value"]) if len(d) >= 2 and d[-1]["date"] > d[-2]["date"] else None
    swe_change = (w[-1]["value"] - w[-2]["value"]) if len(w) >= 2 and w[-1]["date"] > w[-2]["date"] else None
    return (d[-1]["value"] if d else None), (w[-1]["value"] if w else None), change, obs, wobs, False, "daily", is_noise(change, swe_change)


TYPICAL_FILE = "data/snotel_typical_depth.json"


def load_typical():
    """The committed typical-depth lookup, or None when it is missing or unreadable (typical depth is then simply left out)."""
    try:
        d = load_json(TYPICAL_FILE)
        return d if d.get("dates") and d.get("stations") else None
    except Exception:
        return None


def typical_depth(tp, sid, obs):
    """Typical (period-of-record median) depth in inches for this station on the calendar day of the reading `obs` (an ISO time), else None."""
    st = (tp or {}).get("stations", {}).get(sid)
    mmdd = obs[5:10] if obs else dt.date.today().strftime("%m-%d")
    try:
        v = st["median"][tp["dates"].index(mmdd)]
    except (TypeError, KeyError, ValueError, IndexError):
        return None
    return {"value": v, "unit": "in", "date": mmdd, "basis": "period-of-record median"} if isinstance(v, (int, float)) else None


def change_entry(change, obs, prov, suspect, noise):
    return {**reading(change, "in", obs, "NRCS SNOTEL", prov), **({"suspect": True} if suspect else {}), **({"noise": True} if noise else {})}


def fetch():
    find = region_finder()
    entries = [x for x in load_json("data/selected_stations.json")["snow"] if x.get("snotel")]
    peaks = load_json("data/peaks.json").get("peaks", [])  # nearby stations for each backcountry peak (not on the region Snow card)
    areas_ = load_json("data/snow_areas.json").get("areas", [])  # nearby stations for each ski and Nordic area (not resort or trail data)
    ids = sorted({x["snotel"]["id"] for x in entries} | {st["id"] for pk in peaks for st in pk["stations"]} | {st["id"] for a in areas_ for st in a["stations"]})
    end = dt.date.today()
    rows = http_json(q(AWDB + "/data", stationTriplets=",".join(ids), elements="SNWD,WTEQ", duration="DAILY",
                       beginDate=(end - dt.timedelta(days=5)).isoformat(), endDate=end.isoformat(), returnFlags="false"))
    hrows = []
    try:  # hourly depth and water content for the last 3 days; if this fails, daily values still work
        hrows = http_json(q(AWDB + "/data", stationTriplets=",".join(ids), elements="SNWD,WTEQ", duration="HOURLY",
                            beginDate=(end - dt.timedelta(days=3)).isoformat(), endDate=(end + dt.timedelta(days=1)).isoformat(), returnFlags="false"))  # a date-only endDate stops at 00:00 that day, so "today" gives readings that are ~15 h old; tomorrow's date returns everything up to now
    except Exception as e:
        print("hourly lookup failed, using daily values:", e)
    hby = {it["stationTriplet"]: it for it in hrows if isinstance(it, dict)}
    tp = load_typical()
    elev = {}
    try:
        for s in http_json(q(AWDB + "/stations", stationTriplets=",".join(ids))):
            elev[s["stationTriplet"]] = s.get("elevation")
    except Exception as e:
        print("elevation lookup failed:", e)
    by = {it["stationTriplet"]: it for it in rows}
    out = {}
    for x in entries:
        sn = x["snotel"]
        it = by.get(sn["id"], {})
        depth, swe, change, obs, wobs, suspect, basis, noise = snow_values(hby.get(sn["id"], {}), it)
        prov = basis == "hourly"  # hourly readings are provisional until NRCS reviews them
        entry = {"id": sn["id"], "name": sn["name"], "area": x["area"], "elevationFt": elev.get(sn["id"]), "basis": basis,
                 "depth": reading(depth, "in", obs, "NRCS SNOTEL", prov),
                 "typicalDepth": typical_depth(tp, sn["id"], obs),
                 "swe": reading(swe, "in", wobs, "NRCS SNOTEL", prov),
                 "depthChange24h": change_entry(change, obs, prov, suspect, noise)}
        rid = find(sn["lon"], sn["lat"])
        if rid:
            out.setdefault(rid, {}).setdefault("snow", []).append(entry)
    # per-peak nearby stations: out[region]["peaks"][spot id] = [station + distance/direction/feet below summit, ...]
    for pk in peaks:
        lst = []
        for st in pk["stations"]:
            it = by.get(st["id"], {})
            depth, swe, change, obs, wobs, suspect, basis, noise = snow_values(hby.get(st["id"], {}), it)
            prov = basis == "hourly"
            lst.append({"id": st["id"], "name": st["name"], "elevationFt": elev.get(st["id"]) or st.get("elevationFt"),
                        "distanceMi": st["distanceMi"], "bearing": st["bearing"], "feetBelowSummit": st["feetBelowSummit"], "basis": basis,
                        "depth": reading(depth, "in", obs, "NRCS SNOTEL", prov),
                        "typicalDepth": typical_depth(tp, st["id"], obs),
                        "swe": reading(swe, "in", wobs, "NRCS SNOTEL", prov),
                        "depthChange24h": change_entry(change, obs, prov, suspect, noise)})
        out.setdefault(pk["region"], {}).setdefault("peaks", {})[pk["id"]] = lst
    # per-area (ski, Nordic) nearby stations: out[region]["areaStations"][spot id]; distance and feet vs the mid-mountain map point travel with each one
    for a in areas_:
        if not a["stations"]:
            continue
        lst = []
        for st in a["stations"]:
            it = by.get(st["id"], {})
            depth, swe, change, obs, wobs, suspect, basis, noise = snow_values(hby.get(st["id"], {}), it)
            prov = basis == "hourly"
            lst.append({"id": st["id"], "name": st["name"], "elevationFt": elev.get(st["id"]) or st.get("elevationFt"),
                        "distanceMi": st["distanceMi"], "bearing": st["bearing"], "feetVsMid": st["feetVsMid"], "basis": basis,
                        "depth": reading(depth, "in", obs, "NRCS SNOTEL", prov),
                        "typicalDepth": typical_depth(tp, st["id"], obs),
                        "swe": reading(swe, "in", wobs, "NRCS SNOTEL", prov),
                        "depthChange24h": change_entry(change, obs, prov, suspect, noise)})
        out.setdefault(a["region"], {}).setdefault("areaStations", {})[a["id"]] = lst
    return out


if __name__ == "__main__":
    run_part("snotel", fetch)
