#!/usr/bin/env python3
"""Current air quality by AirNow reporting area for Idaho -> data/parts/airnow_areas.json, as regions.<id>.airAreas.
Source: the same public reporting-area file as fetch_airnow_forecast.py (one pipe-delimited download, no key), its observed rows (DataType O).
Why: fetch_airnow.py asks AirNow's API for the nearest monitors to ten town points, keeps the worst one, and so shows one or two places per region (and
once labeled the Craters of the Moon monitor "Ketchum / Sun Valley"). The reporting-area file names every Idaho area that has a reading, with its own
coordinates, so /air/ can list the real places. Each area is assigned to an IDFG region by its coordinates (build_conditions.py merges these into
regions.<id>.air.points; the town-point readings stay as they are and an area with the same name never shows twice).

Per area: the worst pollutant observed (category first, then AQI, the primary pollutant wins a tie). A row with no AQI number is skipped.
Layout (see fetch_airnow_forecast.py; checked against the real file on Nov 25, 2026): 0 IssueDate | 1 ValidDate MM/DD/YY | 2 ValidTime HH:MM | 3 TimeZone |
4 RecordSequence | 5 DataType (O observed, F forecast, Y yesterday) | 6 PrimaryFlag | 7 ReportingArea | 8 StateCode | 9 Latitude | 10 Longitude | 11 Parameter | 12 AQI
| 13 Category. Failure (HTTP error, layout not recognised, no Idaho observed rows) raises, so run_part keeps the last data.
Run on a real machine after any change: it prints each area it found and the ones it could not place."""
import re
from ic_common import *
from fetch_airnow_forecast import URL, CATS, cat_of, num

# Idaho areas report in local standard or daylight time; any other zone text is skipped, never guessed.
TZ_HOURS = {"PST": -8, "PDT": -7, "MST": -7, "MDT": -6, "UTC": 0, "GMT": 0}


def observed_at(date, hhmm, tz):
    """'2026-11-30T07:00:00-07:00' from the file's own MM/DD/YY, H:MM or HH:MM (the real file writes 7:00, no leading zero) and zone abbreviation; None when any of them is unreadable."""
    off = TZ_HOURS.get((tz or "").strip().upper())
    m, t = re.fullmatch(r"(\d\d)/(\d\d)/(\d\d)", (date or "").strip()), re.fullmatch(r"(\d{1,2}):(\d\d)", (hhmm or "").strip())
    if off is None or not m or not t:
        return None
    return f"20{m.group(3)}-{m.group(1)}-{m.group(2)}T{int(t.group(1)):02d}:{t.group(2)}:00{'-' if off < 0 else '+'}{abs(off):02d}:00"


def parse(text):
    """-> list of Idaho observed rows (area, lat, lon, pollutant, aqi, cat, primary, at). Raises when the file does not look like the documented layout."""
    rows, shaped, other, no_time = [], 0, 0, 0
    for line in text.splitlines():
        f = line.split("|")
        if len(f) < 14:
            continue
        if not (re.fullmatch(r"\d\d/\d\d/\d\d", f[0].strip()) and re.fullmatch(r"\d\d/\d\d/\d\d", f[1].strip())
                and f[5].strip().upper() in ("O", "F", "Y") and re.fullmatch(r"[A-Za-z]{2}", f[8].strip())):
            other += 1
            continue
        shaped += 1
        if f[8].strip().upper() != "ID" or f[5].strip().upper() != "O":
            continue
        aqi = num(f[12])
        if aqi is None:
            continue
        at = observed_at(f[1], f[2], f[3])
        if not at:
            no_time += 1
            continue
        try:
            lat, lon = float(f[9]), float(f[10])
        except ValueError:
            continue
        rows.append({"area": f[7].strip(), "lat": lat, "lon": lon, "pollutant": f[11].strip() or None, "aqi": aqi, "cat": cat_of(aqi, f[13]),
                     "primary": f[6].strip().upper() == "Y", "at": at})
    if not shaped:
        raise RuntimeError(f"AirNow reporting-area file not in the expected layout ({other} unrecognised lines)")
    if no_time:
        print(f"AirNow areas: {no_time} observed rows skipped (unreadable time or zone)")
    if not rows:
        raise RuntimeError("AirNow file has no Idaho observed rows with an AQI")
    return rows


def build_regions(rows):
    find = region_finder()
    areas = {}
    for r in rows:
        areas.setdefault(r["area"], []).append(r)
    out, unplaced = {}, []
    for name, rs in sorted(areas.items()):
        rid = find(rs[0]["lon"], rs[0]["lat"])
        if not rid:
            unplaced.append(name)
            continue
        top = max(rs, key=lambda r: ((r["cat"] or 0), r["aqi"], r["primary"], r["at"]))  # worst category, then AQI; the primary pollutant and the newer hour break a tie
        out.setdefault(rid, {"airAreas": []})["airAreas"].append(
            {"name": name, "aqi": reading(top["aqi"], "AQI", top["at"], "AirNow", True), "category": CATS.get(top["cat"]), "pollutant": top["pollutant"],
             "siteName": None, "lat": top["lat"], "lon": top["lon"]})
    if unplaced:
        print("AirNow areas: outside every region (skipped):", ", ".join(unplaced))
    return out


def fetch():
    out = build_regions(parse(http_text(URL)))
    for rid, v in sorted(out.items()):
        for a in v["airAreas"]:
            print(f"  {rid}: {a['name']}: AQI {a['aqi']['value']} {a['category']} ({a['pollutant']}) at {a['aqi']['observedAt']}")
    return out


if __name__ == "__main__":
    run_part("airnow_areas", fetch)
