#!/usr/bin/env python3
"""Typical snow depth for each SNOTEL station we show -> data/snotel_typical_depth.json (committed; refresh occasionally, not on every conditions refresh).
Source: NRCS National Water and Climate Center AWS Plot Period-of-Record (POR) snow-depth files, public with no key:
  https://nwcc-apps.sc.egov.usda.gov/awdb/site-plots/POR/SNWD/ID/<station name>.json
Each file is a 366-day table (water-year order, Oct 1 first) with a "Median (POR)" column. We keep only that median: one list of 366 values per station,
indexed by the shared "dates" list (MM-DD). This is the median depth for that calendar day over the station's period of record, labeled "typical depth".
It is NOT an official 1991-2020 SNOTEL normal (AWDB publishes no depth normals) and is never used as water content or snowpack percent.
Station names come from AWDB so the file name matches. A station that fails is reported and left out (or kept from the previous file); the script exits 1
if any station failed so a bad run is not committed unnoticed.
    python3 scripts/fetch_snotel_typical.py"""
import urllib.parse, datetime as dt
from ic_common import *

AWDB = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1"
POR = "https://nwcc-apps.sc.egov.usda.gov/awdb/site-plots/POR/SNWD/ID/{name}.json"
OUT = os.path.join(ROOT, "data", "snotel_typical_depth.json")


def station_ids():
    """Every SNOTEL station the site shows: region cards, backcountry peaks, ski and Nordic areas."""
    ids = {x["snotel"]["id"] for x in load_json("data/selected_stations.json")["snow"] if x.get("snotel")}
    ids |= {st["id"] for pk in load_json("data/peaks.json").get("peaks", []) for st in pk["stations"]}
    ids |= {st["id"] for a in load_json("data/snow_areas.json").get("areas", []) for st in a["stations"]}
    return sorted(ids)


def parse(rows):
    """POR rows -> (dates, medians). Raises when the table is not the documented 366-row layout."""
    if not isinstance(rows, list) or len(rows) < 365 or not all(isinstance(r, dict) and "date" in r and "Median (POR)" in r for r in rows):
        raise RuntimeError("not a 366-day POR table with a 'Median (POR)' column")
    dates = [r["date"] for r in rows]
    med = [r["Median (POR)"] for r in rows]
    if any(not isinstance(m, (int, float)) for m in med) or "12-02" not in dates:
        raise RuntimeError("POR table has missing medians or no 12-02 row")
    return dates, [round(float(m), 1) for m in med]


def build(ids, get):
    """get(url) -> parsed JSON. Returns (data, failures)."""
    names = {s["stationTriplet"]: s["name"] for s in get(q(AWDB + "/stations", stationTriplets=",".join(ids)))}
    try:
        prev = json.load(open(OUT)).get("stations", {})
    except Exception:
        prev = {}
    stations, fails, dates = {}, [], None
    for sid in ids:
        name = names.get(sid)
        try:
            if not name:
                raise RuntimeError("no station name from AWDB")
            d, med = parse(get(POR.format(name=urllib.parse.quote(name))))
            if dates is None:
                dates = d
            elif d != dates:
                raise RuntimeError("date list differs from the other stations")
            stations[sid] = {"name": name, "median": med}
        except Exception as e:
            fails.append((sid, name, f"{type(e).__name__}: {e}"[:120]))
            if sid in prev:
                stations[sid] = prev[sid]  # keep the last good copy
    return {"source": "NRCS NWCC AWS Plot Period-of-Record snow depth (SNWD), Median (POR); typical depth, not an official 1991-2020 normal",
            "generated": dt.date.today().isoformat(), "dates": dates or [], "stations": stations}, fails


def main():
    ids = station_ids()
    data, fails = build(ids, lambda u: http_json(u, timeout=60))
    if not data["stations"]:
        print("no stations fetched; file not written")
        return 1
    tmp = OUT + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, separators=(",", ":"))
    os.replace(tmp, OUT)
    print(f"wrote {OUT}: {len(data['stations'])} of {len(ids)} stations, {len(data['dates'])} days")
    for sid, name, why in fails:
        print(f"  FAILED {sid} {name}: {why}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
