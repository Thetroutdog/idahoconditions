// Local conditions: sources that belong to one region (or a few), shown as collapsed sections in a "Local conditions" slot.
// To add one: a fetcher that writes regions.<id>.local.<key>, a body component (mapped in components/LocalSection.astro), and one entry below.
// Shared fields every local source carries in conditions.json: title, verdict, tone ('green' | 'amber' | 'neutral'), summary, asOf, stale.
// Rules: a local source never changes the region's alert level; it dims when stale instead of erroring; order is fixed (below), not by severity.
import { conditions } from './conditions.js';

export const LOCAL_SOURCES = [
  {
    key: 'r2r',
    order: 10,
    regions: ['southwest'],
    activities: ['hike', 'mtb'], // activity pages that show it (open by default there)
    linkLabel: 'Ridge to Rivers trails',
    staleLabel: 'last trail report',
  },
];

// "6:12 AM" for today (in the region's time zone), "Nov 20" for an older day.
export function asOfLabel(iso, tz) {
  if (!iso) return '';
  const d = new Date(iso);
  const day = (x) => x.toLocaleDateString('en-US', { timeZone: tz });
  return day(d) === day(new Date())
    ? d.toLocaleTimeString('en-US', { timeZone: tz, hour: 'numeric', minute: '2-digit' })
    : d.toLocaleDateString('en-US', { timeZone: tz, month: 'short', day: 'numeric' });
}

// R2R wording: "feed as of Nov 29", plus "Nov 30 written report is newer" when the latest written report's day (item.reportDate, YYYY-MM-DD, Boise) is after the feed's day.
export function feedLabel(item, tz) {
  const when = asOfLabel(item.asOf, tz);
  let newer = null;
  if (item.asOf && item.reportDate) {
    const feedDay = new Date(item.asOf).toLocaleDateString('en-CA', { timeZone: tz });
    if (item.reportDate > feedDay) newer = `${new Date(`${item.reportDate}T12:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })} written report is newer`;
  }
  return { when, newer };
}

// The local sections for a region (and, on an activity page, only those tagged for that activity), in fixed order.
export function localFor(regionId, activity = null) {
  const r = conditions.regions[regionId];
  const tz = r?.tz;
  return LOCAL_SOURCES.filter((s) => s.regions.includes(regionId) && (!activity || s.activities.includes(activity)))
    .sort((a, b) => a.order - b.order)
    .map((s) => ({ ...s, item: r?.local?.[s.key], tz, domId: `local-${s.key}` }))
    .filter((s) => s.item && s.item.verdict)
    .map((s) => {
      const stale = !!s.item.stale;
      const when = asOfLabel(s.item.asOf, tz);
      const feed = s.key === 'r2r'; // the Ridge to Rivers date is the trail-feed date, not the written report's
      const fl = feed ? feedLabel(s.item, tz) : null;
      const tail = fl?.newer ? ` · ${fl.newer}` : '';
      return { ...s, chip: { label: stale ? 'Not current' : s.item.verdict, tone: stale ? 'gray' : s.item.tone || 'neutral' },
        glance: stale ? (feed ? `feed as of ${when}${tail}` : `${s.staleLabel ?? 'last report'} ${when}`) : s.item.asOf ? `${feed ? 'feed as of' : 'as of'} ${when}${tail}` : '' };
    });
}
