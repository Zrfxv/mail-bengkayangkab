// Uji fungsi murni kuota di branding/custom.js. Jalankan: node scripts/tests/quota-ui.test.js
const vm = require('vm'), fs = require('fs'), assert = require('assert');
const ctx = { document: { documentElement: { classList: { toggle() {}, add() {} } }, readyState: 'complete', addEventListener() {}, getElementById() { return null; }, querySelector() { return null; } } };
ctx.window = ctx;
vm.runInNewContext(fs.readFileSync(__dirname + '/../../branding/custom.js', 'utf8'), ctx);
const t = ctx.__bkygTheme;
assert.strictEqual(t.quotaLevel(0), 'ok');
assert.strictEqual(t.quotaLevel(79.9), 'ok');
assert.strictEqual(t.quotaLevel(80), 'warn');
assert.strictEqual(t.quotaLevel(89), 'warn');
assert.strictEqual(t.quotaLevel(90), 'danger');
assert.strictEqual(t.quotaLevel(120), 'danger');
assert.strictEqual(t.quotaLevel(undefined), 'ok');
assert.strictEqual(t.fmtSize(512), '512 KB');
assert.strictEqual(t.fmtSize(1024), '1 MB');
assert.strictEqual(t.fmtSize(1.2 * 1024 * 1024), '1,2 GB');
assert.strictEqual(t.fmtSize(2 * 1024 * 1024), '2 GB');
assert.strictEqual(t.quotaText(1.2 * 1024 * 1024, 2 * 1024 * 1024, 60), '1,2 GB dari 2 GB (60%)');
assert.ok(/mulai penuh/.test(t.quotaText(1700000, 2097152, 81)));
assert.ok(/Hampir penuh/.test(t.quotaText(1900000, 2097152, 92)));
assert.ok(/penuh, hapus/.test(t.quotaText(2097152, 2097152, 100)));
console.log('ok');

// Peringatan kuota di panel admin (admin/app/static/app.js)
const pctx = { document: { addEventListener() {}, querySelectorAll() { return []; }, querySelector() { return null; } }, navigator: {} };
pctx.window = pctx;
vm.runInNewContext(fs.readFileSync(__dirname + '/../../admin/app/static/app.js', 'utf8'), pctx);
const q = pctx.__panelQuota.quotaBelowUsage;
assert.strictEqual(q('50', 'mb', 120), true);
assert.strictEqual(q('120', 'mb', 120), false);
assert.strictEqual(q('1', 'gb', 2000), true);
assert.strictEqual(q('2', 'gb', 2000), false);
assert.strictEqual(q('', 'mb', 120), false);
assert.strictEqual(q('1', 'unlimited', 120), false);
assert.strictEqual(q('50', 'mb', NaN), false);
console.log('ok panel');
