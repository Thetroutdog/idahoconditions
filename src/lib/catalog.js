// Spot catalog (data/spots.json, from Grok) plus season rules from docs/Idaho_Conditions_Build_Spec §4.
import fs from 'node:fs';
import path from 'node:path';
import { conditions, fmtTime } from './conditions.js';
import { chipsFor, outlook, forecastLine } from './chips.js';

const readJson = (f, fallback) => { try { return JSON.parse(fs.readFileSync(path.resolve(process.cwd(), 'data', f), 'utf8')); } catch { return fallback; } };
const cat = readJson('spots.json');
// data/spots_extra.json holds additions (golf, road biking, ...) in the same shape as spots.json, so Grok's seed file stays untouched.
const extra = readJson('spots_extra.json', { spots: [] });
// data/spot_links.json holds link edits per spot id: {"links": [...]} replaces, {"add": [...]} appends, {"remove": ["url fragment"]} drops.
const linkEdits = readJson('spot_links.json', {});
export const regions = cat.regions;                         // [{id, code, name, office}]
export const regionById = Object.fromEntries(regions.map((r) => [r.id, r]));
// Sites we never link to, whatever the catalog or link edits say (removed on purpose: the resort's own links are enough).
const BLOCKED_LINK_HOSTS = ['skiidaho.us'];
const applyLinks = (sp) => {
  const e = linkEdits[sp.id];
  let l = e?.links ? [...e.links] : [...sp.sources];
  if (e?.remove) l = l.filter((x) => !e.remove.some((f) => x.url.includes(f)));
  if (e?.add) l = [...l, ...e.add];
  l = l.filter((x) => !BLOCKED_LINK_HOSTS.some((h) => x.url.includes(h)));
  return { ...sp, sources: l };
};
export const spots = [...cat.spots, ...(extra.spots ?? [])].filter((s) => s.activity !== 'backpacking').map(applyLinks); // backpacking stays in the data, not the UI

// Fixed order for the landing "Browse by activity" row.
export const ACTIVITY_ORDER = ['ski', 'nordic', 'backcountry', 'snowmobile', 'whitewater', 'fishing', 'hike', 'mtb', 'road-biking', 'moto-bdr', 'hot-springs', 'climbing', 'paddle', 'golf'];
// Order used to sort tiles inside a season band on region hubs.
const HUB_ORDER = ['ski', 'nordic', 'backcountry', 'snowmobile', 'hot-springs', 'fishing', 'hike', 'mtb', 'road-biking', 'moto-bdr', 'whitewater', 'climbing', 'paddle', 'golf'];
const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i);
const IN_SEASON = {
  ski: [12, 1, 2, 3], nordic: [12, 1, 2, 3], backcountry: [12, 1, 2, 3, 4], snowmobile: [12, 1, 2, 3],
  'hot-springs': range(1, 12), fishing: range(1, 12),
  hike: range(4, 10), mtb: range(4, 10), 'road-biking': range(4, 10), golf: range(3, 11), 'moto-bdr': range(4, 10), whitewater: [4, 5, 6, 7], climbing: range(4, 10), paddle: range(5, 10),
};
const PRESEASON_NOV = ['ski', 'nordic', 'backcountry', 'snowmobile']; // November stays in the winter band

const byId = Object.fromEntries([...cat.activities, { id: 'road-biking', name: 'Road biking', catalog: 'Road Biking' }, { id: 'golf', name: 'Golf', catalog: 'Golf' }].map((a) => [a.id, a]));
export const activities = ACTIVITY_ORDER.map((id) => ({ ...byId[id], slug: id }));
export const activityBySlug = Object.fromEntries(activities.map((a) => [a.id, a]));
export const regionSlugs = regions.map((r) => r.id);
export const activitySlugs = ACTIVITY_ORDER;

const BOISE_NOW = new Date();
export const month = Number(BOISE_NOW.toLocaleString('en-US', { timeZone: 'America/Boise', month: 'numeric' }));
export const monthName = BOISE_NOW.toLocaleString('en-US', { timeZone: 'America/Boise', month: 'long' });

// ---- Ski area status: data/ski_status.json is hand-edited from the weekly scan (notes folder ski-status.md). One entry per ski spot id. ----
const skiFile = readJson('ski_status.json', { asOf: null, spots: {} });
const SKI_STALE_DAYS = 9; // an older entry shows "Check the area" instead of a stale status
const isoDay = (iso) => Math.floor(Date.parse(`${iso}T00:00:00Z`) / 86400000);
const todayIso = BOISE_NOW.toLocaleDateString('en-CA', { timeZone: 'America/Boise' });
const shortDay = (iso) => new Date(`${iso}T12:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
export function skiStatusOf(spot) {
  const e = spot.activity === 'ski' ? skiFile.spots?.[spot.id] : null;
  if (!e) return null;
  const old = !e.checkedAt || todayIso !== e.checkedAt && isoDay(todayIso) - isoDay(e.checkedAt) > SKI_STALE_DAYS;
  const asOf = e.checkedAt ? `as of ${shortDay(e.checkedAt)}` : '';
  if (old || e.status === 'unknown') return { kind: 'unknown', text: 'Check the area', cls: 'muted', detail: '', url: e.url, asOf };
  const opens = e.opening ? (/^open/i.test(e.opening) ? e.opening : `Opens ${e.opening}`) : '';
  const m = {
    open: { text: e.label || 'Open', cls: '' }, limited: { text: e.label || 'Limited', cls: 'amber' }, weekends: { text: e.label || 'Open weekends', cls: 'amber' },
    closed: { text: opens || 'Not open yet', cls: 'muted' },
  }[e.status];
  if (!m) return { kind: 'unknown', text: 'Check the area', cls: 'muted', detail: '', url: e.url, asOf };
  return { kind: e.status, ...m, detail: e.detail || '', url: e.url, asOf };
}
// "2 open, 2 limited, 2 open weekends, 13 not open yet or unchecked · as of Nov 30" for a list of ski spots (null when there is no status data).
export function skiCounts(list) {
  const sts = list.map(skiStatusOf);
  if (!list.length || sts.some((x) => !x)) return null;
  const n = (k) => sts.filter((x) => x.kind === k).length;
  const rest = sts.filter((x) => x.kind === 'closed' || x.kind === 'unknown').length;
  const bits = [[n('open'), 'open'], [n('limited'), 'limited'], [n('weekends'), 'open weekends'], [rest, 'not open yet or unchecked']].filter(([c]) => c > 0).map(([c, w]) => `${c} ${w}`);
  return `${bits.join(', ')}${skiFile.asOf ? ` · as of ${shortDay(skiFile.asOf)}` : ''}`;
}
export const seasonTag = (slug, list) => (slug === 'ski' && skiCounts(list)) || seasonLabel[seasonState(slug)].toLowerCase();

// Trail activities are not shut for the winter (low trails and the Boise foothills stay usable), so their out-of-season label reads "Low season", not "Off season".
const lowWord = (slug) => (slug === 'hike' || slug === 'mtb' ? 'Low season' : 'Off season');
// 'in' | 'pre' | 'low'
export function seasonState(slug, m = month) {
  if (IN_SEASON[slug]?.includes(m)) return 'in';
  if (m === 11 && PRESEASON_NOV.includes(slug)) return 'pre';
  return 'low';
}
export const seasonLabel = { in: 'In season', pre: 'Preseason', low: 'Low season' };

export const spotsIn = (region, activity) => spots.filter((s) => s.region === region && (!activity || s.activity === activity));
export const spotsFor = (activity) => spots.filter((s) => s.activity === activity);
export function activityCounts(region) {
  const c = {};
  for (const s of spotsIn(region)) c[s.activity] = (c[s.activity] ?? 0) + 1;
  return c;
}
// Activities in a region, sorted per spec: season band first (in/pre, then low), then the hub order. Zero-spot activities omitted.
export function hubActivities(region) {
  const c = activityCounts(region);
  const list = HUB_ORDER.filter((a) => c[a]).map((a) => ({ ...activityBySlug[a], slug: a, count: c[a], state: seasonState(a) }));
  return [...list.filter((a) => a.state !== 'low'), ...list.filter((a) => a.state === 'low')];
}

// ---- Optional spot -> data source links (data/spot_sources.json). Only entries with confirmed:true are used. ----
// data/peaks.json: backcountry peaks. Their snow figures come from nearby SNOTEL stations (conditions.regions[r].peaks[spot id]), never from the peak itself.
const peakFacts = Object.fromEntries((readJson('peaks.json', { peaks: [] }).peaks ?? []).map((p) => [p.id, p]));
const nf = (n) => n.toLocaleString('en-US');
const PEAK_MAX_MI = 10; // a station farther than this from the peak says little about it (another range, another valley): the peak line shows none instead
function peakView(spot, fl, o) {
  const pk = peakFacts[spot.id];
  const all = conditions.regions[spot.region]?.peaks?.[spot.id] ?? [];
  const sts = all.filter((s) => s.distanceMi != null && s.distanceMi <= PEAK_MAX_MI);
  if (!pk) return null;
  const parts = sts.map((s) => {
    const gap = s.feetBelowSummit, rel = gap >= 0 ? `${nf(gap)} ft below summit` : `${nf(-gap)} ft above summit`;
    const where = `Nearby station: ${s.name} SNOTEL, ${s.distanceMi} mi ${s.bearing}, ${rel}`;
    const d = s.depth;
    if (!d || d.value === null || d.status === 'missing') return `${where}. No current reading.`;
    return `${where}: ${d.value} in snow depth${d.status === 'stale' ? ' (reading delayed)' : ''}${s.typicalDepth?.value != null ? `; typical for today at this station is ${s.typicalDepth.value} in` : ''}.`;
  });
  const first = sts[0]?.depth;
  const metric = first && first.value !== null && first.status !== 'missing'
    ? { text: `${first.value} ${first.unit}`, trend: `${sts[0].name}, ${sts[0].distanceMi} mi ${sts[0].bearing}`, observedAt: first.observedAt, stale: first.status === 'stale' } : null;
  let tail = '';
  if (o?.elev) { const gap = pk.elevationFt - o.elev; tail = ` The NWS forecast is for a point at about ${nf(o.elev)} ft${gap > 300 ? `, ${nf(gap)} ft below the summit` : ''}, not the summit.`; }
  const road = pk.highway ? ` Highway conditions: see Idaho 511 (${pk.highway}).` : '';
  const text = `${parts.join(' ')}${parts.length ? ' This is not a reading on the peak.' : all.length ? `No SNOTEL station within ${PEAK_MAX_MI} mi of this peak.` : 'No nearby station reading yet.'}${o?.mountain && fl ? ` ${fl}` : ''}${tail}${road}${pk.avalancheNote ? ` ${pk.avalancheNote}` : ''}`; // a region-level forecast point (valley town) is never shown for a peak: only the forecast at the peak's own coordinates
  return { metric, text, pill: { text: parts.length ? 'Nearby station' : 'Forecast only', cls: 'muted' } };
}

// data/snow_areas.json: ski and Nordic areas. Snow figures come from nearby SNOTEL stations (conditions.regions[r].areaStations[spot id]), never from the resort or trail system.
const areaFacts = Object.fromEntries((readJson('snow_areas.json', { areas: [] }).areas ?? []).map((a) => [a.id, a]));
const AREA_WORDS = {
  ski: { who: 'resort data', ref: 'mid-mountain', near: 'of mid-mountain', where: 'at the resort', tail: "Lifts, trails and opening dates: see the resort's own page." },
  nordic: { who: 'trail data', ref: 'this trail area', near: 'of this trail area', where: 'on the trails', tail: 'Grooming and trail status: see the trail system\'s own page.' },
};
function areaView(spot, fl, o) {
  const a = areaFacts[spot.id], w = AREA_WORDS[spot.activity];
  if (!a || !w) return null;
  const sts = conditions.regions[spot.region]?.areaStations?.[spot.id] ?? [];
  const about = spot.activity === 'ski' ? '' : 'about ';
  const parts = sts.map((s, i) => {
    const g = s.feetVsMid, r10 = (n) => nf(Math.round(n / 10) * 10);
    const rel = Math.abs(g) < 100 ? `about the same elevation as ${w.ref}` : g > 0 ? `${about}${r10(g)} ft above ${w.ref}` : `${about}${r10(-g)} ft below ${w.ref}`;
    const where = `${s.name} SNOTEL station, ${s.distanceMi} mi ${s.bearing} ${w.near}, ${rel}`;
    const d = s.depth;
    if (!d || d.value === null || d.status === 'missing') return `${where}: no current reading.`;
    const ch = s.depthChange24h;
    const chg = i === 0 && ch && ch.value !== null && ch.status !== 'missing' && !ch.suspect && !ch.noise && ch.value !== 0 ? `, ${ch.value > 0 ? '+' : '\u2212'}${Math.abs(ch.value)} in over 24 h` : '';
    return `${where}: ${d.value} in snow depth${chg}${d.status === 'stale' ? ' (reading delayed)' : ''}${s.typicalDepth?.value != null ? `; typical for today is ${s.typicalDepth.value} in` : ''}.`;
  });
  const first = sts[0]?.depth;
  const metric = first && first.value !== null && first.status !== 'missing'
    ? { text: `${first.value} ${first.unit}`, trend: `${sts[0].name}, ${sts[0].distanceMi} mi ${sts[0].bearing}`, observedAt: first.observedAt, stale: first.status === 'stale' } : null;
  const snow = parts.length ? `Nearby station, not ${w.who}. ${parts.join(' ')} It is not a reading ${w.where}, and snow can differ a lot with distance and elevation.` : 'No SNOTEL station close enough to represent this area.';
  let tail = '';
  if (o?.elev) { const gap = a.midFt - o.elev; tail = ` The NWS forecast is for a point at about ${nf(o.elev)} ft${Math.abs(gap) > 300 ? `, ${nf(Math.abs(gap))} ft ${gap > 0 ? 'below' : 'above'} ${w.ref}` : `, near ${w.ref}`}.`; }
  const text = `${snow}${o?.mountain && fl ? ` ${fl}` : ''}${tail} ${w.tail}`;
  return { metric, text, pill: { text: parts.length ? 'Nearby station' : 'Forecast only', cls: 'muted' } };
}

let sources = {};
try { sources = JSON.parse(fs.readFileSync(path.resolve(process.cwd(), 'data', 'spot_sources.json'), 'utf8')); } catch { /* optional */ }

export function readingFor(spot) {
  const src = sources[spot.id];
  if (!src || src.confirmed !== true) return null;
  const reg = conditions.regions[spot.region];
  if (src.usgs || src.noaa) {
    const gid = src.usgs ? `USGS-${src.usgs}` : `NOAA-${src.noaa.toUpperCase()}`;
    // The gauge may sit in a neighbouring region (e.g. Salmon at White Bird is a Clearwater gauge used by Main Salmon runs).
    const g = reg?.rivers.find((x) => x.id === gid) ?? Object.values(conditions.regions).flatMap((r) => r.rivers ?? []).find((x) => x.id === gid);
    if (g && g.flow && g.flow.status !== 'missing' && g.flow.value !== null) return { kind: 'flow', reading: g.flow, trend: g.trend, temp: g.waterTemp, label: src.usgs ? `${src.gauge || 'USGS'} (USGS ${src.usgs})` : `${src.gauge} (NOAA ${src.noaa.toUpperCase()})`, src };
  }
  if (src.snotel) {
    const s = reg?.snow.find((x) => x.id.startsWith(`${src.snotel}:`));
    if (s && s.depth && s.depth.status !== 'missing' && s.depth.value !== null) return { kind: 'depth', reading: s.depth, trend: null, label: `SNOTEL ${s.name}` };
  }
  return null;
}

// Flow word from a cited AW range (data/spot_sources.json). bands = [[upper cfs, label], ...] with null as the open top;
// range = [min, max]. Below the first bound reads "Below AW range". No range on file -> no word (never guessed).
export function flowWord(src, cfs) {
  if (!src || typeof cfs !== 'number') return null;
  if (src.bands) { for (const [hi, label] of src.bands) if (hi === null || cfs < hi) return label; }
  if (src.range) return cfs < src.range[0] ? 'Below AW range' : cfs > src.range[1] ? 'Above AW range' : 'In AW range';
  return null;
}

// ---- Forecast block for spot rows (golf): today's hourly rows, a 7-day strip and a link to the NWS point forecast. All of it is the NWS forecast for the course's own point. ----
const FX_ACTS = new Set(['golf', 'ski', 'nordic', 'backcountry']);
const WINTER_FX = new Set(['ski', 'nordic', 'backcountry']); // 7-day strip only (no hourly), precipitation instead of rain, wording about a mountain point
const spotPoints = (() => { const a = readJson('spot_coords.json', { spots: {} }).spots ?? {}; return { ...a, ...readJson('spot_coords_manual.json', {}) }; })();
const wkday = new Intl.DateTimeFormat('en-US', { weekday: 'short', timeZone: 'UTC' }), mday = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
const dayOf = (iso) => new Date(`${iso}T12:00:00Z`);
const mphOf = (t) => { const n = String(t ?? '').match(/\d+/g); return n ? Math.max(...n.map(Number)) : null; };
const hourLabel = (h) => `${h % 12 || 12}${h < 12 ? 'a' : 'p'}`;
function localNow(tz) {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: tz, hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit' }).formatToParts(new Date()).map((x) => [x.type, x.value]));
  const d = new Date(Date.UTC(+p.year, +p.month - 1, +p.day + 1));
  return { date: `${p.year}-${p.month}-${p.day}`, hour: +p.hour % 24, tomorrow: d.toISOString().slice(0, 10) };
}
function forecastBlock(spot, tzArg) {
  const tz = conditions.regions[spot.region]?.tz ?? tzArg ?? 'America/Boise'; // always the region's own zone: some callers pass none, and the build server runs on UTC
  const gk = conditions.spotForecast?.bySpot?.[spot.id], g = gk && conditions.spotForecast.grids?.[gk];
  const pt = spotPoints[spot.id];
  if (!g || !pt || pt.lat == null) return null;
  const now = localNow(tz);
  const days = (g.days ?? []).filter((d) => !d.date || d.date >= now.date).slice(0, 7);
  if (!days.length) return null;
  // today's hourly rows: the rest of today (8 am to 8 pm); once fewer than 3 are left, tomorrow's 7 am to 8 pm
  const rows = (g.hourly ?? []).map(([t, temp, wind, pop]) => ({ date: t.slice(0, 10), h: +t.slice(11, 13), temp, wind, pop }));
  let pick = rows.filter((r) => r.date === now.date && r.h >= Math.max(now.hour, 7) && r.h <= 20), which = 'Today';
  if (pick.length < 3) { const tm = rows.filter((r) => r.date === now.tomorrow && r.h >= 7 && r.h <= 20); if (tm.length >= 3) { pick = tm; which = 'Tomorrow'; } else if (!pick.length) { pick = []; } } // no hourly rows at all (fetch failed or not run yet): keep "Today" with the text only
  const first = days[0];
  const snowWord = (n) => (n == null ? null : n === 0 ? '' : n < 0.5 ? 'Trace' : `${n >= 10 ? Math.round(n) : n.toFixed(1).replace(/\.0$/, '')} in`); // the raw grid steps in 0.1 in: under half an inch reads as a trace
  const week = days.map((d, i) => { const dt = d.date ? dayOf(d.date) : null; return { name: i === 0 && d.date === now.date ? 'Today' : dt ? `${wkday.format(dt)} ${dt.getUTCDate()}` : d.name, hi: d.hi, lo: d.lo, short: d.short, rain: d.precipChance, wind: mphOf(d.wind), snow: d.snowIn ?? null, snowText: snowWord(d.snowIn ?? null), weekend: dt ? [0, 6].includes(dt.getUTCDay()) : false }; });
  const hasSnow = WINTER_FX.has(spot.activity) && week.some((d) => d.snow != null); // cells the raw grid could not be read for keep the precipitation bar
  const lvlLo = days.map((d) => d.lvlLo).filter((v) => v != null), lvlHi = days.map((d) => d.lvlHi).filter((v) => v != null);
  const winter = WINTER_FX.has(spot.activity);
  const labels = [];
  const best = (key, cmp, text) => { const v = week.filter((d) => d[key] != null); if (v.length < 4) return; const m = v.reduce((a, b) => (cmp(b[key], a[key]) ? b : a)); if (v.some((d) => d[key] !== m[key])) labels.push(text(m)); };
  if (winter && hasSnow) {
    const top = week.filter((d) => d.snow != null && d.snow >= 0.5).reduce((a, b) => (a && a.snow >= b.snow ? a : b), null);
    if (top) labels.push(`Most snow: ${top.name.split(' ')[0]}, ${snowWord(top.snow)}`);
    const tot = Math.round(week.reduce((n, d) => n + (d.snow ?? 0), 0) * 10) / 10;
    if (tot >= 0.5) labels.push(`Week total: ${snowWord(tot)}`);
  } else if (winter) best('rain', (a, b) => a > b, (d) => `Most precipitation: ${d.name.split(' ')[0]}, ${d.rain}%`);
  else {
    best('rain', (a, b) => a < b, (d) => `Driest: ${d.name.split(' ')[0]}, ${d.rain}%`);
    best('hi', (a, b) => a > b, (d) => `Warmest: ${d.name.split(' ')[0]}, ${d.hi}°`);
  }
  best('wind', (a, b) => a > b, (d) => `Windiest: ${d.name.split(' ')[0]}, ${d.wind} mph`);
  const last = week.length ? days[days.length - 1].date : null;
  return {
    winter, hasSnow, snowLevel: hasSnow && lvlLo.length ? { lo: Math.min(...lvlLo), hi: Math.max(...lvlHi) } : null, todaySnow: hasSnow && week[0].name === 'Today' && (week[0].snow ?? 0) > 0,
    reusedAt: g.reused && g.fetchedAt ? fmtTime(g.fetchedAt, tz) : null,
    atFt: winter && typeof g.elevationFt === 'number' ? Math.round(g.elevationFt / 10) * 10 : null,
    which, hours: winter ? [] : pick.map((r) => ({ label: hourLabel(r.h), temp: r.temp, wind: r.wind, pop: r.pop })), hoursAt: !winter && pick.length && g.fetchedAt ? fmtTime(g.fetchedAt, tz) : null,
    todayText: winter ? [] : first.date === now.date || !first.date ? [first.detail, first.hi != null && first.nightDetail ? `Tonight: ${first.nightDetail}` : null].filter(Boolean) : [],
    week, labels, reaches: last ? `${wkday.format(dayOf(last))} ${mday.format(dayOf(last))}` : null,
    nws: `https://forecast.weather.gov/MapClick.php?lat=${pt.lat.toFixed(4)}&lon=${pt.lon.toFixed(4)}`,
  };
}

// ---- Templated verdicts: only readings, catalog facts and the calendar. No thresholds are guessed. ----
export function spotView(spot, tz) {
  const state = seasonState(spot.activity);
  const rd = readingFor(spot);
  const o = outlook(spot);
  // A forecast taken at the spot's own point (a verified place, not a town) is labeled with the spot, not its town: "Scotchman Peak (about 6,340 ft)", not "Clark Fork (about 6,340 ft)".
  if (o && o.elev && !o.mountain && spotPoints[spot.id] && spotPoints[spot.id].precision !== 'town' && conditions.spotForecast?.bySpot?.[spot.id]) o.town = spot.name.replace(/\s*\(.*?\)/g, '').trim();
  const fl = forecastLine(o, true); // full written forecast for every activity
  let pill = { text: 'Check site', cls: 'muted' }, metric = null, verdict;
  if (rd) {
    const stale = rd.reading.status === 'stale';
    pill = stale ? { text: 'Reading delayed', cls: 'amber' } : { text: 'Live reading', cls: 'muted' };
    metric = { text: `${rd.reading.value} ${rd.reading.unit}`, trend: rd.trend && rd.trend !== 'unknown' ? rd.trend[0].toUpperCase() + rd.trend.slice(1) : '', observedAt: rd.reading.observedAt, label: rd.label, stale };
    const word = rd.kind === 'flow' && !stale ? flowWord(rd.src, rd.reading.value) : null;
    const tail = state === 'low' ? ` ${lowWord(spot.activity)} in ${monthName}.` : '';
    verdict = `${word ? `${word}. ` : ''}${rd.label}: ${metric.text}${metric.trend ? `, ${metric.trend.toLowerCase()}` : ''}.${rd.temp && rd.temp.status === 'fresh' && rd.temp.value !== null ? ` Water ${Math.round(rd.temp.value)}°F.` : ''}${tail}${rd.src?.note ? ` ${rd.src.note}` : ''}${word && rd.src?.rangeSource ? ` Range: ${rd.src.rangeSource}.` : ''}`;
    if (word) pill = { text: word, cls: /Below|Above/.test(word) ? 'amber' : 'muted' };
    if (spot.activity !== 'whitewater' && fl) verdict = `${verdict} ${fl}`; // whitewater shows the gauge only; fishing and paddling add the forecast to flow and water temperature
  } else if (state === 'low') {
    pill = { text: lowWord(spot.activity), cls: 'muted' };
    verdict = fl ?? `${lowWord(spot.activity)} in ${monthName}. Check the linked sources before planning.`;
  } else if (state === 'pre') {
    pill = { text: 'Preseason', cls: 'muted' };
    verdict = fl ?? (spot.activity === 'backcountry' ? 'Check the linked sources for additional information.' : 'Preseason. Check the linked sources for opening dates.');
  } else {
    if (fl) { pill = { text: 'Forecast only', cls: 'muted' }; verdict = fl; }
    else verdict = 'No live reading connected yet. Check the linked sources.';
  }
  if (spot.peak) {
    const pv = peakView(spot, fl, o);
    if (pv) { metric = pv.metric; verdict = pv.text; pill = pv.pill; }
  }
  if (spot.activity === 'ski' || spot.activity === 'nordic') {
    const sv = areaView(spot, fl, o);
    if (sv) { metric = sv.metric; verdict = sv.text; pill = sv.pill; }
  }
  const aw = sources[spot.id]?.confirmed === true && sources[spot.id].aw;
  const links = aw && !spot.sources.some((l) => l.url === aw) ? [...spot.sources, { label: 'AW river page', url: aw }] : spot.sources;
  if (!rd && sources[spot.id]?.confirmed === true && sources[spot.id].note && state !== 'low') verdict = `${verdict} ${sources[spot.id].note}`;
  // Golf lists many courses per town, so the full forecast sits behind a "Full forecast" toggle under a one-line summary.
  let more = null;
  let fx = null;
  if (FX_ACTS.has(spot.activity)) fx = forecastBlock(spot, tz);
  if (spot.activity === 'golf' && fl) { more = fx ? null : fl; verdict = forecastLine(o, false); } // with the forecast block, "Today's forecast" replaces the old "Full forecast" toggle
  const areaStatus = skiStatusOf(spot);
  if (areaStatus?.detail) verdict = `${areaStatus.detail} ${verdict}`;
  return { ...spot, sources: links, pill, metric, verdict, more, fx, areaStatus, chips: chipsFor(spot, state, rd) };
}

const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
export function seasonClause(slug) {
  const s = seasonState(slug);
  return s === 'low' ? `${lowWord(slug)} in ${monthName}.` : s === 'pre' ? `Preseason in ${monthName}.` : 'In season.';
}
export function rollup(list, slug, extra = '') {
  const live = list.filter((s) => readingFor(s)).length;
  const sk = slug === 'ski' ? skiCounts(list) : null; // ski: real per-area status instead of the month rule
  return `${plural(list.length, 'spot')}${extra}. ${sk ?? seasonClause(slug)}${live ? ` ${live} with a live reading.` : ''}`;
}
export function tileSummary(slug, count) {
  const s = seasonState(slug);
  if (slug === 'ski' && skiFile.asOf && s !== 'low') return `Status by area, as of ${shortDay(skiFile.asOf)}. Open the list for each area.`;
  return s === 'low' ? `${lowWord(slug)} in ${monthName}. Spots and links are still here.` : s === 'pre' ? 'Preseason. Opening dates come from each area.' : 'In season. Open the list for sources and links.';
}

const TITLES = { ski: 'ski areas', nordic: 'Nordic skiing', backcountry: 'backcountry skiing', snowmobile: 'snowmobiling', whitewater: 'whitewater', fishing: 'fishing', hike: 'hiking', mtb: 'mountain biking', 'road-biking': 'road biking', golf: 'golf', 'moto-bdr': 'moto and BDR riding', 'hot-springs': 'hot springs', climbing: 'climbing', paddle: 'paddling' };
export const activityTitle = (slug) => TITLES[slug] ?? slug;
export const spotNoun = (slug) => (slug === 'ski' ? 'areas' : 'spots');
