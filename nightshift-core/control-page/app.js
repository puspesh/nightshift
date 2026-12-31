/* Control page: reads nightshift/ through the artifact files feature, as the viewer, and renders
 * the project page, the factory page and the side panels. It writes nothing and approves nothing:
 * every button copies a command to paste into the project chat. States that depend on the clock
 * come from state.js (window.NSState). Values from files are set with textContent only.
 */
(function () {
  'use strict';
  var S = window.NSState;
  var now = function () { return window.__nsNow ? Date.parse(window.__nsNow) : Date.now(); };

  // --- files: only through the files feature, paths exactly as the listing gives them (D2) ----

  var files = null, rootPath = null, dirs = {};

  function base(p) { var parts = String(p).replace(/\/+$/, '').split('/'); return parts[parts.length - 1]; }

  function listDir(path) {
    var key = path || '';
    if (dirs[key]) return dirs[key];
    dirs[key] = (async function () {
      var out = [], cursor;
      do {
        var opts = {}; if (path) opts.path = path; if (cursor) opts.cursor = cursor;
        var r = await files.list(opts);
        out = out.concat(r.entries || []); cursor = r.cursor;
      } while (cursor);
      return out;
    })().catch(function () { return null; });
    return dirs[key];
  }

  /* A path under nightshift/, such as status/page.json, to the path the listing gave for it. */
  async function resolve(rel) {
    var cur = rootPath, parts = rel.split('/');
    for (var i = 0; i < parts.length; i++) {
      var entries = await listDir(cur);
      if (!entries) throw new Error('listing failed');
      var hit = entries.filter(function (e) { return base(e.path) === parts[i]; })[0];
      if (!hit) return null;
      cur = hit.path;
    }
    return cur;
  }

  async function readJson(rel) {
    try {
      var p = await resolve(rel);
      if (!p) return { readable: false, missing: true };
      var r = await files.read(p);
      var body = JSON.parse(new TextDecoder().decode(r.bytes));
      return { readable: true, written_at: body.written_at || body.run_at || null, body: body };
    } catch (e) { return { readable: false }; }
  }

  /* The names in a folder: [] when it doesn't exist, null when it can't be read. */
  async function names(rel) {
    try {
      var p = await resolve(rel);
      if (!p) return [];
      var entries = await listDir(p);
      return entries ? entries.map(function (e) { return base(e.path); }) : null;
    } catch (e) { return null; }
  }

  // --- state --------------------------------------------------------------------------------

  var D = { page: null, live: {}, reads: {}, steward: null, acks: {}, reports: [], error: null, loadedAt: 0 };
  var view = { level: 'project', factory: null, drawers: [] };

  async function load() {
    dirs = {};
    var top = await listDir(null);
    var root = top && top.filter(function (e) { return e.isDirectory && base(e.path) === 'nightshift'; })[0];
    if (!root) { D.error = 'nightshift'; return; }
    rootPath = root.path;
    var pg = await readJson('status/page.json');
    if (!pg.readable) { D.error = 'page'; D.page = null; return; }
    D.error = null; D.page = pg.body;
    var paths = {};
    (D.page.health_inputs.status_files || []).forEach(function (f) { paths[f.path] = true; });
    D.page.blocks.forEach(function (b) { paths[b.source] = true; });
    var reads = {}, live = {};
    await Promise.all(Object.keys(paths).map(async function (p) {
      var r = await readJson(p); reads[p] = r;
      live[p] = { readable: r.readable, written_at: r.readable ? r.written_at : null };
    }));
    D.reads = reads; D.live = live;
    D.stewardRead = await readJson('steward/latest.json');
    D.steward = D.stewardRead.body || null;
    var acks = {};
    await Promise.all((D.page.freeze || []).map(async function (f) {
      var n = await names('announcements/' + f.announcement + '/acks');
      acks[f.announcement] = n === null ? null : n.length;
    }));
    D.acks = acks;
    var reps = await names('reports');
    D.reports = reps === null ? null : reps.filter(function (n) { return /^\d{4}-\d{2}-\d{2}.*\.md$/.test(n); }).sort().reverse();
    D.loadedAt = now();
  }

  function body(rel) { var r = D.reads[rel]; return r && r.readable ? r.body : null; }
  /* A file that can't be read shows "unknown", never an empty or ok value. */
  function known(rel) { return S.readable(D.page, D.live, rel); }
  function unknownText(rel) { return 'Unknown: ' + rel + ' can\u2019t be read.'; }
  function unknownBox(rel) { return h('div', { cls: 'none', 'data-unknown': 'true', text: unknownText(rel) }); }
  function unknownLine(what, rel) { return line({ glyph: '?', tone: 'idle', text: what + ' unknown: ' + rel + ' can\u2019t be read' }, function () { openDrawer({ type: 'health' }); }); }

  // --- small DOM helpers ----------------------------------------------------------------------

  function h(tag, attrs, kids) {
    var el = document.createElement(tag);
    for (var k in attrs || {}) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) continue;
      if (k === 'onclick') el.addEventListener('click', v);
      else if (k === 'text') el.textContent = v;
      else if (k === 'cls') el.className = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
    (kids || []).forEach(function (c) { if (c !== null && c !== undefined && c !== false) el.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return el;
  }
  function svg(tag, attrs, kids) {
    var el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    (kids || []).forEach(function (c) { el.appendChild(c); });
    return el;
  }
  var TONE = { good: 'g-good', warn: 'g-warn', bad: 'g-bad', pause: 'g-pause', idle: 'g-idle', info: '', ended: 'g-idle' };
  var DOT = { good: 'c-good', warn: 'c-warn', bad: 'c-bad', pause: 'c-pause', idle: 'c-idle', info: 'c-info', ended: 'c-idle' };

  function line(l, open) {
    return h('button', { cls: 'line', type: 'button', onclick: open }, [
      h('span', { cls: 'gl ' + (TONE[l.tone] || ''), text: l.glyph }),
      h('span', { cls: 'lt', text: l.text }), h('span', { cls: 'la', text: l.age || '' })]);
  }

  function clock(iso) {
    var d = new Date(Date.parse(iso));
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }

  // --- copy: "Copied" only when the copy worked ---------------------------------------------

  var toastTimer;
  function copy(cmd) {
    var show = function (ok) {
      var root = document.getElementById('toast-root');
      root.textContent = '';
      root.appendChild(h('div', { cls: 'toast', role: 'status' }, ok
        ? ['Copied ', h('span', { cls: 'mono', text: cmd }), '. Paste it in the project chat.']
        : ["Couldn't copy. Copy it by hand: ", h('span', { cls: 'mono', text: cmd })]));
      clearTimeout(toastTimer);
      toastTimer = setTimeout(function () { root.textContent = ''; }, ok ? 3500 : 9000);
    };
    try { navigator.clipboard.writeText(cmd).then(function () { show(true); }, function () { show(false); }); }
    catch (e) { show(false); }
  }
  function cmdBtn(label, cmd) { return h('button', { cls: 'btn small', type: 'button', onclick: function () { copy(cmd); } }, [label]); }

  // --- navigation: the browser's Back steps back one level ------------------------------------

  function snapshot() { return { level: view.level, factory: view.factory, drawers: view.drawers.slice() }; }
  function go(change) {
    for (var k in change) view[k] = change[k];
    history.pushState(snapshot(), '');
    render();
  }
  function openDrawer(d) { go({ drawers: view.drawers.concat([d]) }); }
  function closeDrawers() {
    // Close steps back to before the first panel, so Back and Close agree.
    var n = view.drawers.length;
    if (n) history.go(-n);
  }
  window.addEventListener('popstate', function (e) {
    var s = e.state || { level: 'project', factory: null, drawers: [] };
    view.level = s.level; view.factory = s.factory; view.drawers = s.drawers || [];
    render();
  });

  // --- the project page -----------------------------------------------------------------------

  function statusButton(st, extra) {
    var subs = st.freezes.map(function (f) { return 'Paused until ' + clock(f.ends_at) + ': ' + f.holds.join(', ') + '.'; });
    if (extra) subs.unshift(extra);
    var open = function () {
      if (!st.open) return;
      if (st.open.type === 'factory') go({ level: 'factory', factory: st.open.name, drawers: [] });
      else openDrawer({ type: st.open.type });
    };
    return h('button', { cls: 'status o1 ' + (st.tone === 'bad' ? 'bad' : ''), type: 'button', id: 'status-line', onclick: open, 'aria-label': st.headline }, [
      h('span', { cls: 'dot ' + DOT[st.tone], style: 'width:14px;height:14px;flex:none' }),
      h('span', { style: 'min-width:0;flex:1;display:flex;flex-direction:column;gap:2px' }, [
        h('span', { cls: 'h1', text: st.headline })].concat(subs.map(function (s) { return h('span', { style: 'font-size:13px', text: s }); })))]);
  }

  function needsCard(n, title, factory) {
    var lines = n.top.map(function (l) { return line(l, function () { openDrawer({ type: 'need', number: l.item.number || null, fold: l.item.group === 'doc_edits' }); }); });
    if (n.unknown) {
      return h('section', { cls: 'card o3', 'aria-label': title, id: factory ? 'f-needs' : 'needs', 'data-unknown': 'true' }, [
        h('div', { cls: 'row' }, [h('h2', { cls: 'h2', text: title }), h('span', { cls: 'count', text: '?' })]),
        h('div', { cls: 'lines' }, [unknownLine('Needs you', 'status/waiting.json')])]);
    }
    return h('section', { cls: 'card o3', 'aria-label': title, id: factory ? 'f-needs' : 'needs' }, [
      h('div', { cls: 'row' }, [h('h2', { cls: 'h2', text: title }), n.count ? h('span', { cls: 'count', text: String(n.count) }) : null]),
      h('div', { cls: 'lines' }, lines),
      n.more ? h('button', { cls: 'seeall', type: 'button', onclick: function () { openDrawer({ type: 'needs', factory: factory }); }, text: 'See all ' + n.all.length }) : null,
      n.all.length ? null : h('div', { cls: 'none', text: 'Nothing needs you.' })]);
  }

  function feedCard(f, factory) {
    return h('section', { cls: 'card o5', 'aria-label': 'Latest' }, [
      h('div', { cls: 'row' }, [h('h2', { cls: 'h2', text: 'Latest' })]),
      f.unknown ? h('div', { cls: 'lines', 'data-unknown': 'true' }, [unknownLine('Releases', 'status/releases.json')]) : null,
      h('div', { cls: 'lines' }, f.top.map(function (l) { return line(l, function () { openDrawer({ type: 'entry', id: l.entry.id }); }); })),
      f.more ? h('button', { cls: 'seeall', type: 'button', onclick: function () { openDrawer({ type: 'feed', factory: factory }); }, text: 'See all' }) : null,
      f.all.length || f.unknown ? null : h('div', { cls: 'none', text: 'Nothing yet.' })]);
  }

  function ringSvg(goal, tone) {
    var r = S.ring(goal);
    var pct = r && r.claim ? r.pct : 0;
    var color = !r || !r.claim ? 'var(--track)' : r.onTrack ? 'var(--good)' : 'var(--warn)';
    return h('span', { cls: 'ring' }, [svg('svg', { width: 64, height: 64, viewBox: '0 0 64 64', 'aria-hidden': 'true' }, [
      svg('circle', { cx: 32, cy: 32, r: 28, fill: 'none', stroke: 'var(--track)', 'stroke-width': 4 }),
      svg('circle', { 'class': 'ring-fill', cx: 32, cy: 32, r: 28, fill: 'none', 'stroke-width': 4, 'stroke-linecap': 'round', pathLength: 100,
        style: 'stroke:' + color + ';stroke-dasharray:' + pct + ' 100' })])]);
  }

  var AGENT = { running: ['\u25B6', 'good'], waiting: ['\u25F7', 'warn'], blocked: ['!', 'bad'], paused: ['\u23F8', 'pause'], idle: ['\u2013', 'idle'], stale: ['?', 'warn'] };

  function tile(b, st) {
    var shown = S.iconsShown(st.key), ic = b.icons || {};
    var pos = { incident: 'p-tl', release: 'p-tc', needs_you: 'p-tr', agents: 'p-bl', in_progress: 'p-bc', blocked: 'p-br' };
    var icons = shown.map(function (k) {
      var v = ic[k], text, cls = 'zero', label, open;
      var src = k === 'release' ? 'status/releases.json' : v && v.source;
      if (!known(src)) {
        return h('button', { cls: 'fb ' + pos[k] + ' zero', type: 'button', 'aria-label': k.replace('_', ' ') + ' unknown: ' + src + ' can\u2019t be read', title: 'unknown', 'data-icon': k, 'data-unknown': 'true',
          onclick: function () { openDrawer({ type: 'health' }); } }, [h('span', { text: '?' })]);
      }
      if (k === 'incident') { text = '!'; if (v && v.key) { cls = 'bad'; label = 'Incident ' + v.key; open = { type: 'incident', key: v.key }; } else label = 'No incident'; }
      if (k === 'release') { if (v) { text = '\u2191 ' + v.number; cls = v.check === 'failed' ? 'bad' : v.check === 'verified' ? 'good' : 'warn'; label = 'Last release ' + v.number + ', ' + v.check; open = { type: 'entry', release: v.number }; } else { text = '\u2191'; label = 'No release'; } }
      if (k === 'needs_you') { text = '\u25C7 ' + v.count; if (v.count) { cls = 'warn'; open = { type: 'needs', factory: b.name }; } label = v.count + ' need you'; }
      if (k === 'agents') { text = '\u25B6 ' + v.running + '/' + v.all; if (v.all) { cls = ''; open = { type: 'agents', factory: b.name }; } label = v.running + ' of ' + v.all + ' agents running'; }
      if (k === 'in_progress') { text = '\u25F7 ' + v.count; if (v.count) { cls = 'info'; open = { type: 'tasks', factory: b.name, which: 'in_progress' }; } label = v.count + ' in progress'; }
      if (k === 'blocked') { text = '! ' + v.count; if (v.count) { cls = 'bad'; open = { type: 'tasks', factory: b.name, which: 'blocked' }; } label = v.count + ' blocked'; }
      return h('button', { cls: 'fb ' + pos[k] + ' ' + cls, type: 'button', 'aria-label': label, title: label, 'data-icon': k,
        onclick: function () { openDrawer(open || { type: 'icons' }); } }, [h('span', { text: text })]);
    });
    var stuck = S.stuckLine(b, st.key, flowExtra());
    var border = { good: 'b-good', warn: 'b-warn', bad: 'b-bad', pause: 'b-pause', idle: 'b-idle', ended: 'b-ended', info: 'b-setup' }[st.tone];
    if (st.key === 'unknown') border = 'b-unknown';
    var showLine = st.key !== 'running' && st.key !== 'unknown' ? (st.note || b.reason) : '';
    return h('div', { cls: 'ftile', 'data-block': b.name, 'data-state': st.key }, [
      h('button', { cls: 'ftile-main ' + border, type: 'button', 'aria-label': b.name + ', ' + st.label, onclick: function () { go({ level: 'factory', factory: b.name, drawers: [] }); } }, [
        h('span', { style: 'position:relative;display:block' }, [ringSvg(st.key === 'unknown' ? null : b.goal), h('span', { cls: 'ring-icon ft-letter', text: b.name.charAt(0).toUpperCase() })]),
        h('span', { cls: 'ft-name', text: b.name }),
        h('span', { cls: 'ft-state t-' + (st.tone === 'ended' ? 'idle' : st.tone), text: st.glyph + ' ' + st.label }),
        showLine ? h('span', { cls: 'ft-line', text: showLine }) : null,
        stuck ? h('span', { cls: 'ft-line', style: 'color:var(--muted)', text: stuck }) : null])].concat(icons));
  }

  function orchTile(b, st) {
    var t = b.threads || { in_use: 0, max: 0 };
    return h('div', { cls: 'ftile', 'data-block': 'orchestrator', 'data-state': st.key }, [
      h('button', { cls: 'ftile-main ' + (st.key === 'unknown' ? 'b-unknown' : st.key === 'not_heard_from' ? 'b-warn' : 'b-idle'), type: 'button', 'aria-label': 'Orchestrator, ' + st.label + ', open health', onclick: function () { openDrawer({ type: 'health' }); } }, [
        h('span', { cls: 'ft-letter', text: '\u25CE' }), h('span', { cls: 'ft-name', text: 'Orchestrator' }),
        h('span', { cls: 'ft-state t-' + st.tone, text: st.glyph + ' ' + st.label })]),
      st.key === 'unknown' ? null : known(t.source) ? h('button', { cls: 'fb p-bc ' + (t.in_use >= t.max ? 'bad' : ''), type: 'button', 'data-icon': 'threads', 'aria-label': 'Threads in use, ' + t.in_use + ' of ' + t.max, onclick: function () { openDrawer({ type: 'health' }); } }, [h('span', { text: t.in_use + '/' + t.max })])
        : h('button', { cls: 'fb p-bc zero', type: 'button', 'data-icon': 'threads', 'data-unknown': 'true', 'aria-label': 'Threads unknown: ' + t.source + ' can\u2019t be read', onclick: function () { openDrawer({ type: 'health' }); } }, [h('span', { text: '?' })])]);
  }

  function flowExtra() { var f = body('status/flow.json'); return f ? S.since(f.written_at, now()) || 0 : 0; }

  function projectPage(main, st) {
    var p = D.page, t = now();
    main.appendChild(statusButton(st));
    var blocks = p.blocks.map(function (b) { return { b: b, s: S.blockState(b, p, t, D.live) }; }).filter(function (x) { return !x.s.hidden; });
    var facs = blocks.filter(function (x) { return x.b.kind === 'factory'; });
    if (!facs.length) {
      main.appendChild(h('section', { cls: 'card o2', id: 'start' }, [
        h('h2', { cls: 'h2', text: 'Start your first factory' }),
        h('div', { cls: 'sub', style: 'color:var(--ink)' }, ['In the project chat, type ', h('span', { cls: 'mono', text: '/factory new <type>' }), ' with one of your factory types, or see where setup stands:']),
        h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap;margin-top:8px' }, [
          h('button', { cls: 'btn', type: 'button', onclick: function () { copy('/factory status'); } }, [h('span', { cls: 'mono', text: '/factory status' })])])]));
    }
    main.appendChild(h('div', { cls: 'grid2 top' }, [needsCard(S.needs(p, t, undefined, D.live), 'Needs you'), feedCard(S.latest(p, t, undefined, D.live))]));
    main.appendChild(h('section', { cls: 'card o4', 'aria-label': 'Factories' }, [
      h('h2', { cls: 'h2', text: 'Factories' }),
      h('div', { cls: 'ftiles' }, blocks.map(function (x) { return x.b.kind === 'factory' ? tile(x.b, x.s) : orchTile(x.b, x.s); }))]));
  }

  // --- the factory page -----------------------------------------------------------------------

  var STAGES = [['in', 'In'], ['triage', 'Triage'], ['queue', 'Queue'], ['plan', 'Plan'], ['build', 'Build'], ['review', 'Review'], ['waiting_on_owner', 'You'], ['live', 'Live']];
  var LV = { empty: ['var(--track)', 'var(--muted)', ''], live: ['var(--soft)', 'var(--accent)', ''], good: ['var(--good-bg)', 'var(--good)', ''], warn: ['var(--warn-bg)', 'var(--warn)', '\u25F7'], bad: ['var(--bad-bg)', 'var(--bad)', '\u23F3'] };

  function factoryPage(main) {
    var p = D.page, t = now();
    var b = p.blocks.filter(function (x) { return x.name === view.factory && x.kind === 'factory'; })[0];
    if (!b) { go({ level: 'project', factory: null, drawers: [] }); return; }
    var st = S.blockState(b, p, t, D.live);
    var status = body(b.source);
    var head = h('section', { cls: 'card', style: 'display:flex;flex-direction:column;gap:8px' }, [
      h('div', { cls: 'row', style: 'flex-wrap:nowrap' }, [
        h('button', { cls: 'btn small', type: 'button', id: 'back', 'aria-label': 'Back to the project', onclick: function () { history.back(); }, text: '\u2039 Project' }),
        h('button', { cls: 'btn small', type: 'button', 'aria-label': 'Details and controls', onclick: function () { openDrawer({ type: 'details', factory: b.name }); }, text: '\u22EF' })]),
      h('div', { style: 'display:flex;gap:10px;align-items:baseline;flex-wrap:wrap' }, [
        h('h1', { cls: 'h1', style: 'margin:0', text: b.name }), h('span', { cls: 'ft-state t-' + (st.tone === 'ended' ? 'idle' : st.tone), id: 'f-state', text: st.glyph + ' ' + st.label })]),
      st.key !== 'running' && (st.note || b.reason) ? h('div', { style: 'font-size:13px', text: st.note || b.reason }) : null,
      b.icons && b.icons.incident && b.icons.incident.key ? line({ glyph: '!', tone: 'bad', text: 'Incident open: ' + b.icons.incident.key }, function () { openDrawer({ type: 'incident', key: b.icons.incident.key }); }) : null]
      .concat(toolLines(b.name)));
    main.appendChild(head);
    if (st.key === 'unknown') {
      main.appendChild(h('section', { cls: 'card' }, [h('div', { cls: 'none', text: "Its status file can't be read, so its counts are unknown." })]));
      return;
    }
    main.appendChild(h('div', { cls: 'grid2' }, [needsCard(S.needs(p, t, b.name, D.live), 'Needs you', b.name), feedCard(S.latest(p, t, b.name, D.live), b.name)]));
    var fl = body('status/flow.json'), stages = fl && fl.factories && fl.factories[b.name] ? fl.factories[b.name].stages : null;
    var extra = flowExtra();
    main.appendChild(h('section', { cls: 'card', style: 'display:flex;flex-direction:column;gap:10px' }, [
      h('h2', { cls: 'h2', text: 'Work' }),
      stages ? h('div', { cls: 'strip2' }, STAGES.map(function (s) {
        var x = stages[s[0]], lv = LV[S.stageLevel(x, extra)];
        return h('button', { cls: 'sc', type: 'button', 'aria-label': s[1] + ', ' + (x ? x.count : 0), style: 'background:' + lv[0] + ';color:' + lv[1] + ';border-color:' + lv[1],
          onclick: function () { openDrawer({ type: 'stage', factory: b.name, stage: s[0] }); } }, [
          h('span', { cls: 'n' }, [String(x ? x.count : 0), h('span', { cls: 'mk', text: x && x.blocked ? '!' : lv[2] })]), h('span', { cls: 'l', text: s[1] })]);
      })) : fl ? h('div', { cls: 'none', text: 'No stages for it in status/flow.json yet.' }) : unknownBox('status/flow.json'),
      S.stuckLine(b, st.key, extra) ? h('div', { style: 'font-size:13px', text: S.stuckLine(b, st.key, extra) }) : null]));
    var silent = {};
    S.healthProblems(p, t, D.live).forEach(function (x) { if (x.kind === 'silent') silent[x.text.split(' ')[0]] = true; });
    main.appendChild(h('section', { cls: 'card', style: 'display:flex;flex-direction:column;gap:10px' }, [
      h('h2', { cls: 'h2', text: 'Agents' }),
      !known(b.icons.agents.source) ? unknownBox(b.icons.agents.source) : h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, b.icons.agents.items.map(function (a) {
        var g = silent[a.role] ? ['?', 'warn'] : AGENT[a.state] || ['?', 'idle'];
        return h('button', { cls: 'chip ' + (g[1] === 'bad' ? 'bad' : g[1] === 'warn' ? 'warn' : g[1] === 'pause' ? 'pause' : ''), type: 'button', 'aria-label': a.role + ', ' + (silent[a.role] ? 'silent' : a.state),
          onclick: function () { openDrawer({ type: 'agent', role: a.role }); } }, [h('span', { cls: 'gl ' + TONE[g[1]], text: g[0] }), h('span', { text: a.role })]);
      }))]));
    var goals = status && status.goals ? status.goals : [];
    main.appendChild(h('section', { cls: 'card', style: 'display:flex;flex-direction:column;gap:12px' }, [h('h2', { cls: 'h2', text: 'Goals' })].concat(
      !status ? [unknownBox(b.source)] : goals.length ? goals.map(function (g, i) { return goalBar(g, i === 0 && b.goal ? b.goal.better : null, t); }) : [h('div', { cls: 'none', text: 'No goal readings.' })])));
  }

  function goalBar(g, better, t) {
    var r = S.ring({ value: g.value, target: g.target, pace_needed: g.pace_needed, better: better });
    var max = Math.max(g.value, g.target) * 1.25 || 1, pos = function (v) { return Math.max(0, Math.min(100, 100 * v / max)) + '%'; };
    var color = r.claim ? (r.onTrack ? 'var(--good)' : 'var(--warn)') : 'var(--muted)';
    return h('div', { style: 'display:flex;flex-direction:column;gap:5px' }, [
      h('div', { cls: 'row', style: 'flex-wrap:nowrap' }, [h('span', { style: 'font-size:13px;font-weight:600', text: g.goal }),
        h('span', { cls: 'ft-state', style: 'color:' + color, text: g.value + ' of ' + g.target + (r.claim ? (r.onTrack ? ' \u00B7 on track' : ' \u00B7 behind') : '') })]),
      h('div', { cls: 'track' }, [h('span', { cls: 'fill', style: 'width:' + pos(g.value) + ';background:' + color }), h('span', { cls: 'mark', style: 'left:' + pos(g.pace_needed || g.target) })]),
      h('div', { cls: 'sub', text: 'Target ' + g.target + (g.pace_needed !== null && g.pace_needed !== undefined ? ', pace ' + g.pace_needed : '') + ' \u00B7 measured ' + S.formatAge(S.since(g.measured_at, t)) + ' ago from ' + g.source })]);
  }

  function toolLines(name) {
    var tools = body('status/tools.json'), failing = (D.page.health_inputs.tools_failing || []).map(function (x) { return x.name; });
    if (!tools) return known('status/tools.json') ? [] : [unknownLine('Tools', 'status/tools.json')];
    return tools.tools.filter(function (x) { return failing.indexOf(x.name) >= 0 && (x.used_by || []).some(function (u) { return u.indexOf(name + ':') === 0; }); })
      .map(function (x) { return line({ glyph: '!', tone: 'bad', text: x.name + ' failing: ' + (x.last_error || '') }, function () { openDrawer({ type: 'health' }); }); });
  }

  // --- side panels ----------------------------------------------------------------------------

  function facts(rows) {
    return h('div', { cls: 'facts' }, rows.filter(function (r) { return r[1] !== null && r[1] !== undefined && r[1] !== ''; })
      .reduce(function (a, r) { return a.concat([h('span', { cls: 'k', text: r[0] }), h('span', { text: String(r[1]) })]); }, []));
  }
  function section(title, kids) { return h('div', {}, [h('div', { cls: 'sep', style: 'padding-top:4px', text: title })].concat(kids)); }
  function list(items) { return h('ul', { style: 'margin:4px 0 0;padding-left:18px;display:flex;flex-direction:column;gap:4px;font-size:13px' }, items.map(function (x) { return h('li', { text: x }); })); }

  function panel(d) {
    var p = D.page, t = now(), out = { title: '', crumb: '', kids: [], source: '' };
    if (d.type === 'needs') {
      var n = S.needs(p, t, d.factory, D.live);
      out.title = 'Needs you'; out.crumb = d.factory || 'Project';
      out.kids = n.unknown ? [unknownBox('status/waiting.json')] : [h('div', { cls: 'lines' }, n.all.map(function (l) { return line(l, function () { openDrawer({ type: 'need', number: l.item.number || null, fold: l.item.group === 'doc_edits' }); }); }))];
      out.source = 'From status/page.json';
    } else if (d.type === 'need') {
      var it = p.needs_you.filter(function (x) { return d.fold ? x.group === 'doc_edits' : x.number === d.number; })[0];
      if (it && it.group === 'doc_edits') {
        out.title = it.short; out.crumb = 'Doc edits';
        out.kids = [facts([['Edits', it.numbers.join(', ')]]), h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, [cmdBtn('Copy ' + it.command, it.command)])];
      } else if (it) {
        out.title = it.short; out.crumb = it.number + (it.factory ? ' \u00B7 ' + it.factory : '');
        out.kids = [facts([['Kind', it.kind + (it.for ? ', for ' + it.for : '')], ['Waiting', S.formatAge(S.since(it.since, t))], ['Unblocks', it.unblocks + ' tasks'],
          ['Freeze', it.group === 'held' ? 'Held: after the freeze' : null], ['Incident', it.group === 'incident' ? 'Blocks an incident' : null]]),
          h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, [cmdBtn('Copy ' + it.command, it.command)]),
          h('div', { cls: 'sub', text: 'The card comes back in chat; nothing is approved from this page.' })];
      }
      out.source = it ? 'From ' + it.source : '';
    } else if (d.type === 'feed') {
      var f = S.latest(p, t, d.factory, D.live);
      out.title = 'Latest'; out.crumb = d.factory || 'Project';
      out.kids = (f.unknown ? [unknownBox('status/releases.json')] : []).concat([h('div', { cls: 'lines' }, f.all.map(function (l) { return line(l, function () { openDrawer({ type: 'entry', id: l.entry.id }); }); }))]);
    } else if (d.type === 'entry') {
      var e = p.latest.filter(function (x) { return d.release ? x.number === d.release : x.id === d.id; })[0];
      var rel = d.release ? (body('status/releases.json') || { releases: [] }).releases.filter(function (r) { return r.number === d.release; })[0] : null;
      if (e || rel) {
        var short = e ? e.short : rel.short, number = e ? e.number : rel.number;
        out.title = short; out.crumb = e ? e.type : 'release';
        out.kids = [facts([['Number', number], ['Factory', e ? e.factory : rel.factory], ['When', S.formatAge(S.since(e ? e.at : rel.done_at, t)) + ' ago'], ['Check', e ? e.check : rel.check.state], ['Undo', rel ? rel.undo : null]])];
        if (number) out.kids.push(h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, [cmdBtn('Copy show ' + number, 'show ' + number)]));
        out.source = 'From ' + (e ? e.source : 'status/releases.json');
      }
    } else if (d.type === 'health') {
      healthPanel(out, t);
    } else if (d.type === 'report') {
      var reportsKnown = D.reports !== null, reports = D.reports || [];
      var today = reports[0] ? reports[0].slice(0, 10) : null;
      var edits = p.needs_you.filter(function (x) { return x.group === 'doc_edits'; })[0];
      out.title = 'Daily report'; out.crumb = today || (reportsKnown ? 'No report yet' : 'Unknown');
      out.kids = [!reportsKnown ? unknownBox('reports/') : today ? h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, [cmdBtn('Copy show report ' + today, 'show report ' + today)]) : h('div', { cls: 'none', text: 'No report yet.' })];
      if (edits) out.kids.push(section('Doc edits', edits.numbers.map(function (num) {
        return h('div', { cls: 'row', style: 'padding:4px 0' }, [h('span', { cls: 'mono', text: num }), h('span', { style: 'display:flex;gap:6px' }, [cmdBtn('Accept', 'accept ' + num), cmdBtn('Reject', 'reject ' + num)])]); })));
      if (reports.length > 1) out.kids.push(section('Past reports', reports.slice(1).map(function (r) { var dd = r.slice(0, 10); return h('div', { style: 'padding:4px 0' }, [cmdBtn(dd, 'show report ' + dd)]); })));
      out.source = 'From reports/';
    } else if (d.type === 'details') {
      var b = p.blocks.filter(function (x) { return x.name === d.factory; })[0], sb = body(b.source) || {};
      var schF = body('status/schedules.json'), toF = body('status/tools.json'), sbOk = !!body(b.source);
      var sch = (schF || { schedules: [] }).schedules.filter(function (s) { return s.factory === d.factory; });
      var tl = (toF || { tools: [] }).tools.filter(function (x) { return (x.used_by || []).some(function (u) { return u.indexOf(d.factory + ':') === 0; }); });
      out.title = d.factory; out.crumb = 'Details';
      out.kids = [facts([['Status file', sbOk ? S.formatAge(S.since(sb.written_at, t)) + ' old' : 'unknown, can\u2019t be read'], ['Lead state', sbOk ? sb.state : 'unknown'], ['Open asks', sbOk ? (sb.open_requests || []).length : 'unknown']]),
        section('Schedules', [schF ? list(sch.map(function (s) { return s.when + ' ' + s.role + (s.on ? '' : ', off'); })) : unknownBox('status/schedules.json')]),
        section('Tools', [!toF ? unknownBox('status/tools.json') : list(tl.map(function (x) { return x.name + (x.last_error_at && (!x.last_success_at || x.last_error_at > x.last_success_at) ? ', failing' : ', ok'); }))]),
        section('Recent runs', [sbOk ? list((sb.last_runs || []).map(function (r) { return r.run + ': ' + r.result; })) : unknownBox(b.source)]),
        h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, [cmdBtn('Copy pause', '/factory ' + d.factory + ' pause'), cmdBtn('Copy status', '/factory ' + d.factory + ' status')])];
      out.source = 'From ' + b.source;
    } else if (d.type === 'stage') {
      var src2 = p.blocks.filter(function (x) { return x.name === d.factory; })[0].source, sb2 = body(src2);
      var map = { queue: ['ready', 'waiting'], build: ['build'], review: ['review'] };
      var tasks = ((sb2 && sb2.tasks) || []).filter(function (x) { return (map[d.stage] || []).indexOf(x.stage) >= 0; });
      out.title = d.stage.replace(/_/g, ' '); out.crumb = d.factory;
      out.kids = map[d.stage] && !sb2 ? [unknownBox(src2)] : map[d.stage] ? [h('div', { cls: 'lines' }, tasks.map(function (x) { return line({ glyph: x.blocked ? '!' : '\u2022', tone: x.blocked ? 'bad' : 'idle', text: x.id, age: S.formatAge(S.since(x.stage_since, t)) }, function () { copy('show task ' + x.id); }); }))]
        : [h('div', { cls: 'none', text: 'Counted in status/flow.json; tap a task stage to see tasks.' })];
      out.source = 'From the lead\u2019s status file and status/flow.json';
    } else if (d.type === 'agent') {
      var a = p.health_inputs.agents.filter(function (x) { return x.role === d.role; })[0] || { role: d.role };
      out.title = d.role; out.crumb = a.factory || 'Project';
      out.kids = [facts([['Kind', a.kind], ['State', a.state], ['Last check-in', a.last_seen ? S.formatAge(S.since(a.last_seen, t)) + ' ago' : 'never'], ['Limit', a.limit ? S.formatAge(a.limit) : null]]),
        h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, [cmdBtn('Copy show agent ' + d.role, 'show agent ' + d.role)])];
      out.source = 'From status/agents.json';
    } else if (d.type === 'agents') {
      var bb = p.blocks.filter(function (x) { return x.name === d.factory; })[0];
      out.title = 'Agents'; out.crumb = d.factory;
      out.kids = [h('div', { cls: 'lines' }, bb.icons.agents.items.map(function (x) { var g = AGENT[x.state] || ['?', 'idle']; return line({ glyph: g[0], tone: g[1], text: x.role + ', ' + x.state }, function () { openDrawer({ type: 'agent', role: x.role }); }); }))];
    } else if (d.type === 'tasks') {
      var b3 = p.blocks.filter(function (x) { return x.name === d.factory; })[0], ic = b3.icons[d.which];
      out.title = d.which === 'blocked' ? 'Blocked' : 'In progress'; out.crumb = d.factory;
      out.kids = [h('div', { cls: 'lines' }, ic.items.map(function (id) { return line({ glyph: d.which === 'blocked' ? '!' : '\u25F7', tone: d.which === 'blocked' ? 'bad' : 'idle', text: id }, function () { copy('show task ' + id); }); }))];
      out.source = 'From ' + ic.source;
    } else if (d.type === 'incident') {
      out.title = 'Incident ' + d.key; out.crumb = 'Incident';
      out.kids = [h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, [cmdBtn('Copy show incident ' + d.key, 'show incident ' + d.key)])];
    } else {
      out.title = 'Icons'; out.crumb = 'Help';
      out.kids = [list(['Top: incident, last release with its check, needs you.', 'Bottom: agents running of all, tasks in progress, blocked tasks.', 'A greyed icon has nothing to report.'])];
    }
    if (['agents', 'tasks'].indexOf(d.type) >= 0 || (d.type === 'needs' && d.factory)) out.kids.push(h('div', { cls: 'sub', text: LEGEND }));
    return out;
  }

  var LEGEND = 'Icons on a block: top, incident, last release with its check and needs you; bottom, agents running of all, tasks in progress and blocked tasks. A greyed icon has nothing to report.';

  function healthPanel(out, t) {
    var p = D.page, hi = p.health_inputs, problems = S.healthProblems(p, t, D.live);
    out.title = 'Health'; out.crumb = 'Project';
    var slots = [];
    for (var i = 0; i < hi.threads.max; i++) slots.push(h('span', { cls: 'slot' + (i < hi.threads.in_use ? ' used' : '') }));
    var read = Object.keys(D.reads).map(function (k) { return { path: k, r: D.reads[k] }; });
    var rows = [];
    p.blocks.forEach(function (b) { var s = body(b.source); if (s && s.readings && s.readings.length) rows.push({ name: b.name, r: s.readings }); });
    var lastOf = function (r) { return r[r.length - 1]; };
    var busiest = rows.slice().sort(function (a, b) { return lastOf(b.r).memory - lastOf(a.r).memory; })[0];
    var fullest = rows.slice().sort(function (a, b) { return lastOf(b.r).disk - lastOf(a.r).disk; })[0];
    var disk = fullest ? lastOf(fullest.r).disk : null;
    out.kids = [
      h('div', { cls: 'pill wrap hsent ' + (problems.length ? 's-warn' : 's-good'), id: 'health-sentence', text: S.healthSentence(problems) }),
      section('Exceptions', [problems.length ? list(problems.map(function (x) { return x.text; })) : h('div', { cls: 'none', text: 'None.' })]),
      section('Announcements in force', [list(S.activeFreezes(p, t).map(function (f) { return 'Holds ' + f.holds.join(', ') + ' until ' + clock(f.ends_at) + ', read by ' + (D.acks[f.announcement] === null || D.acks[f.announcement] === undefined ? 'unknown' : D.acks[f.announcement]); }))]),
      section('Threads', [h('div', { cls: 'v', text: hi.threads.in_use + ' of ' + hi.threads.max }), h('div', { cls: 'slots' }, slots)]),
      section('Memory and CPU', [busiest ? list(['Busiest: ' + busiest.name + ', memory ' + lastOf(busiest.r).memory + '%, CPU ' + lastOf(busiest.r).cpu + '%, ' + busiest.r.length + ' readings']) : h('div', { cls: 'none', text: 'No readings.' })]),
      section('Disk', [disk === null ? h('div', { cls: 'none', text: 'No readings.' }) : h('div', { style: 'display:flex;gap:12px;align-items:center' }, [
        svg('svg', { viewBox: '0 0 100 56', width: 100, height: 56, role: 'img', 'aria-label': 'Fullest disk ' + disk + '%' }, [
          svg('path', { d: 'M10 50 A40 40 0 0 1 90 50', fill: 'none', stroke: 'var(--track)', 'stroke-width': 10, 'stroke-linecap': 'round' }),
          svg('path', { d: 'M10 50 A40 40 0 0 1 90 50', fill: 'none', 'stroke-width': 10, 'stroke-linecap': 'round', pathLength: 100, style: 'stroke:' + (disk >= 85 ? 'var(--bad)' : 'var(--good)') + ';stroke-dasharray:' + disk + ' 100' })]),
        h('div', { cls: 'v', text: disk + '% on ' + fullest.name })])]),
      section('Outside calls', [!body('status/tools.json') ? unknownBox('status/tools.json') : list((body('status/tools.json').tools).map(function (x) { return x.name + ': ' + (x.last_error_at && (!x.last_success_at || x.last_error_at > x.last_success_at) ? 'failing' : 'ok'); }))]),
      section('Schedules', [!body('status/schedules.json') ? unknownBox('status/schedules.json') : list(body('status/schedules.json').schedules.map(function (s) { return s.when + ' ' + s.role + (s.on ? '' : ', off'); }))]),
      section('Steward', [h('div', { text: D.steward ? 'Last run ' + S.formatAge(S.since(D.steward.run_at, t)) + ' ago, ' + (function (n) { return n + (n === 1 ? ' flag' : ' flags'); })(D.steward.checks.filter(function (c) { return c.result === 'flag'; }).length) : D.stewardRead && D.stewardRead.missing ? 'No run yet' : unknownText('steward/latest.json') })]),
      section('Status files', [list(read.map(function (x) { return x.path + ': ' + (x.r.readable ? S.formatAge(S.since(x.r.written_at, t)) + ' old' : 'unknown, can\u2019t be read'); }))]),
      h('div', { style: 'display:flex;gap:8px;flex-wrap:wrap' }, [cmdBtn('Copy pause all', '/factory all pause')])];
    out.source = 'From status/page.json and the status files';
  }

  function drawer() {
    var root = document.getElementById('drawer-root');
    root.textContent = '';
    if (!view.drawers.length || !D.page) return;
    var d = view.drawers[view.drawers.length - 1], c = panel(d);
    var aside = h('aside', { cls: 'drawer', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'h-dr', id: 'drawer' }, [
      h('div', { cls: 'row', style: 'flex-wrap:nowrap;align-items:flex-start' }, [
        h('div', { style: 'min-width:0' }, [
          view.drawers.length > 1 ? h('button', { cls: 'btn small back', type: 'button', 'aria-label': 'Back to the list', onclick: function () { history.back(); }, text: '\u2039 Back' }) : null,
          h('div', { cls: 'sub', text: c.crumb }), h('h2', { id: 'h-dr', style: 'margin:2px 0 0;font-size:19px;font-weight:700', text: c.title })]),
        h('button', { cls: 'btn small', type: 'button', id: 'close', 'aria-label': 'Close', onclick: closeDrawers, text: 'Close' })])]
      .concat(c.kids).concat([h('div', { cls: 'sub', text: c.source })]));
    var back = h('div', { cls: 'drawer-back', id: 'drawer-back' }, [aside]);
    back.addEventListener('click', function (e) { if (e.target === back) closeDrawers(); });
    root.appendChild(back);
    aside.querySelector('#close').focus();
  }

  function focusables(el) { return Array.prototype.slice.call(el.querySelectorAll('button,[href],input,select,textarea,[tabindex]:not([tabindex="-1"])')); }
  document.addEventListener('keydown', function (e) {
    var aside = document.getElementById('drawer');
    if (!aside) return;
    if (e.key === 'Escape') { e.preventDefault(); closeDrawers(); return; }
    if (e.key === 'Tab') {
      var f = focusables(aside); if (!f.length) return;
      var i = f.indexOf(document.activeElement);
      if (e.shiftKey && (i <= 0)) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && (i === f.length - 1 || i < 0)) { e.preventDefault(); f[0].focus(); }
    }
  });
  document.addEventListener('focusin', function (e) {
    var aside = document.getElementById('drawer');
    if (aside && !aside.contains(e.target)) { var f = focusables(aside); if (f.length) f[0].focus(); }
  });

  // --- render ---------------------------------------------------------------------------------

  function render() {
    var main = document.getElementById('main'), t = now();
    main.textContent = '';
    var hb = document.getElementById('health-btn'), hn = document.getElementById('health-n'), up = document.getElementById('updated');
    if (D.error || !D.page) {
      var why = D.error === 'nightshift' ? "The nightshift folder can't be found or read." : "status/page.json can't be read.";
      up.textContent = 'Unknown';
      main.appendChild(statusButton({ tone: 'idle', headline: 'Status unknown', freezes: [], open: null }, why));
      hn.textContent = ''; document.getElementById('drawer-root').textContent = '';
      return;
    }
    var p = D.page, st = S.statusLine(p, t, D.live);
    var problems = st.problems;
    hn.textContent = problems ? String(problems) : '';
    hb.className = 'ibtn' + (problems ? ' warn' : '');
    hb.setAttribute('aria-label', problems ? 'Health, ' + problems + (problems === 1 ? ' problem' : ' problems') : 'Health, no problems');
    var age = S.pageAge(p, t, D.live), u = S.updated(p, t, D.live);
    up.textContent = age.stale ? age.text : u ? 'Updated ' + S.formatAge(u.age) + ' ago' + (u.age > 3600 ? ', ' + u.name : '') : 'Updated ' + S.formatAge(S.since(p.written_at, t)) + ' ago';
    if (view.level === 'factory') factoryPage(main); else projectPage(main, st);
    drawer();
  }

  document.getElementById('health-btn').addEventListener('click', function () { openDrawer({ type: 'health' }); });
  document.getElementById('report-btn').addEventListener('click', function () { openDrawer({ type: 'report' }); });

  async function start() {
    history.replaceState(snapshot(), '');
    render();
    files = window.claude && typeof window.claude.use === 'function' ? await window.claude.use('files') : null;
    if (!files) { D.error = 'nightshift'; render(); return; }
    await load();
    render();
    window.__nsReady = true;
    setInterval(render, 30000);  // ages move on; nothing is read again here
    document.addEventListener('visibilitychange', async function () {
      if (document.visibilityState === 'visible' && now() - D.loadedAt > 60000) { await load(); render(); }
    });
  }
  start();
})();
