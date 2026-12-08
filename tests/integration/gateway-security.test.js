/**
 * Gateway security: log file names cannot leave the audit folder, static files cannot leave the
 * dashboard folder, oversized bodies are refused, and security headers are sent.
 */

import assert from 'assert';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
import { safeId, verifyBearerToken, mintGatewayToken } from '../../backend/node/server.js';
import { spawn } from 'child_process';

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

  // Invariant 12: Gateway token minting/verification & PERSEPHONE_REQUIRE_AUTH=1 enforcement
  const testSecret = 'ci-gateway-hmac-secret-test-1234';
  const prevSecret = process.env.PERSEPHONE_AUTH_SECRET;
  process.env.PERSEPHONE_AUTH_SECRET = testSecret;
  try {
    const tok = mintGatewayToken('ci-gw-tester', 'researcher', ['CASE-1']);
    assert.ok(tok && tok.startsWith('persephone_tok.'));
    const goodCheck = verifyBearerToken(`Bearer ${tok}`, testSecret);
    assert.strictEqual(goodCheck.valid, true);
    assert.strictEqual(goodCheck.claims.sub, 'ci-gw-tester');
    const badCheck = verifyBearerToken(`Bearer ${tok}tampered`, testSecret);
    assert.strictEqual(badCheck.valid, false);
  } finally {
    if (prevSecret === undefined) delete process.env.PERSEPHONE_AUTH_SECRET;
    else process.env.PERSEPHONE_AUTH_SECRET = prevSecret;
  }

  // Ephemeral auth-strict gateway instance must return 401 when unauthenticated
  const authPort = 39871;
  const authGw = spawn(process.execPath, [path.join(ROOT, 'backend', 'node', 'server.js')], {
    env: {
      ...process.env,
      PERSEPHONE_GATEWAY_HOST: '127.0.0.1',
      PERSEPHONE_GATEWAY_PORT: String(authPort),
      PERSEPHONE_REQUIRE_AUTH: '1',
      PERSEPHONE_AUTH_SECRET: testSecret,
    },
    stdio: 'ignore',
  });
  try {
    let ready = false;
    for (let i = 0; i < 20; i++) {
      try {
        const probe = await fetch(`http://127.0.0.1:${authPort}/`);
        if (probe.status === 200) { ready = true; break; }
      } catch (_) {}
      await new Promise((r) => setTimeout(r, 150));
    }
    assert.ok(ready, 'Auth-strict test gateway failed to start');
    const unauthRecs = await fetch(`http://127.0.0.1:${authPort}/api/recommendations`);
    assert.strictEqual(unauthRecs.status, 401);
    const forgedRecs = await fetch(`http://127.0.0.1:${authPort}/api/recommendations`, {
      headers: { Authorization: 'Bearer persephone_tok.e30.invalid' },
    });
    assert.strictEqual(forgedRecs.status, 401);
  } finally {
    authGw.kill();
  }

  console.log('  ✔ gateway-security.test.js passed');
}
