// Runs control-page/state.js under Node for test_state.py: reads [{fn, args}] as JSON on stdin and
// prints the results in order. state.js is loaded as the page loads it, a plain script.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const sandbox = { module: { exports: {} } };
sandbox.self = sandbox;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '..', '..', 'control-page', 'state.js'), 'utf8'), sandbox);
const S = sandbox.module.exports;
const cases = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map((c) => S[c.fn].apply(null, c.args))));
