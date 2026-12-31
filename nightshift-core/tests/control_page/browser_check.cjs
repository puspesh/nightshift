// Loads control-page/index.html in a headless browser with one sample day as the project's
// files, through a stand-in for the artifact files feature, under a fixed clock. Prints what the
// page shows as JSON for test_page_browser.py. Any request that isn't a local file is recorded.
// Usage: node browser_check.js <control-page dir> <day>
'use strict';
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const [pageDir, day] = process.argv.slice(2);
const sampleRoot = path.join(pageDir, 'samples', day);
const meta = JSON.parse(fs.readFileSync(path.join(pageDir, 'samples', 'days.json'), 'utf8'));

function walk(dir, rel, out) {
  for (const name of fs.readdirSync(dir)) {
    const full = path.join(dir, name), r = rel ? rel + '/' + name : name;
    if (fs.statSync(full).isDirectory()) { out[r] = null; walk(full, r, out); } else out[r] = fs.readFileSync(full, 'utf8');
  }
  return out;
}
const tree = walk(sampleRoot, '', {});
// NS_BREAK=<path under nightshift/> cuts that file off, as status rebuild would then list it.
const broken = process.env.NS_BREAK;
if (broken) {
  tree['nightshift/' + broken] = '{"skill": "0.1.0", "written_at": "2026-12-3';
  const pj = JSON.parse(tree['nightshift/status/page.json']);
  pj.health_inputs.status_files.forEach((f) => { if (f.path === broken) { f.readable = false; f.written_at = null; } });
  tree['nightshift/status/page.json'] = JSON.stringify(pj);
}

function stub(args) {
  const { tree, now } = args;
  window.__nsNow = now;
  const enc = new TextEncoder();
  const files = {
    list: async (o) => {
      const dir = (o && o.path) || '';
      const kids = Object.keys(tree).filter((p) => (dir ? p.startsWith(dir + '/') && !p.slice(dir.length + 1).includes('/') : !p.includes('/')));
      if (dir && !(dir in tree)) throw { code: 'not_found', message: 'no folder' };
      return { entries: kids.map((p) => ({ path: p, isDirectory: tree[p] === null, size: tree[p] ? tree[p].length : 0 })) };
    },
    read: async (p) => {
      if (!(p in tree) || tree[p] === null) throw { code: 'not_found', message: 'no file' };
      const bytes = enc.encode(tree[p]);
      return { bytes, size: bytes.length, revision: '1' };
    },
  };
  window.claude = { use: async (name) => (name === 'files' ? files : null) };
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ timezoneId: 'Asia/Singapore', viewport: { width: 1280, height: 900 } });
  const page = await ctx.newPage();
  const outside = [], errors = [];
  await page.route('**/*', (route) => {
    const u = route.request().url();
    if (u.startsWith('file://')) return route.continue();
    outside.push(u); return route.abort();
  });
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  await page.addInitScript(stub, { tree, now: meta.now });
  await page.goto('file://' + path.resolve(pageDir, 'index.html'));
  await page.waitForFunction(() => window.__nsReady === true, null, { timeout: 10000 });

  const out = { day };
  out.status = (await page.textContent('#status-line')).trim();
  out.updated = (await page.textContent('#updated')).trim();
  out.healthCount = (await page.textContent('#health-n')).trim();
  out.needs = await page.$$eval('#needs .line .lt', (els) => els.map((e) => e.textContent));
  out.seeAll = await page.$$eval('#needs .seeall', (els) => els.map((e) => e.textContent));
  out.blocks = await page.$$eval('[data-block]', (els) => els.map((e) => ({ name: e.getAttribute('data-block'), state: e.getAttribute('data-state'),
    icons: Array.from(e.querySelectorAll('[data-icon]')).map((i) => i.getAttribute('data-icon')) })));
  out.start = (await page.$('#start')) !== null;
  out.startCommands = await page.$$eval('#start button', (els) => els.map((e) => e.textContent.trim()));
  out.needsUnknown = (await page.$('#needs[data-unknown]')) !== null;
  out.needsText = (await page.textContent('#needs')).trim();
  out.unknownIcons = await page.$$eval('[data-unknown="true"][data-icon]', (els) => els.map((e) => e.closest('[data-block]').getAttribute('data-block') + ':' + e.getAttribute('data-icon')));
  out.latestUnknown = (await page.$('[aria-label="Latest"] [data-unknown]')) !== null;
  out.targets = await page.$$eval('button', (els) => els.filter((e) => e.offsetParent !== null).map((e) => {
    const r = e.getBoundingClientRect(), after = getComputedStyle(e, '::after');
    const w = Math.max(r.width, parseFloat(after.width) || 0), h = Math.max(r.height, parseFloat(after.height) || 0);
    return { text: (e.getAttribute('aria-label') || e.textContent).trim().slice(0, 40), w: Math.round(w), h: Math.round(h) };
  }));

  // The health panel: opens, keeps focus inside, closes with Escape.
  await page.click('#health-btn');
  await page.waitForSelector('#drawer');
  out.healthSentence = (await page.textContent('#health-sentence')).trim();
  for (let i = 0; i < 30; i++) await page.keyboard.press('Tab');
  out.focusInside = await page.evaluate(() => document.getElementById('drawer').contains(document.activeElement));
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.getElementById('drawer'));
  out.escapeCloses = true;

  // A tap outside closes it too; Close does as well.
  await page.click('#health-btn');
  await page.waitForSelector('#drawer');
  await page.mouse.click(5, 450);
  await page.waitForFunction(() => !document.getElementById('drawer'));
  out.outsideCloses = true;

  // Copy says "Copied" only when the copy worked: the clipboard is refused here.
  if (out.needs.length) {
    await page.click('#needs .line');
    await page.waitForSelector('#drawer');
    const btn = await page.$('#drawer .btn.small:not(#close)');
    await btn.click();
    await page.waitForSelector('.toast');
    out.toast = (await page.textContent('.toast')).trim();
    await page.click('#close');
    await page.waitForFunction(() => !document.getElementById('drawer'));
  }

  // The browser's Back steps back one level: panel, then factory page, then project.
  const first = out.blocks.find((b) => b.name !== 'orchestrator' && b.state !== 'unknown');
  if (first) {
    await page.click(`[data-block="${first.name}"] .ftile-main`);
    await page.waitForSelector('#back');
    out.factoryState = (await page.textContent('#f-state')).trim();
    await page.click('button[aria-label="Details and controls"]');
    await page.waitForSelector('#drawer');
    await page.goBack();
    await page.waitForFunction(() => !document.getElementById('drawer'));
    out.backClosedPanel = (await page.$('#back')) !== null;
    await page.goBack();
    await page.waitForSelector('#status-line');
    out.backToProject = true;
  }
  out.outside = outside;
  out.errors = errors;
  console.log(JSON.stringify(out));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
