// Narrow adapter around the pinned ClickPy selector and chart SQL.
// Database access is confined to the disposable server's loopback interface.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const digest = data => createHash('sha256').update(data).digest('hex');
const files = {
  'create_tables.sh': '090559e9d66e340d0f1a5ff16497a16a2fc01df929d0f7adffe24f5453eb9962',
  'clickhouse.js': 'a62a9a18abb19d42ba1660b2c1e4a5b56df3e3ddd73ad05d2b1190b7af8d4cc2',
};

function pinned(name) {
  const bytes = readFileSync(new URL('./' + name, import.meta.url));
  assert.equal(digest(bytes), files[name], 'unexpected upstream ' + name);
  const lines = bytes.toString('utf8').split('\n');
  return (start, end) => lines.slice(start - 1, end).join('\n');
}

const ddl = pinned('create_tables.sh');
const js = pinned('clickhouse.js');
// Each selected SQL block ends immediately before its shell delimiter.
export function definition(start) {
  const block = ddl(start, start + 30).split("\n'\n")[0];
  assert.ok(!block.includes("'") && block.startsWith('CREATE '));
  assert.ok(block.split('\n').length < 30);
  return block;
}
const sqlDefinition = [15, 87, 98, 268, 282, 350, 365].map(definition);
const short = 'pypi_downloads_per_day_by_version_by_installer_by_type';
const country = short + '_by_country';
const daily = 'pypi_downloads_per_day';
const tables = ['pypi.' + short, 'pypi.' + country, 'pypi.' + daily, 'corrected.' + short];
const key = 'ORDER BY (project, version, date, installer)';
assert.ok(sqlDefinition[3].endsWith(key));
const corrected = [sqlDefinition[3].replace(key, key.slice(0, -1) + ', type)'), sqlDefinition[4]]
  .map(statement => statement.replaceAll('pypi.' + short, 'corrected.' + short));
assert.ok(corrected[1].includes('FROM pypi.pypi'));
const reader = [js(35, 50), js(86, 103), js(577, 612).replace(/^export /, ''),
  'getFileTypesByInstaller'].join('\n');

export const sourceInfo = {
  upstream: 'https://github.com/ClickHouse/clickpy/tree/9476c90241dd089327b54c8f37315caf48b7d6df',
  files, node: process.version, readerHash: digest(reader), sqlDefinition, corrected,
  container: process.env.PROBE_IMAGE,
};

function client(sql, args = [], input = '') {
  assert.equal(process.env.CLICKPY_SANDBOX, '1', 'requires the isolated workflow container');
  return execFileSync('clickhouse-client', ['--host=127.0.0.1', '--port=9000',
    '--use_query_cache=0', '--final=0', '--async_insert=0', '--max_threads=2',
    ...args, '--query', sql], { input, encoding: 'utf8', timeout: 25_000 });
}

function rows(sql, params = {}) {
  const args = Object.entries(params).filter(([, value]) => value !== undefined)
    .map(([k, v]) => '--param_' + k + '=' + v);
  const text = client(sql, ['--format=JSONEachRow', ...args]).trim();
  return text ? text.split('\n').map(line => JSON.parse(line)) : [];
}

function grid(result) {
  const cells = {};
  for (const { name, y, value } of result) {
    const key = name + '/' + y;
    assert.ok(!(key in cells), 'duplicate group ' + key);
    assert.ok(Number.isSafeInteger(+value) && +value > 0);
    cells[key] = +value;
  }
  return cells;
}

function parts(targets = tables) {
  const result = rows(`SELECT database, table, name, partition_id, rows, level,
       min_block_number, max_block_number FROM system.parts
       WHERE active AND database != 'system' ORDER BY min_block_number`);
  return Object.fromEntries(targets.map(table =>
    [table, result.filter(r => r.database + '.' + r.table === table)]));
}

export function createFixture() {
  const [engine] = rows('SELECT version() AS version, timezone() AS timezone');
  assert.equal(engine.version, '26.8.9.10');
  assert.deepEqual(rows("SELECT name FROM system.databases WHERE name IN ('pypi','corrected')"), []);
  client('CREATE DATABASE pypi');
  client('CREATE DATABASE corrected');
  for (const statement of [...sqlDefinition, ...corrected]) {
    assert.match(statement, /^CREATE (OR REPLACE TABLE|TABLE|MATERIALIZED VIEW) (pypi|corrected)\./);
    client(statement);
  }
  const definitions = rows(`SELECT database, name, engine, sorting_key, create_table_query
    FROM system.tables WHERE database IN ('pypi', 'corrected') ORDER BY database, name`);
  assert.equal(definitions.length, 9);
  const settings = rows(`SELECT name, value FROM system.settings WHERE changed OR name IN
    ('final','use_query_cache','async_insert','optimize_on_insert','max_insert_block_size')
    ORDER BY name`);
  return { engine, definitions, settings };
}

export function stop() {
  for (const table of tables) client('SYSTEM STOP MERGES ' + table);
}

export function merge(targets = tables) {
  for (const table of targets) {
    client('SYSTEM START MERGES ' + table);
    client('OPTIMIZE TABLE ' + table + ' FINAL');
  }
}

export function load(events) {
  client('INSERT INTO pypi.pypi FORMAT JSONEachRow', [],
    events.map(event => JSON.stringify(event)).join('\n') + '\n');
}

// Retain the application's own catalog, routing, parameters, ranking and SQL.
// Capture the synchronous query invocation of the original async reader.
// Only the transport is substituted. Reject a changed invocation shape.
function capture(db, params) {
  const calls = [];
  const get = runInNewContext(reader, {
    process: { env: {} }, PYPI_DATABASE: db,
    query: (name, sql, bind) => calls.push({ name, sql, bind: { ...bind } }),
  }, { timeout: 1000 });
  void get(params);
  assert.equal(calls.length, 1);
  const [call] = calls;
  assert.equal(call.name, 'getFileTypesByInstaller');
  const route = db + '.' + (params.country_code ? country : short);
  assert.equal(call.sql.split('FROM ' + route + '\n').length, 3, 'unexpected route');
  return { ...call, route };
}

function parameters(request) {
  const { date = '2026-01-14', version = '1', type, project } = request;
  const tomorrow = new Date(Date.parse(date + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
  return { package_name: project, version, min_date: date, max_date: tomorrow, type };
}

function observeRequest(request) {
  const params = parameters(request);
  const { package_name: project, version, min_date: date, type } = params;
  const normal = capture('pypi', params);
  const native = capture('corrected', params);
  const filtered = capture('pypi', { ...params, country_code: 'IN' });
  const read = call => grid(rows(call.sql, call.bind));
  const where = `WHERE project = {p:String} AND version = {v:String} AND date = {d:Date}
    AND installer != ''` + (type ? ' AND type = {t:String}' : '');
  const bind = { p: project, v: version, d: date, t: type };
  function aggregate(expr, table) {
    return grid(rows(`SELECT installer AS name, type AS y, ${expr} AS value
      FROM pypi.${table} ${where} GROUP BY installer, type`, bind));
  }
  return {
    request, normal, filtered, native,
    reader: read(normal), byCountry: read(filtered), rekeyed: read(native),
    raw: aggregate('count()', 'pypi'), finer: aggregate('sum(count)', country),
  };
}

export function measure(phase, samples, types) {
  const census = parts();
  const reads = samples.map(observeRequest);
  for (const type of types) reads.push(observeRequest({ project: 'mixed', type }));
  const counts = rows(`SELECT project, sum(count) AS n FROM pypi.${daily}
    WHERE date = '2026-01-14' GROUP BY project`);
  const totals = Object.fromEntries(counts.map(({ project, n }) => [project, +n]));
  return { phase, parts: census, daily: totals, reads };
}

// All of these targets start empty AFTER the source has been compacted.
// A database name selects a private copy of the table for the same reader.
function snapshot(db, requests, partCount = 1) {
  const target = db + '.' + short;
  const [definition] = rows(`SELECT sorting_key, create_table_query FROM system.tables
    WHERE database = {db:String} AND name = {t:String}`, { db, t: short });
  const active = rows(`SELECT name, rows, level FROM system.parts WHERE active AND
    database = {db:String} AND table = {t:String}`, { db, t: short });
  assert.equal(active.length, partCount, 'unexpected part count for ' + target);
  const reads = requests.map(request => {
    const call = capture(db, parameters(request));
    return { request, route: call.route, sqlHash: digest(call.sql), grid: grid(rows(call.sql, call.bind)) };
  });
  return { definition, active, reads };
}

export function recover(requests) {
  const groups = 'project, version, date, installer, type';
  const variants = [
    ['damagedcopy', short, 'sum(count)'],
    ['finerrollup', country, 'sum(count)'],
    ['rawrebuild', 'pypi', 'count()'],
  ];
  const result = {};
  for (const [db, source, expression] of variants) {
    client('CREATE DATABASE ' + db);
    client(corrected[0].replace('corrected.', db + '.'));
    const statement = `INSERT INTO ${db}.${short} SELECT ${groups}, ${expression} AS n
      FROM pypi.${source} GROUP BY ${groups}`;
    client(statement);
    result[db] = { statement, ...snapshot(db, requests) };
  }
  return result;
}

export function layouts(left, right, extra, requests) {
  const result = {};
  for (const [db, optimize] of [['blockon', 1], ['blockoff', 0], ['backwards', 1]]) {
    const reversed = db === 'backwards';
    const fixed = db + 'typed';
    client('CREATE DATABASE ' + db);
    client('CREATE DATABASE ' + fixed);
    for (const ddl of [sqlDefinition[0], sqlDefinition[3], sqlDefinition[4]]) {
      client(ddl.replaceAll('pypi.', db + '.'));
    }
    for (const ddl of corrected) {
      client(ddl.replaceAll('corrected.', fixed + '.').replace('FROM pypi.pypi', 'FROM ' + db + '.pypi'));
    }
    const targets = [db + '.' + short, fixed + '.' + short];
    for (const target of targets) client('SYSTEM STOP MERGES ' + target);
    const settings = ['--optimize_on_insert=' + optimize];
    function insert(events) {
      client('INSERT INTO ' + db + '.pypi FORMAT JSONEachRow', settings,
        events.map(event => JSON.stringify(event)).join('\n') + '\n');
    }
    for (const block of reversed ? [right, left] : [[...left, ...right]]) insert(block);
    const run = { optimize, first: snapshot(db, requests, reversed ? 2 : 1),
      firstTyped: snapshot(fixed, requests, reversed ? 2 : 1) };
    if (!reversed) insert(extra);
    run.parts = parts(targets);
    merge(targets);
    run.merged = { parts: parts(targets), original: snapshot(db, requests), typed: snapshot(fixed, requests) };
    const [audit] = rows('SELECT count() AS events FROM ' + db + '.pypi');
    assert.equal(+audit.events, left.length + right.length + (reversed ? 0 : extra.length));
    result[db] = { ...run, audit };
  }
  return result;
}
