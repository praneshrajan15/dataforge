// A differential regression for a pinned external query. Test invariant first:
// merging equal-key parts must not change any positive installer / type count.
import assert from 'node:assert/strict';
import { writeFileSync } from 'node:fs';
import test from 'node:test';
import { createFixture, measure, merge, sourceInfo, stop, load, recover, layouts } from './fixture.mjs';

const day = '2026-01-14';
const wheel = 'bdist_wheel';
const source = 'sdist';
const samples = [
  { project: 'tiny' }, { project: 'mixed' }, { project: 'reverse' },
  { project: 'pure' }, { project: 'countries' },
  { project: 'mixed', version: '2' },
  { project: 'mixed', date: '2026-01-13' },
  { project: 'mixed', date: '2026-01-15' },
];

// Two separate inserts. The expected result is computed from this immutable
// input, independently of all work done by ClickHouse and the reader.
function events(project, installer, type, count, country = 'IN', date = day, version = '1') {
  return Array.from({ length: count }, () => Object.freeze({
    project, installer, type, country_code: country, date, version,
    system: 'Linux', python_minor: '3.12',
  }));
}
const left = [
  ...events('tiny', 'pip', wheel, 1),
  ...events('mixed', 'pip', wheel, 7), ...events('mixed', 'uv', source, 7),
  ...events('reverse', 'pip', source, 3), ...events('reverse', 'uv', wheel, 3),
  ...events('pure', 'pip', wheel, 5), ...events('pure', 'uv', source, 5),
  ...events('countries', 'pip', wheel, 2), ...events('countries', 'pip', wheel, 1, ''),
  ...events('mixed', 'pip', wheel, 2, 'IN', day, '2'),
  ...events('mixed', 'uv', source, 2, 'IN', '2026-01-13'),
];
const right = [
  ...events('tiny', 'pip', source, 1),
  ...events('mixed', 'pip', source, 3), ...events('mixed', 'uv', wheel, 3),
  ...events('reverse', 'pip', wheel, 7), ...events('reverse', 'uv', source, 7),
  ...events('pure', 'pip', wheel, 5), ...events('pure', 'uv', source, 5),
  ...events('countries', 'pip', source, 4, 'US'),
  ...events('mixed', 'pip', wheel, 2, 'IN', '2026-01-15'),
];
const extra = events('mixed', 'pip', source, 1);
const receipt = { sourceInfo, inputs: [left, right, extra], observations: [] };

function reference(bag, { project, version = '1', date = day, type, country }) {
  const counts = {};
  for (const e of bag) {
    if (e.project !== project || e.version !== version || e.date !== date) continue;
    if ((type && type !== e.type) || (country && country !== e.country_code)) continue;
    const key = e.installer + '/' + e.type;
    counts[key] = (counts[key] ?? 0) + 1;
  }
  return counts;
}

function assertCompacted(before, after) {
  for (const [table, old] of Object.entries(before.parts)) {
    const now = after.parts[table];
    assert.equal(old.length, 2, table + ' needs two active input parts');
    assert.equal(new Set(old.map(p => p.partition_id)).size, 1);
    assert.equal(now.length, 1, table + ' did not physically merge');
    assert.ok(old.every(p => p.name !== now[0].name && +p.level < +now[0].level));
    assert.equal(old[0].partition_id, now[0].partition_id);
    assert.equal(now[0].min_block_number, old[0].min_block_number);
    assert.equal(now[0].max_block_number, old[1].max_block_number);
  }
}

function observe(phase, bag, compacted) {
  const report = measure(phase, samples, [wheel, source]);
  receipt.observations.push(report);
  for (const row of report.reads) {
    const expected = reference(bag, row.request);
    row.expected = expected;
    assert.deepEqual(row.raw, expected, 'raw event disagreement');
    assert.deepEqual(row.finer, expected, 'all-country rollup disagreement');
    assert.deepEqual(row.rekeyed, expected, 'key including type disagreed');
    assert.deepEqual(row.byCountry, reference(bag, { ...row.request, country: 'IN' }));
    const { project, type, date, version } = row.request;
    const mixed = !date && !version && ['tiny', 'mixed', 'reverse', 'countries'].includes(project);
    if (!compacted || !mixed) {
      assert.deepEqual(row.reader, expected, 'unexpected pre-merge or protected change');
      continue;
    }
    // This is an expected violation by the pinned reader. A future edition
    // that preserves the distribution must invalidate this diagnosis.
    assert.notDeepEqual(row.reader, expected, 'predicted divergence absent');
    if (type) continue;
    for (const installer of new Set(Object.keys(expected).map(key => key.split('/')[0]))) {
      const cells = obj => Object.keys(obj).filter(key => key.startsWith(installer + '/'));
      const survivors = cells(row.reader);
      assert.equal(survivors.length, 1);
      assert.ok(survivors[0] in expected);
      assert.equal(row.reader[survivors[0]], cells(expected).reduce((n, key) => n + expected[key], 0));
    }
  }
  for (const [project, count] of Object.entries(report.daily)) {
    assert.equal(count, bag.filter(e => e.project === project && e.date === day).length);
  }
  assert.equal(Object.keys(report.daily).length, new Set(bag.map(e => e.project)).size);
  return report;
}

function compareLayout(reads, expected, expectLoss) {
  for (const [i, read] of reads.entries()) {
    const truth = expected[i].expected;
    const { project, date, version, type } = read.request;
    const affected = !date && !version && project !== 'pure';
    if (affected && expectLoss) {
      assert.notDeepEqual(read.grid, truth);
      if (!type) {
        const sum = grid => Object.values(grid).reduce((a, b) => a + b, 0);
        assert.equal(sum(read.grid), sum(truth));
      }
    } else {
      assert.deepEqual(read.grid, truth);
    }
  }
}

test('pinned reader loses the split on merge, both native controls preserve it', () => {
  try {
    receipt.engine = createFixture();
    stop();
    load(left);
    load(right);
    const original = [...left, ...right];
    const before = observe('two inserts', original, false);
    merge();
    const after = observe('compacted', original, true);
    assertCompacted(before, after);
    const requests = after.reads.map(row => row.request);
    receipt.recovery = recover(requests);
    for (const [i, row] of after.reads.entries()) {
      const { rawrebuild, finerrollup, damagedcopy } = receipt.recovery;
      assert.deepEqual(rawrebuild.reads[i].grid, row.expected);
      assert.deepEqual(finerrollup.reads[i].grid, row.expected);
      assert.deepEqual(damagedcopy.reads[i].grid, row.reader);
    }
    stop();
    load(extra);
    receipt.beforeNextMerge = measure('part census', [], []).parts;
    merge();
    const next = observe('new event and second compaction', [...original, ...extra], true);
    assertCompacted({ parts: receipt.beforeNextMerge }, next);
    receipt.layout = layouts(left, right, extra, requests);
    for (const [name, run] of Object.entries(receipt.layout)) {
      const expected = name === 'backwards' ? after.reads : next.reads;
      assertCompacted(run, run.merged);
      compareLayout(run.first.reads, before.reads, name === 'blockon');
      compareLayout(run.firstTyped.reads, before.reads, false);
      compareLayout(run.merged.original.reads, expected, true);
      compareLayout(run.merged.typed.reads, expected, false);
      console.log(name, JSON.stringify({ before: run.first.reads[1].grid,
        after: run.merged.original.reads[1].grid, typed: run.merged.typed.reads[1].grid }));
    }
    console.log('rebuild', JSON.stringify(Object.fromEntries(Object.entries(receipt.recovery)
      .map(([name, result]) => [name, result.reads[1].grid]))));
    receipt.verdict = 'query divergence reproduced with both native controls intact';
  } finally {
    writeFileSync('/tmp/query-receipt.json', JSON.stringify(receipt, null, 2) + '\n');
  }
});
