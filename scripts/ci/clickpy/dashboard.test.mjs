// Browser regression against an isolated production build of the pinned page.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { chromium } from 'playwright-core';
import {
  feed, prepare, compact, rebuild, switchTable, rank, census, startApp,
  rankingEvidence, bindSibling, addCountry,
} from './dashboard-db.mjs';
import { open, retained } from './dashboard-read.mjs';

const output = '/work/result';
mkdirSync(output, { recursive: true });
const record = { engine: null, visits: [], requests: [], errors: [] };
const split = { bdist_wheel: [7, 3], sdist: [3, 7] };
const late = { bdist_wheel: [7, 3], sdist: [4, 7] };
const pure = { bdist_wheel: [10, 0], sdist: [0, 10] };
function exact(view, expected, total) {
  assert.deepEqual(view.tooltip, expected, view.phase);
  assert.equal(view.total, total, view.phase + ' summary');
  assert.deepEqual(view.data, expected, view.phase + ' SQL');
}

let app, browser;
try {
  record.engine = await prepare();
  app = await startApp(record);
  browser = await chromium.launch({ headless: true });
  record.chromium = browser.version();
  const newPage = async () => {
    const context = await browser.newContext({ viewport: { width: 1920, height: 1024 }, timezoneId: 'UTC' });
    return context.newPage();
  };
  const page = await newPage();
  const visit = (tab, phase, project = 'mixed', options = {}) =>
    open(tab, record, output, phase, project, options);
  const fresh = async (phase, project, options) => {
    const tab = await newPage();
    try {
      return await visit(tab, phase, project, options);
    } finally {
      await tab.context().close();
    }
  };

  await feed('first');
  record.before = await census();
  exact(await visit(page, 'initial'), split, 20);
  record.compacted = await compact();
  exact(await retained(page, record, output, 'unrefreshed-original'), split, 20);
  const broken = await visit(page, 'reloaded-original', 'mixed', { reload: true });
  assert.notDeepEqual(broken.data, split);
  assert.deepEqual(broken.tooltip, broken.data);
  assert.equal(broken.total, 20);
  exact(await fresh('fresh-original'), broken.data, 20);
  exact(await fresh('legitimate-extreme', 'pure'), pure, 20);
  exact(await fresh('country-route', 'mixed', { country: 'IN' }), split, 20);
  record.stage = await rebuild();
  exact(await visit(page, 'staged-only', 'mixed', { reload: true }), broken.data, 20);
  await switchTable();
  exact(await retained(page, record, output, 'unrefreshed-after-switch'), broken.data, 20);
  exact(await visit(page, 'reloaded-rebuilt', 'mixed', { reload: true }), split, 20);
  exact(await fresh('fresh-rebuilt'), split, 20);
  await feed('late');
  record.updated = await compact();
  exact(await visit(page, 'reloaded-late', 'mixed', { reload: true }), late, 21);
  exact(await fresh('fresh-late'), late, 21);
  exact(await fresh('preserved-extreme', 'pure'), pure, 20);

  const edges = await fresh('endpoints', 'bounds');
  exact(edges, { bdist_wheel: [9, 3], sdist: [3, 7] }, 25);
  record.rank = await rank();
  record.rank.first = await rankingEvidence();
  const before = await fresh('membership-before', 'ranking', { labelsOnly: true });
  record.rank.after = await compact();
  record.rank.second = await rankingEvidence();
  assert.deepEqual(record.rank.first.weighted, record.rank.second.weighted);
  assert.equal(record.rank.first.weighted[0], 'heavy');
  const after = await fresh('membership-after', 'ranking', { labelsOnly: true });
  assert.deepEqual(before.axes, ['a1', 'a2', 'a3', 'a4', 'a5', 'light']);
  assert.deepEqual(after.axes, ['a1', 'a2', 'a3', 'a4', 'a5', 'heavy']);
  assert.equal(before.total, after.total);
  assert.equal(before.total, 168);

  record.sibling = await bindSibling();
  assert.deepEqual(record.sibling.ranking.weighted, record.rank.first.weighted);
  exact(await visit(page, 'direct-sibling', 'mixed', { reload: true }), late, 21);
  exact(await fresh('direct-pure', 'pure'), pure, 20);
  const viaView = await fresh('direct-ranking', 'ranking', { labelsOnly: true });
  assert.deepEqual(viaView.axes, after.axes);
  assert.equal(viaView.total, 168);
  record.secondCountry = await addCountry();
  const combined = { bdist_wheel: [7, 5], sdist: [4, 7] };
  exact(await visit(page, 'direct-reload', 'mixed', { reload: true }), combined, 23);
  exact(await fresh('direct-fresh'), combined, 23);
  exact(await fresh('direct-IN', 'mixed', { country: 'IN' }), late, 21);
  const baseline = record.requests[0].sqlHash;
  assert.ok(record.requests.every(q => q.route.endsWith('_by_country') || q.sqlHash === baseline));
  await page.context().close();
  assert.equal(record.errors.length, 0, 'unexpected browser or server errors');
  record.result = 'observed divergence, native recovery, later event and separate membership change';
} finally {
  await browser?.close();
  app?.close();
  writeFileSync(output + '/dashboard.json', JSON.stringify(record, null, 2) + '\n');
}
