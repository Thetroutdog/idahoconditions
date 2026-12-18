#!/usr/bin/env python3
"""Fetch NWS forecasts (per region point) and active alerts (statewide, mapped to regions by zone) -> data/parts/nws.json.
Needs data/region_points.json and data/zone_region.json. Set IC_USER_AGENT (NWS requires a contact). Standard library only.
On failure the previous part is kept and marked ok=false so the build shows last-known data as stale."""
import json, os, re, sys, time, urllib.request, urllib.parse, datetime as dt

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PART = os.path.join(ROOT, "data", "parts", "nws.json")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ic_common import SourceTimeout, time_limit  # noqa: E402
NWS_LIMIT_S = int(os.environ.get("IC_NWS_LIMIT_S") or 480)  # overall limit for the whole NWS fetch; past it the previous part is kept and marked ok=false
UA = os.environ.get("IC_USER_AGENT") or "idahoconditions.com (contact@idahoconditions.com)"  # "or": an unset Actions secret arrives as an empty string
MIN_SHARE_SHOW = 0.25   # alert is listed on a region page if the zone has at least this share in the region
MIN_SHARE_LEVEL = 0.30  # ...and counts toward the region's color only at this share or more (or if it is the primary region)


def slug(name):
    return name.lower().replace(" region", "").replace(" ", "-")


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return json.loads(r.read())


def get_retry(url, tries=2, pause=2.0):
    """get() with one retry after a short pause: api.weather.gov answers the odd request with a 5xx or times out, and a spot forecast should survive that."""
    for i in range(tries):
        try:
            return get(url)
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(pause)


def alert_level(props):
    ev, sev = props.get("event") or "", props.get("severity") or ""
    if ev.endswith("Warning") or sev in ("Severe", "Extreme"):
        return "red"
    if ev.endswith(("Advisory", "Watch")) or sev == "Moderate":
        return "amber"
    return None


def afd_url(office):
    """Forecaster discussion (Area Forecast Discussion) page for a forecast office. We link it, not quote it: it is long and written for experts."""
    return f"https://forecast.weather.gov/product.php?site={office}&issuedby={office}&product=AFD" if office else None


def daily(periods):
    """Pair NWS 12-hour periods into calendar days: high (daytime), low (night), short phrase, rain chance, wind, full text. The first day may be tonight only."""
    days, by = [], {}
    for p in periods:
        key = (p.get("startTime") or "")[:10]
        if not key:
            continue
        d = by.get(key)
        if d is None:
            d = by[key] = {"date": key, "name": None, "hi": None, "lo": None, "short": None, "precipChance": None, "precipDay": None, "precipNight": None, "wind": None, "detail": None, "nightDetail": None}
            days.append(d)
        pc = (p.get("probabilityOfPrecipitation") or {}).get("value")
        if pc is not None:
            d["precipChance"] = max(pc, d["precipChance"] or 0)  # the day or night worse of the two; precipDay and precipNight keep them apart so a night storm is not pinned on a daytime phrase
            d["precipDay" if p.get("isDaytime") else "precipNight"] = pc
        if p.get("isDaytime"):
            d.update({"name": p["name"], "hi": p["temperature"], "short": p["shortForecast"], "wind": p.get("windSpeed"), "detail": p.get("detailedForecast")})
        else:
            d["lo"] = p["temperature"]
            d["nightDetail"] = p.get("detailedForecast")
            if d["short"] is None:  # a night-only first day
                d.update({"name": p["name"], "short": p["shortForecast"], "wind": p.get("windSpeed"), "detail": p.get("detailedForecast")})
    return days[:7]


REUSE_MAX_H = 24  # a forecast kept after a failed fetch is dropped once it is this old


def reusable(prev_item, fallback_at, now_dt, max_h=REUSE_MAX_H):
    """The previous forecast for a point or cell, marked reused, when its own fetch time (else the previous run's) is under max_h old; otherwise None."""
    if not prev_item:
        return None
    at = prev_item.get("fetchedAt") or fallback_at
    try:
        age_h = (now_dt - dt.datetime.fromisoformat(at)).total_seconds() / 3600
    except (TypeError, ValueError):
        return None
    return {**prev_item, "fetchedAt": at, "reused": True} if 0 <= age_h < max_h else None


def forecasts(points, prev=None, stats=None):
    out = {}
    prev = prev or {}
    prev_pts = {p["id"]: (rid, p, (prev.get("forecast", {}).get(rid) or {}).get("updated")) for rid, v in prev.get("forecast", {}).items() for p in v.get("points", [])}
    now_dt = dt.datetime.now(dt.timezone.utc)
    for pt in points:
        try:
            meta = get(f"https://api.weather.gov/points/{pt['lat']},{pt['lon']}")["properties"]
            fc = get(meta["forecast"])["properties"]
            raw = fc["periods"]
            periods = [{"name": p["name"], "temp": p["temperature"], "unit": p["temperatureUnit"], "short": p["shortForecast"],
                        "precipChance": (p.get("probabilityOfPrecipitation") or {}).get("value")} for p in raw[:4]]
            out.setdefault(slug(pt["region"]), {"points": [], "updated": fc.get("updateTime") or fc.get("generatedAt")})
            out[slug(pt["region"])]["points"].append({"id": pt["id"], "name": pt["name"], "office": meta.get("gridId"), "periods": periods,
                                                       "days": daily(raw), "discussion": afd_url(meta.get("gridId")), "fetchedAt": now_dt.isoformat(timespec="seconds")})
        except Exception as e:
            old = prev_pts.get(pt["id"])
            kept = reusable(old[1], prev.get("fetchedAt"), now_dt) if old else None
            if kept:  # keep the last good forecast for this point (marked, and dropped after REUSE_MAX_H) instead of a blank strip
                out.setdefault(slug(pt["region"]), {"points": [], "updated": old[2]})["points"].append(kept)
                if stats is not None:
                    stats["region"] = stats.get("region", 0) + 1
                print("forecast failed, kept the previous one:", pt["name"], e)
            else:
                print("forecast failed:", pt["name"], e)
        time.sleep(0.7)
    return out


_zone_pts = {}


def _inside(x, y, ring):
    ok = False
    for i in range(len(ring) - 1):
        (x1, y1), (x2, y2) = ring[i][:2], ring[i + 1][:2]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            ok = not ok
    return ok


def zone_point(zurl):
    """A lat/lon inside an NWS zone (bbox center if it falls inside the polygon, else a vertex). None if the zone can't be read."""
    if zurl in _zone_pts:
        return _zone_pts[zurl]
    pt = None
    try:
        g = (get(zurl).get("geometry") or {})
        polys = [g["coordinates"]] if g.get("type") == "Polygon" else g.get("coordinates", [])
        ring = max((poly[0] for poly in polys), key=len)
        xs, ys = [c[0] for c in ring], [c[1] for c in ring]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        pt = (cy, cx) if _inside(cx, cy, ring) else (ring[0][1], ring[0][0])
        time.sleep(0.3)
    except Exception as e:
        print("zone point failed:", zurl.rsplit("/", 1)[-1], e)
    _zone_pts[zurl] = pt
    return pt


ALERTS_PAGE = "https://www.weather.gov/alerts"  # national active-alerts page; last resort (the old alerts.weather.gov host is retired)


def alert_url(p, zone_map=None):
    """A page that shows this alert's own text. NWS's showsigwx page takes a forecast zone plus a county: the zone is the alert's first Idaho zone,
    the county is the first Idaho county in its SAME codes (016059 -> IDC059). Without a usable zone: the issuing office's page, then the national alerts page."""
    zones = [z.rsplit("/", 1)[-1] for z in p.get("affectedZones", [])]
    zid = next((z for z in zones if z.startswith("IDZ")), None)
    same = next((c for c in (p.get("geocode") or {}).get("SAME", []) if len(c) == 6 and c.startswith("016")), None)
    if zid and same:
        return f"https://forecast.weather.gov/showsigwx.php?warnzone={zid}&warncounty=IDC{same[3:]}"
    office = (zone_map or {}).get(zid or "", {}).get("office")
    if office:
        return f"https://www.weather.gov/{office.lower()}/"
    return ALERTS_PAGE


def clip(text, n):
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def alerts(zone_map):
    feats = get("https://api.weather.gov/alerts/active?area=ID")["features"]
    out = {}
    unmapped = set()
    for f in feats:
        p = f["properties"]
        if p.get("status") != "Actual" or p.get("messageType") == "Cancel":
            continue
        end_s = p.get("ends") or p.get("expires")
        try:
            if end_s and dt.datetime.fromisoformat(end_s) < dt.datetime.now(dt.timezone.utc):
                continue  # already over: a short statement can expire between the NWS list and this build
        except ValueError:
            pass
        if not p.get("id") or not p.get("event"):  # a malformed alert is skipped, not allowed to fail every alert
            print("alert skipped (no id or event):", str(p.get("headline"))[:80])
            continue
        regions = {}  # region slug -> best share
        for zurl in p.get("affectedZones", []):
            z = zone_map.get(zurl.rsplit("/", 1)[-1])
            if not z:
                unmapped.add(zurl.rsplit("/", 1)[-1])
                continue
            for rname, share in z["shares"].items():
                if rname != "outside" and share >= MIN_SHARE_SHOW:
                    regions[slug(rname)] = max(regions.get(slug(rname), 0), share)
            prim = slug(z["primary"])  # a zone's primary region always counts toward the color
            if prim != "outside":
                regions[prim] = 1.0
        item = {"id": p["id"], "event": p["event"], "severity": p.get("severity"), "level": alert_level(p), "onset": p.get("onset") or p.get("effective"),
                "ends": p.get("ends") or p.get("expires"), "headline": p.get("headline"), "gist": clip((p.get("parameters") or {}).get("NWSheadline", [None])[0], 160) or None,
                "summary": clip(p.get("description"), 320) or None, "url": alert_url(p, zone_map), "_zones": len(p.get("affectedZones", []))}
        if not regions:
            # No Idaho region claims this alert (its zones are unmapped or outside the IDFG regions): keep it for the statewide card
            # instead of dropping it silently. Stored under "_unplaced"; build_conditions turns it into conditions["unplaced"]["weather"].
            out.setdefault("_unplaced", []).append({**item, "countsTowardLevel": False, "event": item["event"]})
        for rid, share in regions.items():
            out.setdefault(rid, []).append({**item, "countsTowardLevel": share >= MIN_SHARE_LEVEL})
    for rid, lst in out.items():  # the same event from two offices or several zone groups shows once: keep the one covering most zones
        best = {}
        for a in lst:
            key = (a["event"], (a.get("ends") or "")[:13])
            if key not in best or a.get("_zones", 0) > best[key].get("_zones", 0):
                best[key] = a
        for a in lst:  # if any copy counts toward the region color, the kept one does
            k = best[(a["event"], (a.get("ends") or "")[:13])]
            k["countsTowardLevel"] = k.get("countsTowardLevel", True) or a.get("countsTowardLevel", True)
        out[rid] = [a for a in lst if best[(a["event"], (a.get("ends") or "")[:13])] is a]
        for a in out[rid]:
            a.pop("_zones", None)
    if unmapped:
        print("alert zones not in zone_region.json:", sorted(unmapped))
    return out


WINTER = {"ski", "nordic", "backcountry", "snowmobile"}  # activities whose conditions depend on elevation: they need a verified point (see usable())
BRIEF_CONFIG = os.path.join(ROOT, "scripts", "brief", "brief_config.json")
BRIEF_DAYS = 7  # the Thursday Brief reaches Saturday and Sunday from a Wednesday or Thursday run


def brief_spots():
    """Spot ids the Thursday Brief reads (its winter ski-area lines), from scripts/brief/brief_config.json. Their grids keep a full week of days;
    every other grid keeps two (the site rows only use today and tomorrow), so the data file stays small. Empty when the config is unreadable."""
    try:
        cfg = json.load(open(BRIEF_CONFIG))
        return {pl["spot"] for se in cfg["seasons"].values() for pl in se.get("places", []) if pl.get("spot")}
    except Exception:
        return set()


def spot_days(raw, full):
    """Two full days for the site rows; for a Brief grid a week, with the long text kept for the first four days (the Brief reads forecast snow before the
    weekend from it on a Tuesday to Thursday run) and dropped after that (date, name, hi, lo, short, rain chance, wind)."""
    days = daily(raw)
    if not full:
        return days[:2]
    return days[:4] + [{k: v for k, v in d.items() if k not in ("detail", "nightDetail")} for d in days[4:BRIEF_DAYS]]


WEEK_ACTS = {"golf", "ski", "nordic", "backcountry"}    # activities whose spot rows show the 7-day forecast (their grids keep a week of days)
HOURLY_ACTS = {"golf"}  # activities whose spot rows show today's hourly forecast (one extra request per grid cell)
HOURLY_KEEP = 36        # hours kept (enough for today, or tomorrow once today is nearly over)
HOURLY_MAX_AGE_MIN = 55  # hourly rows are reused for less than this long, so a run every 30 minutes refetches them about every other run


def hourly_rows(periods, n=HOURLY_KEEP):
    """[local start 'YYYY-MM-DDTHH:MM', temperature F, wind mph, rain chance %] for the next n hours of an NWS hourly forecast.
    The start time is the grid point's own local time (the offset is dropped), so the page can pick today's hours without time zone math."""
    out = []
    for p in periods[:n]:
        w = re.findall(r"\d+", p.get("windSpeed") or "")
        out.append([(p.get("startTime") or "")[:16], p.get("temperature"), max(map(int, w)) if w else None, (p.get("probabilityOfPrecipitation") or {}).get("value")])
    return out


SNOW_ACTS = WEEK_ACTS - {"golf"}  # activities whose rows show forecast snow: one more request per grid cell, for the raw grid (snowfallAmount, snowLevel)
SNOW_MIN_HOURS = 12              # a local day with fewer forecast hours than this is left out (the last day of the grid is partial)
_UNIT_TO_IN = {"mm": 1 / 25.4, "cm": 1 / 2.54, "m": 39.3701, "in": 1.0}
_UNIT_TO_FT = {"m": 3.28084, "ft": 1.0}


def _iso_hours(duration):
    """Hours in an ISO 8601 duration such as PT6H or P1DT6H (0 when it has none)."""
    m = re.match(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?)?", duration or "")
    return int(m.group(1) or 0) * 24 + int(m.group(2) or 0) if m else 0


def snow_days(props, tz):
    """Per local day from a raw NWS grid: {date: {"snowIn": inches (0.1), "lvlLo": ft, "lvlHi": ft}}. Each interval (snowfall comes in 6-hour slots that do not line
    up with local days) is spread evenly over its hours, then summed per local day in the cell's own time zone (tz). A unit that is not known is skipped, never guessed,
    and a day with fewer than SNOW_MIN_HOURS forecast hours is dropped. Snow level is rounded to 100 ft."""
    out = {}

    def spread(layer, table):
        unit = ((layer or {}).get("uom") or "").split(":")[-1].lower()
        days = {}
        if unit not in table:
            return days
        for e in (layer or {}).get("values", []):
            v = e.get("value")
            start_s, _, dur = (e.get("validTime") or "").partition("/")
            h = _iso_hours(dur)
            if v is None or not h or not start_s:
                continue
            start = dt.datetime.fromisoformat(start_s.replace("Z", "+00:00")).astimezone(tz)
            for i in range(h):
                days.setdefault((start + dt.timedelta(hours=i)).date().isoformat(), []).append(v * table[unit] / h if table is _UNIT_TO_IN else v * table[unit])
        return days

    for date, vals in spread(props.get("snowfallAmount"), _UNIT_TO_IN).items():
        if len(vals) >= SNOW_MIN_HOURS:
            out.setdefault(date, {})["snowIn"] = round(sum(vals), 1)
    for date, vals in spread(props.get("snowLevel"), _UNIT_TO_FT).items():
        if len(vals) >= SNOW_MIN_HOURS:
            out.setdefault(date, {}).update({"lvlLo": int(round(min(vals) / 100.0)) * 100, "lvlHi": int(round(max(vals) / 100.0)) * 100})
    return out


SPOT_MAX_AGE_MIN = 120  # a cell fetched less than this long ago is reused, which keeps a run to a few requests; NWS updates grid forecasts about hourly


def spot_forecasts(stats=None):
    """Forecast at each winter spot's own coordinates (data/spot_coords.json from scripts/geocode_spots.py; manual file wins).
    NWS forecasts are per 2.5 km grid cell and follow the terrain, so a ski area gets its mountain forecast, not the valley town's.
    Spots in the same cell share one request; the lat/lon -> cell lookup is cached in data/grid_cache.json (cells never move)."""
    cpath = os.path.join(ROOT, "data", "spot_coords.json")
    if not os.path.exists(cpath):
        print("spot forecasts skipped: run scripts/geocode_spots.py first (data/spot_coords.json not found)")
        return {"bySpot": {}, "grids": {}}
    coords = json.load(open(cpath)).get("spots", {})
    mpath = os.path.join(ROOT, "data", "spot_coords_manual.json")
    coords.update(json.load(open(mpath)) if os.path.exists(mpath) else {})
    spots = []
    for f in ("spots.json", "spots_extra.json"):
        spots += json.load(open(os.path.join(ROOT, "data", f)))["spots"]
    def usable(sp):
        """Winter spots (ski, Nordic, backcountry, snowmobile) need a verified point or the forecast would be the valley's: manual coordinates, or a
        name match (precision "place") for a ski or Nordic area. Riding areas and backcountry zones have no single point (geocoders return a school
        or a skate park), so those need a manual coordinate. Every other activity takes any coordinate, even a town-level one: the forecast for
        Kuna beats the one for Boise."""
        c = coords.get(sp["id"]) or {}
        if c.get("lat") is None:
            return False
        if sp["activity"] in WINTER:
            return c.get("precision", "manual") == "manual" or (c.get("precision") == "place" and sp["activity"] in ("ski", "nordic"))
        return True
    spots = [sp for sp in spots if usable(sp)]
    prev = {}
    try:
        prev = json.load(open(PART)).get("spotForecast", {}).get("grids", {})
    except Exception:
        pass
    now_dt = dt.datetime.now(dt.timezone.utc)
    brief = brief_spots()
    gpath = os.path.join(ROOT, "data", "grid_cache.json")
    gcache = json.load(open(gpath)) if os.path.exists(gpath) else {}
    by_spot, grids, names = {}, {}, {}
    reused_cells = set()
    snow_ok, snow_fails, snow_tried = True, 0, set()  # raw-grid snow is switched off for the run after 3 failures in a row, like hourly
    hourly_ok, hourly_fails, hourly_tried = True, 0, set()  # hourly is switched off for the run after 3 failures in a row (a changed endpoint then costs 3 requests, not one per cell)
    for sp in spots:
        c = coords[sp["id"]]
        key = f"{c['lat']:.3f},{c['lon']:.3f}"
        gk = None
        try:
            if key not in gcache:
                m = get_retry(f"https://api.weather.gov/points/{c['lat']:.4f},{c['lon']:.4f}")["properties"]
                gcache[key] = {"office": m["gridId"], "x": m["gridX"], "y": m["gridY"], "forecast": m["forecast"]}
                time.sleep(0.7)
            g = gcache[key]
            gk = f"{g['office']}/{g['x']},{g['y']}"
            full = sp["id"] in brief or sp["activity"] in WEEK_ACTS
            hourly = sp["activity"] in HOURLY_ACTS and hourly_ok and gk not in hourly_tried  # a cell whose hourly request already failed this run is not refetched for the next course in it
            snow = sp["activity"] in SNOW_ACTS and snow_ok and gk not in snow_tried
            enough = lambda x: (not full or len(x.get("days", [])) >= BRIEF_DAYS) and (not hourly or bool(x.get("hourly"))) and (not snow or bool(x.get("snowChecked")))  # a Brief or golf spot needs the week (golf also the hourly rows), so a short cached or shared cell is refetched
            if gk not in grids and gk in prev and prev[gk].get("fetchedAt") and enough(prev[gk]) and (now_dt - dt.datetime.fromisoformat(prev[gk]["fetchedAt"])).total_seconds() < (HOURLY_MAX_AGE_MIN if hourly else SPOT_MAX_AGE_MIN) * 60:
                grids[gk] = {k: v for k, v in prev[gk].items() if k != "reused"}  # a cell still fresh enough to skip refetching is not "reused after a failure"
            if gk in grids and not enough(grids[gk]):
                del grids[gk]
            if gk not in grids:
                fc = get_retry(g["forecast"])["properties"]
                el = (fc.get("elevation") or {}).get("value")  # meters
                raw = fc["periods"]
                grids[gk] = {"office": g["office"], "elevationFt": round(el * 3.28084 / 10) * 10 if el is not None else None, "utcOffsetMin": int(dt.datetime.fromisoformat(raw[0]["startTime"]).utcoffset().total_seconds() // 60), "updated": fc.get("updateTime") or fc.get("generatedAt"), "fetchedAt": now_dt.isoformat(timespec="seconds"),
                             "periods": [{"name": p["name"], "temp": p["temperature"], "unit": p["temperatureUnit"], "short": p["shortForecast"],
                                          "precipChance": (p.get("probabilityOfPrecipitation") or {}).get("value")} for p in raw[:4]],
                             "days": spot_days(raw, full), "discussion": afd_url(g["office"])}  # site rows use today and tomorrow; the Brief's grids keep a week
                time.sleep(0.5)
            if snow and not grids[gk].get("snowChecked") and grids[gk].get("utcOffsetMin") is not None:
                snow_tried.add(gk)
                try:  # same cell, raw grid: snowfall (mm in 6-hour slots) and snow level. A failure only hides the snow amounts
                    tz = dt.timezone(dt.timedelta(minutes=grids[gk]["utcOffsetMin"]))
                    sd = snow_days(get_retry(f"https://api.weather.gov/gridpoints/{gk}")["properties"], tz)
                    for d in grids[gk]["days"]:
                        d.update(sd.get(d.get("date"), {}))
                    grids[gk]["snowChecked"] = True
                    snow_fails = 0
                    time.sleep(0.5)
                except Exception as e:
                    snow_fails += 1
                    snow_ok = snow_fails < 3
                    print(f"snow grid failed for {sp['id']}{'' if snow_ok else ' (3 in a row: snow skipped for the rest of this run)'}:", e)
            if hourly and not grids[gk].get("hourly"):
                hourly_tried.add(gk)
                try:  # same grid cell, /hourly: documented NWS sibling of the forecast URL. A failure only hides the hourly row
                    grids[gk]["hourly"] = hourly_rows(get_retry(g["forecast"].rstrip("/") + "/hourly")["properties"]["periods"])
                    hourly_fails = 0
                    time.sleep(0.5)
                except Exception as e:
                    hourly_fails += 1
                    hourly_ok = hourly_fails < 3
                    print(f"hourly forecast failed for {sp['id']}{'' if hourly_ok else ' (3 in a row: hourly skipped for the rest of this run)'}:", e)
            by_spot[sp["id"]] = gk
            names.setdefault(gk, []).append(sp["name"])
        except Exception as e:
            kept = reusable(prev.get(gk), None, now_dt) if gk and gk not in grids else None
            if kept:  # keep the last good forecast for this cell (marked, dropped after REUSE_MAX_H; the page drops days already past) instead of losing the spot
                grids[gk] = kept
                by_spot[sp["id"]] = gk
                names.setdefault(gk, []).append(sp["name"])
                reused_cells.add(gk)
                print("spot forecast failed, kept the previous one:", sp["id"], e)
            elif gk and gk in grids and grids[gk].get("reused"):  # another spot in an already-kept cell
                by_spot[sp["id"]] = gk
                names.setdefault(gk, []).append(sp["name"])
            else:
                print("spot forecast failed:", sp["id"], e)
    json.dump(gcache, open(gpath, "w"))
    for gk, g in sorted(grids.items()):  # elevation per cell is printed so a wrong coordinate (a valley point for a ski area) stands out
        print(f"  {gk}: {g['elevationFt']} ft  <- {', '.join(names[gk][:3])}{' ...' if len(names[gk]) > 3 else ''}")
    if stats is not None:
        stats["spot"] = len(reused_cells)
    return {"bySpot": by_spot, "grids": grids}


def main():
    points = json.load(open(os.path.join(ROOT, "data", "region_points.json")))["points"]
    zone_map = json.load(open(os.path.join(ROOT, "data", "zone_region.json")))["zones"]
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    stats = {}
    try:
        prev_part = json.load(open(PART)) if os.path.exists(PART) else {}
        with time_limit(NWS_LIMIT_S):  # whole NWS fetch; a full spot refresh (every 2 h) normally takes about 4 min, 6 on a slow day
            fc, al = forecasts(points, prev_part, stats), alerts(zone_map)
            part = {"source": "nws", "fetchedAt": now, "ok": True, "error": None, "forecast": fc, "alerts": al}
            try:
                part["spotForecast"] = spot_forecasts(stats)
            except Exception as e:  # mountain forecasts are an add-on: never fail the whole NWS fetch (alerts, town forecasts) because of them
                print("spot forecasts failed:", e)
    except (Exception, SourceTimeout) as e:
        part = json.load(open(PART)) if os.path.exists(PART) else {"source": "nws", "forecast": {}, "alerts": {}, "fetchedAt": None}
        part.update({"ok": False, "error": str(e)[:200]})
        print("FAILED, keeping previous data:", e)
    os.makedirs(os.path.dirname(PART), exist_ok=True)
    json.dump(part, open(PART, "w"), indent=1)
    print(f"NWS forecasts reused after a failed fetch: {stats.get('region', 0)} region points, {stats.get('spot', 0)} spot cells (dropped after {REUSE_MAX_H} h)")
    print("wrote", PART, "| regions with alerts:", {k: len(v) for k, v in part["alerts"].items()}, "| forecast regions:", list(part["forecast"]))


if __name__ == "__main__":
    main()
