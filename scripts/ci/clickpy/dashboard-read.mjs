import assert from 'node:assert/strict';

const chart = 'File types by installer';
const types = ['bdist_wheel', 'sdist'];

// Observe actual canvas draw calls for axis labels and mouse hit locations.
// Do not change options, values, events or the renderer. Values are read
// from visible HTML tooltips using the browser mouse.
function observeCanvas() {
  const proto = CanvasRenderingContext2D.prototype;
  for (const key of ['fillText', 'arc']) {
    const draw = proto[key];
    proto[key] = function (...args) {
      const c = this.canvas;
      if (c instanceof HTMLCanvasElement) {
        if (key === 'fillText') (c.drawnLabels ??= new Set()).add(String(args[0]));
        else if (args[2] > 0 && args[2] < 20) {
          const pt = this.getTransform().transformPoint(new DOMPoint(args[0], args[1]));
          (c.markers ??= new Set()).add(Math.round(pt.x) + ',' + Math.round(pt.y));
        }
      }
      return draw.apply(this, args);
    };
  }
}

function group(rows, axes) {
  const answer = {};
  for (const row of rows) {
    assert.ok(axes.includes(row.name), 'missing rendered installer ' + row.name);
    const counts = answer[row.y] ??= axes.map(() => 0);
    counts[axes.indexOf(row.name)] = +row.value;
  }
  return answer;
}

async function read(page, record, dir, view, labelsOnly) {
  const panel = page.getByText(chart, { exact: true }).locator('..');
  const canvas = panel.locator('canvas').first();
  await canvas.waitFor({ state: 'visible', timeout: 18000 });
  await canvas.scrollIntoViewIfNeeded();
  await page.waitForFunction(() => Array.from(document.querySelectorAll('canvas'))
    .some(c => c.drawnLabels?.has('bdist_wheel') && c.drawnLabels.has('sdist')), null, { timeout: 8000 });
  await page.mouse.move(1, 1);
  await page.waitForTimeout(350);
  const box = await canvas.boundingBox();
  const drawn = await canvas.evaluate(c => ({ labels: [...(c.drawnLabels ?? [])],
    markers: [...(c.markers ?? [])], width: c.width, height: c.height }));
  view.drawn = drawn;
  const axes = drawn.labels.filter(s => ['pip', 'uv', 'heavy', 'light', 'a1', 'a2', 'a3', 'a4', 'a5'].includes(s)).sort();
  view.axes = axes;
  assert.ok(axes.length > 0);
  view.total = Number(await page.getByText('total', { exact: true }).first().evaluate(el =>
    el.previousElementSibling.innerText.trim().replaceAll(',', '')));
  const req = record.requests[view.request];
  assert.ok(req, 'no file-type read captured');
  view.data = group(req.rows, axes);
  await panel.screenshot({ path: dir + '/' + view.phase + '.png', animations: 'disabled' });
  if (labelsOnly) return;
  assert.deepEqual(axes, ['pip', 'uv']);
  const points = drawn.markers.map(point => point.split(',').map(Number));
  // A two-axis radar has vertical spokes. Include a scan of that line for
  // renderers using paths instead of circular marks.
  for (let dy = 0; dy < drawn.height * 0.4; dy += 4) {
    points.push([drawn.width / 2, drawn.height / 2 + dy], [drawn.width / 2, drawn.height / 2 - dy]);
  }
  view.tooltip = {};
  view.text = [];
  for (const [x, y] of points) {
    if (!Number.isFinite(x + y) || x < 0 || y < 0 || x > drawn.width || y > drawn.height) continue;
    await page.mouse.move(box.x + x * box.width / drawn.width, box.y + y * box.height / drawn.height);
    await page.waitForTimeout(45);
    const tip = await canvas.evaluate(c => {
      const root = c.parentElement.parentElement;
      const found = [...root.querySelectorAll('div')].find(el => {
        const css = getComputedStyle(el);
        return css.visibility === 'visible' && +css.opacity > 0 && el.getBoundingClientRect().width > 0
          && el.innerText.includes('pip') && el.innerText.includes('uv');
      });
      return found?.innerText ?? '';
    });
    const type = types.find(name => tip.includes(name));
    if (!type || view.tooltip[type]) continue;
    const values = axes.map(axis => tip.match(new RegExp(axis + '[^0-9]*([0-9]+)'))?.[1]);
    view.text.push(tip);
    if (!values.every(Boolean)) continue;
    view.tooltip[type] = values.map(Number);
    if (['initial', 'reloaded-original', 'reloaded-rebuilt', 'reloaded-late'].includes(view.phase)) {
      await page.waitForTimeout(250);
      await panel.screenshot({ path: dir + '/' + view.phase + '-' + type + '.png', animations: 'disabled' });
    }
    if (types.every(name => view.tooltip[name])) break;
  }
  assert.equal(Object.keys(view.tooltip).length, 2, 'both visible tooltips required');
}

async function capture(page, record, dir, phase, options) {
  const view = { phase, request: record.requests.length - 1, address: page.url(), ...options };
  record.visits.push(view);
  try {
    await read(page, record, dir, view, options.labelsOnly);
    console.log(phase, JSON.stringify({ request: view.request, total: view.total,
      axes: view.axes, values: view.tooltip }));
    return view;
  } catch (err) {
    console.error('failed read', JSON.stringify(view).slice(0, 1800), record.errors.slice(-2));
    console.error((await page.locator('body').innerText()).slice(0, 500));
    await page.screenshot({ path: dir + '/failure.png' });
    throw err;
  }
}

export async function open(page, record, dir, phase, project, options = {}) {
  const count = record.requests.length;
  const address = 'http://127.0.0.1:3000/dashboard/' + project +
    '?version=1&min_date=2026-01-13&max_date=2026-01-15' +
    (options.country ? '&country_code=' + options.country : '');
  if (!options.reload) {
    await page.addInitScript(observeCanvas);
    page.on('pageerror', e => { console.error(e.message); record.errors.push(e.message); });
  } else assert.equal(page.url(), address);
  const suggestions = page.waitForResponse(res => new URL(res.url()).pathname === '/packages',
    { timeout: 18000 });
  const response = options.reload ? await page.reload() : await page.goto(address);
  assert.equal(response.status(), 200);
  const search = await suggestions;
  assert.equal(search.status(), 200);
  const result = await search.json();
  assert.equal(result.query, project);
  assert.ok(result.response.some(item => item.project === project));
  const view = await capture(page, record, dir, phase, { labelsOnly: !!options.labelsOnly,
    navigation: options.reload ? 'reload' : 'new context', search: search.status(),
    cache: response.headers()['cache-control'] });
  assert.equal(page.url(), address);
  assert.equal(record.requests.length - count, 1, 'expected one fresh chart query');
  const query = record.requests[view.request];
  assert.equal(query.params.param_package_name, project);
  assert.equal(query.params.param_version, '1');
  assert.equal(query.params.param_min_date, '2026-01-13');
  assert.equal(query.params.param_max_date, '2026-01-15');
  assert.equal(query.route.endsWith('_by_country'), Boolean(options.country));
  return view;
}

export async function retained(page, record, dir, phase) {
  const count = record.requests.length;
  const view = await capture(page, record, dir, phase, { navigation: 'open tab' });
  assert.equal(record.requests.length, count);
  return view;
}
