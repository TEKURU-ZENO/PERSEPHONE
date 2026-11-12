/**
 * Gateway security: log file names cannot leave the audit folder, static files cannot leave the
 * dashboard folder, oversized bodies are refused, and security headers are sent.
 */

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { safeId } from '../../backend/node/server.js';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const GATEWAY = 'http://127.0.0.1:3000';

export async function run() {
  console.log('  Running gateway-security.test.js...');

  // File names come only from plain IDs.
  assert.strictEqual(safeId('rec-123_A.v2'), 'rec-123_A.v2');
  for (const bad of ['../../etc/passwd', '..', '.hidden', 'a/b', 'a\\b', '', null, undefined, 'x'.repeat(200)]) {
    const id = safeId(bad);
    assert.ok(/^[0-9]+_[a-z0-9]+$/.test(id), `unsafe ID ${JSON.stringify(bad)} should be replaced, got ${id}`);
  }

  const escapeId = `../../../gateway_security_probe_${Date.now()}`;
  const res = await fetch(`${GATEWAY}/api/events`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ eventId: escapeId, kind: 'security-test' }),
  });
  assert.strictEqual(res.status, 200);
  const saved = await res.json();
  const savedPath = path.resolve(ROOT, saved.path);
  try {
    assert.ok(savedPath.startsWith(path.join(ROOT, 'audit', 'events') + path.sep), `log written outside audit/events: ${saved.path}`);
    assert.ok(!fs.existsSync(path.join(ROOT, path.basename(escapeId) + '.json')));
  } finally {
    fs.rmSync(savedPath, { force: true });
  }

  for (const probe of ['/..%2f..%2fpackage.json', '/%2e%2e/%2e%2e/package.json', '/server.js', '/Dockerfile']) {
    const r = await fetch(GATEWAY + probe);
    assert.strictEqual(r.status, 404, `${probe} should not be served`);
  }

  const big = await fetch(`${GATEWAY}/api/events`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ eventId: 'too-big', pad: 'x'.repeat(3 * 1024 * 1024) }),
  }).catch((err) => ({ status: 'connection closed', err }));
  assert.ok(big.status === 413 || big.status === 'connection closed', `oversized body should be refused, got ${big.status}`);

  const page = await fetch(`${GATEWAY}/`);
  assert.strictEqual(page.status, 200);
  assert.strictEqual(page.headers.get('x-content-type-options'), 'nosniff');
  assert.ok((page.headers.get('content-security-policy') || '').includes("frame-ancestors 'none'"));

  console.log('  ✔ gateway-security.test.js passed');
}
