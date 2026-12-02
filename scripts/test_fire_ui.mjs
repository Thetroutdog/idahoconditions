// Offline check of how the page code words a wildfire that is stale (no situation report for over 7 days), an old record, and a current fire.
//     node scripts/test_fire_ui.mjs     (run from the repo folder)
import assert from 'node:assert/strict';
import { register } from 'node:module';

// regionview.js imports JSON files the way Vite allows (no import attribute). Node needs `with { type: 'json' }`, so a tiny resolve hook adds it for this test only.
register('data:text/javascript,' + encodeURIComponent(`export async function resolve(spec, ctx, next) { const r = await next(spec, ctx); return r.url.endsWith('.json') ? { ...r, importAttributes: { type: 'json' } } : r; }`));
const { fireLine, fireFacts, fireOutdated } = await import('../src/lib/regionview.js');

const base = { name: 'Moose Mountain', acres: 5832, containmentPct: 90, county: 'Clearwater', cause: 'Natural', unit: 'IDNCF', discoveredAt: '2026-07-29T18:00:00+00:00',
  modifiedAt: '2026-12-02T18:37:21+00:00', reportAt: '2026-11-19T21:02:00+00:00' };
const stale = { ...base, status: 'stale', oldRecord: false }, fresh = { ...base, status: 'fresh', reportAt: '2026-12-01T21:00:00+00:00' };
const oldRec = { ...base, status: 'fresh', oldRecord: true, containmentPct: null, reportAt: undefined };

assert.equal(fireOutdated(stale), true); assert.equal(fireOutdated(oldRec), true); assert.equal(fireOutdated(fresh), false);
assert.match(fireLine(stale), /Moose Mountain fire \(possibly outdated\), 5,832 acres, 90% contained/);
assert.doesNotMatch(fireLine(fresh), /possibly/);
assert.match(fireLine(oldRec), /possibly an old record/);

const fs = fireFacts(stale);   // names the report date, never the inspector's modified date, and says it may be inactive
assert.match(fs, /no new situation report since Nov 19/); assert.match(fs, /may no longer be active/); assert.doesNotMatch(fs, /updated Dec 2/);
assert.match(fireFacts(fresh), /updated Dec 1/);
assert.doesNotMatch(fireFacts({ ...base, status: 'fresh', reportAt: undefined }), /Nov 19/);   // no ICS-209: the modified date is the clock
console.log('fire ui tests ok');
