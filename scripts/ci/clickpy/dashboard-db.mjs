import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer, request } from 'node:http';
import { createHash } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { gunzipSync } from 'node:zlib';
import { sourceInfo, definition } from './fixture.mjs';

const endpoint = 'http://127.0.0.1:8123';
const table = 'pypi_downloads_per_day_by_version_by_installer_by_type';
const name = 'pypi.' + table;
const step = sql => fetch(endpoint, { method: 'POST', body: sql }).then(async res => {
  const text = await res.text();
  if (!res.ok) throw new Error(text.slice(0, 1400));
  return text.trim();
});
const query = async sql => JSON.parse(await step(sql + ' FORMAT JSON')).data;
const d = '2026-01-14';
const wheel = 'bdist_wheel';
const source = 'sdist';

export async function prepare() {
  assert.equal(process.env.CLICKPY_SANDBOX, '1');
  const version = await step('SELECT version()');
  assert.equal(version, '26.8.9.10');
  assert.equal(await step("SELECT count() FROM system.databases WHERE name IN ('pypi','github')"), '0');
  await step('CREATE DATABASE pypi');
  for (const stmt of sourceInfo.sqlDefinition) await step(stmt);
  for (const start of [33, 43, 118, 130, 153, 166, 230, 243, 311, 325, 383, 398, 414, 429]) {
    await step(definition(start));
  }
  // Local metadata for the surrounding widgets. No real projects, accounts or telemetry.
  for (const stmt of [
    `CREATE TABLE pypi.projects (name String, version String, summary String, author String,
      author_email String, license String, home_page String, upload_time DateTime,
      requires_dist Array(String)) ENGINE=Memory`,
    `CREATE FUNCTION getRepoName AS project -> ''`,
    `CREATE TABLE pypi.countries (code String, name String) ENGINE=Memory`,
    `INSERT INTO pypi.countries VALUES ('IN', 'India')`,
    `CREATE DATABASE github`,
    `CREATE TABLE github.github_events (repo_id String, actor_login String, created_at DateTime,
      action String, event_type String) ENGINE=Memory`,
    `CREATE TABLE pypi.emptyrepos (project String, repo_name String) ENGINE=Memory`,
    `CREATE TABLE github.emptyids (hash UInt64, repo_id UInt64) ENGINE=Memory`,
    `CREATE DICTIONARY pypi.project_to_repo_name_dict (project String, repo_name String)
      PRIMARY KEY project SOURCE(CLICKHOUSE(DB 'pypi' TABLE 'emptyrepos'))
      LIFETIME(0) LAYOUT(COMPLEX_KEY_HASHED())`,
    `CREATE DICTIONARY github.repo_name_to_id_dict (hash UInt64, repo_id UInt64)
      PRIMARY KEY hash SOURCE(CLICKHOUSE(DB 'github' TABLE 'emptyids'))
      LIFETIME(0) LAYOUT(HASHED())`,
  ]) await step(stmt);
  await step('SYSTEM STOP MERGES ' + name);
  return { version, node: process.version, files: sourceInfo.files,
    image: sourceInfo.container, playwrightImage: process.env.BROWSER_IMAGE };
}

function group(project, installer, type, n, date = d) {
  return Array.from({ length: n }, () => ({
    project, installer, type, date, country_code: 'IN', version: '1', python_minor: '3.12', system: 'Linux',
  }));
}
async function insert(groups) {
  const text = groups.flat().map(event => JSON.stringify(event)).join('\n');
  await step('INSERT INTO pypi.pypi FORMAT JSONEachRow\n' + text + '\n');
}
export async function feed(phase) {
  if (phase === 'late') {
    await step('SYSTEM STOP MERGES ' + name);
    return insert([group('mixed', 'pip', source, 1)]);
  }
  for (const first of [true, false]) {
    const groups = [];
    for (const p of ['mixed', 'bounds']) {
      groups.push(group(p, 'pip', first ? wheel : source, first ? 7 : 3),
        group(p, 'uv', first ? source : wheel, first ? 7 : 3));
    }
    groups.push(group('pure', 'pip', wheel, 5), group('pure', 'uv', source, 5));
    if (first) groups.push(group('bounds', 'pip', wheel, 2, '2026-01-13'),
      group('bounds', 'uv', source, 5, '2026-01-15'));
    await insert(groups);
  }
}

export async function census() {
  return {
    key: await step(`SELECT sorting_key FROM system.tables WHERE database = 'pypi' AND name = '${table}'`),
    parts: await query(`SELECT name, rows, level, min_block_number, max_block_number FROM system.parts
      WHERE active AND database='pypi' AND table='${table}' ORDER BY min_block_number`),
    original: await query(`SELECT project, date, installer, type, count() AS n
      FROM pypi.pypi GROUP BY ALL ORDER BY ALL`),
    stored: await query(`SELECT project, date, installer, type, sum(count) AS n
      FROM ${name} GROUP BY ALL ORDER BY ALL`),
  };
}

export async function compact() {
  const before = await census();
  assert.ok(before.parts.length >= 2);
  await step('SYSTEM START MERGES ' + name);
  await step('OPTIMIZE TABLE ' + name + ' FINAL');
  const after = await census();
  assert.equal(after.parts.length, 1);
  assert.ok(before.parts.every(p => +p.level < +after.parts[0].level));
  assert.equal(after.parts[0].min_block_number, before.parts[0].min_block_number);
  assert.equal(after.parts[0].max_block_number, before.parts.at(-1).max_block_number);
  assert.deepEqual(after.original, before.original);
  if (after.key.endsWith('installer, type')) assert.deepEqual(after.stored, after.original);
  return { before, after };
}

export async function rebuild() {
  await step(sourceInfo.corrected[0].replace('corrected.' + table, 'pypi.restored'));
  const keys = 'project, version, date, installer, type';
  await step(`INSERT INTO pypi.restored SELECT ${keys}, sum(count) AS n
    FROM ${name}_by_country GROUP BY ${keys}`);
  const restored = await query(`SELECT project, date, installer, type, sum(count) AS n
     FROM pypi.restored GROUP BY ALL ORDER BY ALL`);
  assert.deepEqual(restored, (await census()).original);
  return restored;
}

export async function switchTable() {
  // One disposable database with ingestion paused. Explicitly reconnect the
  // view so subsequent inserts target the new table regardless of UUID binding.
  await step('DROP VIEW ' + name + '_mv');
  await step('EXCHANGE TABLES ' + name + ' AND pypi.restored');
  await step(sourceInfo.sqlDefinition[4]);
  const live = await census();
  assert.ok(live.key.endsWith('installer, type'));
  assert.deepEqual(live.stored, live.original);
}

export async function rank() {
  await step('SYSTEM STOP MERGES ' + name);
  for (let i = 0; i < 3; i++) {
    const groups = [group('ranking', 'light', wheel, 1)];
    if (i < 2) groups.push(group('ranking', 'heavy', i ? source : wheel, i ? 50 : 100));
    for (let j = 1; j <= 5; j++) groups.push(group('ranking', 'a' + j, i === 1 ? source : wheel, 1));
    await insert(groups);
  }
  const state = await census();
  assert.deepEqual(state.original, state.stored);
  return { before: state };
}

// Compare two native rankings without changing the dashboard's definition.
// The count-weighted ordering is a hypothetical policy with a tie breaker.
export async function rankingEvidence() {
  const counts = await query(`SELECT installer, count() AS physical, sum(count) AS downloads
    FROM ${name} WHERE project='ranking' AND version='1'
    AND date >= '2026-01-13' AND date < '2026-01-15' AND installer != ''
    GROUP BY installer ORDER BY downloads DESC, installer ASC`);
  assert.equal(counts.length, 7);
  assert.equal(counts.reduce((s, r) => s + +r.downloads, 0), 168);
  return { counts, weighted: counts.slice(0, 6).map(row => row.installer) };
}

// Replace the reader's binding in this paused, disposable database. Read
// directly from an already populated sibling. No historical copy or backfill.
export async function bindSibling() {
  await step('DROP VIEW ' + name + '_mv');
  await step('RENAME TABLE ' + name + ' TO pypi.materialized_copy');
  const keys = 'project, version, date, installer, type';
  const ddl = `CREATE VIEW ${name} AS SELECT ${keys}, sum(count) AS count
    FROM ${name}_by_country GROUP BY ${keys}`;
  await step(ddl);
  const actual = await census();
  assert.deepEqual(actual.stored, actual.original);
  assert.equal(actual.parts.length, 0);
  return { ddl, actual, ranking: await rankingEvidence() };
}

export async function addCountry() {
  const incoming = group('mixed', 'uv', wheel, 2).map(event => ({ ...event, country_code: 'US' }));
  await insert([incoming]);
  const actual = await census();
  assert.deepEqual(actual.stored, actual.original);
  const previous = await query(`SELECT project, date, installer, type, sum(count) AS n
    FROM pypi.materialized_copy GROUP BY ALL ORDER BY ALL`);
  assert.notDeepEqual(previous, actual.original);
  return { actual, previous };
}

// Preserve the application's HTTP transport, SQL and bind parameters. Only the
// distributed execution settings and the non-data page ping differ here.
function gateway(record) {
  return createServer(async (req, res) => {
    const url = new URL(req.url, endpoint);
    const blocks = [];
    for await (const part of req) blocks.push(part);
    const body = Buffer.concat(blocks);
    const text = body.toString('utf8');
    if (text.includes('SELECT {name:String}')) {
      res.writeHead(200, { 'access-control-allow-origin': '*' });
      return res.end('{}\n');
    }
    for (const key of [...url.searchParams.keys()]) {
      if (key.includes('distributed_plan') || key.includes('parallel_replicas')) url.searchParams.delete(key);
    }
    url.searchParams.set('max_threads', '2');
    url.searchParams.set('use_query_cache', '0');
    const upstream = request({ hostname: '127.0.0.1', port: 8123, path: url.pathname + url.search,
      method: req.method, headers: req.headers }, reply => {
      const data = [];
      reply.on('data', b => data.push(b));
      reply.on('end', () => {
        const bytes = Buffer.concat(data);
        const value = (reply.headers['content-encoding'] === 'gzip' ? gunzipSync(bytes) : bytes).toString();
        if (reply.statusCode >= 400) {
          console.error('ClickHouse response', reply.statusCode, value.slice(0, 900));
          record.errors.push(value.slice(0, 900));
        }
        if (text.includes('WITH installers AS') && reply.statusCode === 200) {
          record.requests.push({ sqlHash: createHash('sha256').update(text).digest('hex'),
            route: text.match(/FROM (pypi\.\w+)/)?.[1],
            params: Object.fromEntries([...url.searchParams].filter(([k]) => k.startsWith('param_'))),
            rows: value.trim().split('\n').filter(Boolean).map(line => JSON.parse(line)) });
        }
        res.writeHead(reply.statusCode, reply.headers);
        res.end(bytes);
      });
    });
    upstream.on('error', err => { record.errors.push(err.message); res.writeHead(502); res.end(); });
    upstream.end(body);
  });
}

export async function startApp(record) {
  const proxy = gateway(record);
  await new Promise(resolve => proxy.listen(8133, '127.0.0.1', resolve));
  const server = spawn(process.execPath, ['node_modules/next/dist/bin/next', 'start', '-H', '127.0.0.1'],
    { stdio: 'inherit' });
  const close = () => { server.kill(); proxy.close(); proxy.closeAllConnections(); };
  for (let i = 0; i < 80; i++) {
    if (server.exitCode !== null) break;
    try {
      const response = await fetch('http://127.0.0.1:3000/readiness');
      if (response.status === 404) return { close };
    } catch (err) {
      if (err.cause?.code !== 'ECONNREFUSED') { close(); throw err; }
    }
    await delay(250);
  }
  close();
  throw new Error('dashboard server failed to become ready');
}
