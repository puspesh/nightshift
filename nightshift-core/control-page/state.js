/* Control page state: pure functions, no DOM, no clock of their own.
 *
 * status/page.json holds counts, orders and inputs (control-page decision D1). Everything that
 * depends on the clock is decided here, when the page is viewed, from those inputs and `now`
 * (milliseconds since the epoch), so a lead that went silent after the last rebuild still shows.
 * Loaded by the page as a plain script (as NSState) and by the tests under Node.
 */
(function (root, make) {
  if (typeof module === 'object' && module.exports) module.exports = make();
  else root.NSState = make();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var HOUR = 3600, DAY = 86400;
  var IDLE_RED = 26 * HOUR;      // an idle lead turns red only past 26 hours (spec)
  var ENDED_SHOWN = 7 * DAY;     // an ended factory's block stays 7 days (spec)
  var NEAR = 0.6;                // a stage is near its limit from 60% (spec: green under 60%)
  var TOP = 3;                   // Needs you and Latest show three lines (spec)

  function ms(iso) { var t = Date.parse(iso); return isNaN(t) ? null : t; }
  function since(iso, now) { var t = ms(iso); return t === null ? null : Math.max(0, Math.round((now - t) / 1000)); }

  function formatAge(sec) {
    if (sec === null || sec === undefined) return '';
    if (sec >= DAY) return Math.round(sec / DAY) + ' d';
    if (sec >= HOUR) return (Math.round(sec / 360) / 10) + ' h';
    return Math.max(0, Math.round(sec / 60)) + ' min';
  }

  function plural(n, one, many) { return n + ' ' + (n === 1 ? one : many); }

  /* Whether a source file can be read: false when page.json lists it unreadable, unless the
   * page read it fine just now, or when the page's own read just now failed. Every card and icon
   * whose source can't be read shows "unknown", never an empty or ok value. */
  function readable(page, live, source) {
    if (!source) return true;
    var l = live && live[source];
    if (l && l.readable === false) return false;
    if (l && l.readable === true) return true;
    var files = (page.health_inputs && page.health_inputs.status_files) || [];
    for (var i = 0; i < files.length; i++) if (files[i].path === source && !files[i].readable) return false;
    return true;
  }

  // --- blocks --------------------------------------------------------------------------------

  var STATES = {
    running: { glyph: '\u2713', label: 'Running', tone: 'good' },
    paused: { glyph: '\u23F8', label: 'Paused', tone: 'pause' },
    not_heard_from: { glyph: '?', label: 'Not heard from', tone: 'warn' },
    incident: { glyph: '!', label: 'Incident', tone: 'bad' },
    idle: { glyph: '\u2013', label: 'Idle', tone: 'idle' },
    unknown: { glyph: '?', label: 'Unknown', tone: 'idle' },
    ended: { glyph: '\u25A0', label: 'Ended', tone: 'ended' },
    setup: { glyph: '\u25CB', label: 'Setup incomplete', tone: 'info' }
  };

  function leadOf(page, name) {
    var agents = (page.health_inputs && page.health_inputs.agents) || [];
    for (var i = 0; i < agents.length; i++) if (agents[i].factory === name && agents[i].kind === 'lead') return agents[i];
    return null;
  }

  function silentFor(agent, now) {
    if (!agent || agent.limit === null || agent.limit === undefined || !agent.last_seen) return null;
    var s = since(agent.last_seen, now);
    return s > agent.limit ? s : null;
  }

  function made(key, extra) {
    var s = STATES[key], out = { key: key, glyph: s.glyph, label: s.label, tone: s.tone, hidden: false, note: '' };
    for (var k in extra || {}) out[k] = extra[k];
    return out;
  }

  /* The block's state, decided at view time. `live` optionally maps a status file's path to
   * {readable, written_at} as the page read it just now; it wins over page.json's copy. */
  function blockState(block, page, now, live) {
    var seen = live && live[block.source];
    var readable = seen ? seen.readable : block.readable;
    var written = seen && seen.readable ? seen.written_at : block.written_at;
    if (!readable) return made('unknown', { note: "Its status file can't be read" });
    if (block.kind === 'orchestrator') {
      var me = ((page.health_inputs && page.health_inputs.agents) || []).filter(function (a) { return a.kind === 'orchestrator'; })[0];
      var quiet = silentFor(me, now);
      return quiet !== null ? made('not_heard_from', { note: 'Silent for ' + formatAge(quiet) }) : made('running');
    }
    if (block.ended_at || block.state === 'ended') {
      var gone = block.ended_at ? since(block.ended_at, now) : 0;
      return made('ended', { hidden: gone > ENDED_SHOWN });
    }
    if ((block.icons && block.icons.incident && block.icons.incident.key) || block.state === 'incident') return made('incident');
    if (block.setup_todos_open > 0 || block.state === 'setup') return made('setup');
    if (block.state === 'paused') return made('paused');
    var age = since(written, now);
    var deadline = ms(block.run_deadline);
    var pastDeadline = deadline !== null && now > deadline && ms(written) < deadline;
    if (block.state === 'idle') {
      if (age > IDLE_RED) return made('not_heard_from', { note: 'Idle for ' + formatAge(age) });
      if (block.open_work > 0 && pastDeadline) return made('not_heard_from', { note: 'Open work, nothing since the run deadline' });
      return made('idle', { note: formatAge(age) });
    }
    var silent = silentFor(leadOf(page, block.name), now);
    if (silent !== null) return made('not_heard_from', { note: 'Lead silent for ' + formatAge(silent) });
    if (pastDeadline || age > IDLE_RED) return made('not_heard_from', { note: 'Nothing for ' + formatAge(age) });
    return made('running');
  }

  /* Which border icons show: an unknown block hides its counts, a setup block shows only needs you. */
  function iconsShown(stateKey) {
    if (stateKey === 'unknown') return [];
    if (stateKey === 'setup') return ['needs_you'];
    return ['incident', 'release', 'needs_you', 'agents', 'in_progress', 'blocked'];
  }

  // --- goals and stages ----------------------------------------------------------------------

  /* The ring: full when on track, partial when behind; no claim when the direction is unknown. */
  function ring(goal) {
    if (!goal) return null;
    var v = goal.value, t = goal.target;
    if (goal.better === 'higher') {
      var mark = goal.pace_needed !== null && goal.pace_needed !== undefined ? goal.pace_needed : t;
      var ok = v >= mark;
      return { claim: true, onTrack: ok, pct: ok ? 100 : Math.max(4, Math.round(100 * Math.max(0, v) / (mark || 1))) };
    }
    if (goal.better === 'lower') {
      var good = v <= t;
      return { claim: true, onTrack: good, pct: good ? 100 : Math.max(4, Math.round(100 * t / (v || 1))) };
    }
    return { claim: false, onTrack: null, pct: 0 };
  }

  /* A stage tile's colour: green under 60% of its limit, amber under 100%, red over it or blocked.
   * `extra` is the time since flow.json measured the waits. */
  function stageLevel(stage, extra) {
    if (!stage || !stage.count) return 'empty';
    if (stage.limit === null || stage.limit === undefined) return 'live';
    if (stage.blocked > 0) return 'bad';
    var wait = (stage.oldest_wait || 0) + (extra || 0);
    var x = wait / stage.limit;
    return x >= 1 ? 'bad' : x >= NEAR ? 'warn' : 'good';
  }

  var STAGE_NAMES = { in: 'In', triage: 'Triage', queue: 'Queue', plan: 'Plan', build: 'Build', review: 'Review', waiting_on_owner: 'Waiting on you', live: 'Live' };

  /* The stuck-work line: a blocked stage beats a slow one; none during an incident. */
  function stuckLine(block, stateKey, extra) {
    var s = block.stuck;
    if (!s || stateKey === 'incident' || stateKey === 'unknown') return null;
    var name = STAGE_NAMES[s.stage] || s.stage;
    if (s.blocked > 0) return '! ' + name + ' blocked, ' + formatAge((s.oldest_blocked_wait || 0) + (extra || 0));
    if (s.oldest_wait === null || !s.limit) return null;
    var wait = s.oldest_wait + (extra || 0);
    if (wait / s.limit < NEAR) return null;
    return '\u23F3 ' + (s.stage === 'waiting_on_owner' ? 'Waiting on you' : name + ' slow') + ', ' + formatAge(wait);
  }

  // --- needs you and latest ------------------------------------------------------------------

  var ICONS = { urgent: '!', question: '?', todo: '\u2610', approve: '\u25C7', change: '\u00B1', fyi: 'i' };

  function needLine(item, now) {
    if (item.group === 'doc_edits') {
      return { glyph: '\u270E', tone: 'idle', text: item.short, age: formatAge(since(item.since, now)), command: item.command, item: item };
    }
    var held = item.group === 'held';
    return {
      glyph: held ? '\u23F8' : ICONS[item.icon] || '?',
      tone: held ? 'pause' : item.icon === 'urgent' ? 'bad' : 'warn',
      text: item.short + (held ? ' \u00B7 after the freeze' : ''),
      age: formatAge(since(item.since, now)), command: item.command, item: item
    };
  }

  /* Needs you as page.json orders it, filtered to one factory if asked. `count` leaves the doc
   * edits line out, as the You tile does; `more` is true when there are over three lines. */
  function needs(page, now, factory, live) {
    if (!readable(page, live, 'status/waiting.json')) return { unknown: true, top: [], all: [], count: null, more: false };
    var all = (page.needs_you || []).filter(function (i) {
      return factory === undefined || (i.group !== 'doc_edits' && i.factory === factory);
    });
    var lines = all.map(function (i) { return needLine(i, now); });
    var count = all.filter(function (i) { return i.group !== 'doc_edits'; }).length;
    return { unknown: false, top: lines.slice(0, TOP), all: lines, count: count, more: lines.length > TOP };
  }

  var CHECK_TONE = { verified: 'good', failed: 'bad', waiting: 'warn', unverifiable: 'warn' };

  /* Latest: releases, changes and announcements. When releases.json can't be read, `unknown`
   * says so and the other entries still show. */
  function latest(page, now, factory, live) {
    var unknown = !readable(page, live, 'status/releases.json');
    var all = (page.latest || []).filter(function (e) { return factory === undefined || e.factory === factory; });
    var lines = all.map(function (e) {
      var rel = e.type === 'release';
      return {
        glyph: rel ? '\u2191' : '\u2022', tone: rel ? CHECK_TONE[e.check] || 'warn' : 'idle',
        text: e.short + (rel && e.check === 'failed' ? ' \u00B7 failed' : rel && e.check === 'waiting' ? ' \u00B7 checking' : ''),
        age: formatAge(since(e.at, now)), entry: e
      };
    });
    return { unknown: unknown, top: lines.slice(0, TOP), all: lines, more: lines.length > TOP };
  }

  // --- health and the status line ------------------------------------------------------------

  /* The one list of health problems, of exactly five kinds: a tool or sign-in failing, an agent
   * silent past its limit, a status file that can't be read, every thread in use, a reading over
   * its 85% line. Incidents and failed releases are not among them. `live` adds what the page
   * itself couldn't read just now. */
  function healthProblems(page, now, live) {
    var h = page.health_inputs || {}, out = [];
    (h.tools_failing || []).forEach(function (t) {
      out.push({ kind: 'tool', text: t.name + ' failing since ' + formatAge(since(t.last_error_at, now)) + ' ago', source: t.source });
    });
    (h.agents || []).forEach(function (a) {
      var s = silentFor(a, now);
      if (s !== null) out.push({ kind: 'silent', text: a.role + ' silent for ' + formatAge(s), source: a.source });
    });
    var unreadable = {};
    (h.status_files || []).forEach(function (f) { if (!f.readable) unreadable[f.path] = true; });
    for (var p in live || {}) if (live[p] && live[p].readable === false) unreadable[p] = true;
    Object.keys(unreadable).sort().forEach(function (p) {
      if (live && live[p] && live[p].readable === true) return;  // readable again since the rebuild
      out.push({ kind: 'unreadable', text: p + " can't be read", source: p });
    });
    if (h.threads && h.threads.in_use >= h.threads.max) {
      out.push({ kind: 'threads', text: 'all ' + h.threads.max + ' threads in use', source: h.threads.source });
    }
    (h.readings || []).forEach(function (r) {
      (r.over || []).forEach(function (field) {
        out.push({ kind: 'reading', text: field + ' at ' + r[field] + '% on ' + r.role, source: r.source });
      });
    });
    return out;
  }

  /* One sentence for the health panel's top line; no brackets, so none can be left unbalanced. */
  function healthSentence(problems) {
    if (!problems.length) return 'No problems.';
    return plural(problems.length, 'problem', 'problems') + ': ' + problems.map(function (p) { return p.text; }).join('; ') + '.';
  }

  function activeFreezes(page, now) {
    return (page.freeze || []).filter(function (f) { var t = ms(f.ends_at); return t !== null && t > now; });
  }

  /* The status line, in the spec's order: an open incident always wins; then setup; then
   * health; else running normally. A freeze in force adds one line under it. */
  function statusLine(page, now, live) {
    var blocks = (page.blocks || []).map(function (b) { return { b: b, s: blockState(b, page, now, live) }; })
      .filter(function (x) { return !x.s.hidden; });
    var problems = healthProblems(page, now, live);
    var freezes = activeFreezes(page, now);
    var inc = blocks.filter(function (x) { return x.s.key === 'incident'; });
    var factories = blocks.filter(function (x) { return x.b.kind === 'factory'; });
    var setupNeeds = (page.needs_you || []).some(function (i) { return i.for === 'setup'; });
    var out;
    if (inc.length) {
      var key = inc[0].b.icons && inc[0].b.icons.incident && inc[0].b.icons.incident.key;
      out = { kind: 'incident', tone: 'bad', headline: inc[0].b.name + ': incident' + (key ? ' \u00B7 ' + key : ''), open: { type: 'factory', name: inc[0].b.name } };
    } else if (!factories.length || setupNeeds || factories.some(function (x) { return x.s.key === 'setup'; })) {
      out = { kind: 'setup', tone: 'info', headline: 'Setup incomplete', open: { type: 'needs' } };
    } else if (problems.length) {
      out = { kind: 'health', tone: 'warn', headline: 'Running \u00B7 ' + plural(problems.length, 'problem', 'problems'), open: { type: 'health' } };
    } else {
      out = { kind: 'normal', tone: 'good', headline: 'Running normally', open: null };
    }
    out.problems = problems.length;
    out.freezes = freezes;
    return out;
  }

  // --- ages ------------------------------------------------------------------------------------

  /* The header's "Updated" age: the oldest status file of any running factory. */
  function updated(page, now, live) {
    var oldest = null;
    (page.blocks || []).forEach(function (b) {
      if (b.kind !== 'factory' || blockState(b, page, now, live).key !== 'running') return;
      var seen = live && live[b.source];
      var w = seen && seen.readable ? seen.written_at : b.written_at;
      var a = since(w, now);
      if (a !== null && (oldest === null || a > oldest.age)) oldest = { age: a, name: b.name };
    });
    return oldest;
  }

  /* When a live source file is newer than the copy page.json was built from, the page shows
   * page.json's own age, so nobody mistakes its counts for current ones. */
  function pageAge(page, now, live) {
    var copies = {};
    ((page.health_inputs && page.health_inputs.status_files) || []).forEach(function (f) { copies[f.path] = f.written_at; });
    var newer = Object.keys(live || {}).filter(function (p) {
      var l = live[p];
      if (!l || !l.readable || !l.written_at) return false;
      var c = ms(copies[p]);
      return c === null || ms(l.written_at) > c;
    });
    if (!newer.length) return { stale: false, text: '' };
    return { stale: true, newer: newer.sort(), text: 'Updated ' + formatAge(since(page.written_at, now)) + ' ago' };
  }

  return {
    STATES: STATES, IDLE_RED: IDLE_RED, ENDED_SHOWN: ENDED_SHOWN, readable: readable,
    formatAge: formatAge, since: since, blockState: blockState, iconsShown: iconsShown,
    ring: ring, stageLevel: stageLevel, stuckLine: stuckLine,
    needs: needs, latest: latest, healthProblems: healthProblems, healthSentence: healthSentence,
    activeFreezes: activeFreezes, statusLine: statusLine, updated: updated, pageAge: pageAge
  };
});
