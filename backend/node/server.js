/**
 * PERSEPHONE Scientific API Gateway (Node.js)
 * Manages static dashboard assets, logging persistence, and proxies heavy
 * scientific computations to the Python SCR (Scientific Compute Runtime).
 */

import http from 'http';
import crypto from 'crypto';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const PORT = Number(process.env.PERSEPHONE_GATEWAY_PORT || 3000);
// Loopback by default, so patient records and audit logs are not served to the network. Containers set 0.0.0.0.
const HOST = process.env.PERSEPHONE_GATEWAY_HOST || '127.0.0.1';
// Largest request body accepted, in bytes. A recommendation log is a few kilobytes.
const MAX_BODY_BYTES = Number(process.env.PERSEPHONE_MAX_BODY_BYTES || 2 * 1024 * 1024);

// Resolve paths relative to workspace root (2 levels up from backend/node)
const WORKSPACE_ROOT = path.resolve(path.join(__dirname, '..', '..'));
const PUBLIC_DIR = path.join(WORKSPACE_ROOT, 'frontend', 'apps', 'dashboard');
const AUDIT_DIR = path.join(WORKSPACE_ROOT, 'audit');

const PYTHON_SCR_HOST = process.env.PERSEPHONE_SCR_HOST_FOR_GATEWAY || '127.0.0.1';
const PYTHON_SCR_PORT = Number(process.env.PERSEPHONE_SCR_PORT || 5000);
const REQUIRE_AUTH = ['1', 'true', 'TRUE', 'yes'].includes(String(process.env.PERSEPHONE_REQUIRE_AUTH || '0').trim());
const ALLOW_PRIVATE_BRIDGE_NOAUTH = ['1', 'true', 'TRUE', 'yes'].includes(String(process.env.PERSEPHONE_ALLOW_PRIVATE_BRIDGE_NOAUTH || '0').trim());

function getAuthSecret() {
  const envSecret = String(process.env.PERSEPHONE_AUTH_SECRET || '').trim();
  if (envSecret) return envSecret;
  const secretFile = String(process.env.PERSEPHONE_AUTH_SECRET_FILE || '').trim();
  if (secretFile && fs.existsSync(secretFile)) {
    const val = fs.readFileSync(secretFile, 'utf8').trim();
    if (val) return val;
  }
  return '';
}

export function verifyBearerToken(authHeader, secret) {
  if (!authHeader || !String(authHeader).toLowerCase().startsWith('bearer ')) {
    return { valid: false, status: 401, reason: 'Authorization header must use Bearer scheme.' };
  }
  const token = String(authHeader).slice(7).trim();
  const parts = token.split('.');
  if (parts.length !== 3 || parts[0] !== 'persephone_tok') {
    return { valid: false, status: 401, reason: 'Malformed session token.' };
  }
  const [, payloadB64, sigB64] = parts;
  if (!secret) {
    // Allow upstream SCR to verify signature when gateway has no shared secret copy.
    return { valid: true, deferredToScr: true };
  }
  const expectedSig = crypto.createHmac('sha256', secret).update(payloadB64).digest();
  let providedSig;
  try {
    providedSig = Buffer.from(sigB64, 'base64url');
  } catch (_) {
    return { valid: false, status: 401, reason: 'Invalid base64url signature in session token.' };
  }
  if (providedSig.length !== expectedSig.length || !crypto.timingSafeEqual(expectedSig, providedSig)) {
    return { valid: false, status: 401, reason: 'Session token signature verification failed.' };
  }
  let claims;
  try {
    claims = JSON.parse(Buffer.from(payloadB64, 'base64url').toString('utf8'));
  } catch (_) {
    return { valid: false, status: 401, reason: 'Invalid token payload JSON.' };
  }
  const now = Math.floor(Date.now() / 1000);
  if (Number(claims.exp || 0) < now) {
    return { valid: false, status: 401, reason: 'Session token has expired.' };
  }
  return { valid: true, claims };
}

export function mintGatewayToken(actorId = 'gateway-local-workstation', role = 'researcher', scopes = ['*'], ttlSeconds = 300) {
  const secret = getAuthSecret();
  if (!secret) return null;
  const now = Math.floor(Date.now() / 1000);
  const payload = {
    exp: now + ttlSeconds,
    iat: now,
    jti: crypto.randomBytes(12).toString('hex'),
    role,
    scopes,
    sub: actorId
  };
  const payloadB64 = Buffer.from(JSON.stringify(payload), 'utf8').toString('base64url');
  const sigB64 = crypto.createHmac('sha256', secret).update(payloadB64).digest('base64url');
  return `persephone_tok.${payloadB64}.${sigB64}`;
}

function isLoopbackReq(req) {
  const ip = String(req.socket?.remoteAddress || '');
  return ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(ip);
}

function isTrustedLocalOrigin(req) {
  if (isLoopbackReq(req)) return true;
  if (!ALLOW_PRIVATE_BRIDGE_NOAUTH) return false;
  const raw = String(req.socket?.remoteAddress || '').replace(/^::ffff:/, '');
  return /^172\.(1[6-9]|2\d|3[01])\./.test(raw) || /^192\.168\./.test(raw) || /^10\./.test(raw);
}

const SECURITY_HEADERS = {
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'no-referrer',
  // Scripts only from this server and the two pinned libraries, no inline script; fonts from Google Fonts.
  'Content-Security-Policy': "default-src 'self'; script-src 'self' https://unpkg.com https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
};

// IDs become file names, so only plain characters are kept; anything else gets a generated name.
export function safeId(value, prefix = '') {
  const text = value === undefined || value === null ? '' : String(value);
  return /^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}$/.test(text) ? text : `${prefix}${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

// Reads a JSON body no larger than MAX_BODY_BYTES. Calls back with (error, data).
function readJsonBody(req, done) {
  let size = 0;
  const chunks = [];
  let finished = false;
  req.on('data', (chunk) => {
    if (finished) return;
    size += chunk.length;
    if (size > MAX_BODY_BYTES) {
      finished = true;
      done({ status: 413, message: `Request body is larger than ${MAX_BODY_BYTES} bytes.` });
      req.destroy();
      return;
    }
    chunks.push(chunk);
  });
  req.on('end', () => {
    if (finished) return;
    finished = true;
    try {
      done(null, JSON.parse(Buffer.concat(chunks).toString('utf8')));
    } catch (err) {
      done({ status: 400, message: 'Body is not valid JSON.' });
    }
  });
}

// Saves one audit log entry under audit/<kind>/<date>/, with a file name that cannot leave that folder.
function saveAuditLog(req, res, kind, idField, prefix, invalidMessage) {
  readJsonBody(req, (error, data) => {
    if (error || data === null || typeof data !== 'object' || Array.isArray(data)) {
      res.writeHead(error ? error.status : 400, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: error ? error.message : invalidMessage }));
      return;
    }
    const dateStr = new Date().toISOString().split('T')[0];
    const dir = path.join(AUDIT_DIR, kind, dateStr);
    fs.mkdirSync(dir, { recursive: true });
    const filePath = path.join(dir, `${prefix}${safeId(data[idField])}.json`);
    // An audit trail is append-only, so an existing entry is never overwritten.
    fs.writeFile(filePath, JSON.stringify(data, null, 2), { flag: 'wx' }, (err) => {
      if (err) {
        const exists = err.code === 'EEXIST';
        res.writeHead(exists ? 409 : 500, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: exists ? 'An entry with this ID already exists.' : 'The log entry could not be saved.' }));
        return;
      }
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ success: true, path: path.relative(WORKSPACE_ROOT, filePath) }));
    });
  });
}

const MIME_TYPES = {
  '.html': 'text/html',
  '.css': 'text/css',
  '.js': 'application/javascript',
  '.json': 'application/json',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.svg': 'image/svg+xml'
};

function findJsonFiles(dir, fileList = []) {
  if (!fs.existsSync(dir)) return fileList;
  const files = fs.readdirSync(dir);
  for (const file of files) {
    const filePath = path.join(dir, file);
    const stat = fs.statSync(filePath);
    if (stat.isDirectory()) {
      findJsonFiles(filePath, fileList);
    } else if (file.endsWith('.json')) {
      fileList.push(filePath);
    }
  }
  return fileList;
}

// Zero-dependency HTTP proxy client
function proxyRequestToSCR(req, res, path) {
  const headers = { ...req.headers, host: `${PYTHON_SCR_HOST}:${PYTHON_SCR_PORT}` };
  if (!headers.authorization && !REQUIRE_AUTH && isTrustedLocalOrigin(req)) {
    const svcToken = mintGatewayToken('gateway-local-workstation', 'researcher', ['*']);
    if (svcToken) {
      headers.authorization = `Bearer ${svcToken}`;
    }
  }
  const options = {
    hostname: PYTHON_SCR_HOST,
    port: PYTHON_SCR_PORT,
    path: path,
    method: req.method,
    headers,
    // Evidence runs with a local model can take minutes; anything longer is reported as an error.
    timeout: Number(process.env.PERSEPHONE_SCR_TIMEOUT_MS || 15 * 60 * 1000)
  };

  const proxyReq = http.request(options, (proxyRes) => {
    res.writeHead(proxyRes.statusCode, proxyRes.headers);
    proxyRes.pipe(res);
  });

  proxyReq.on('timeout', () => {
    proxyReq.destroy(new Error('The Scientific Compute Runtime took too long to answer.'));
  });

  proxyReq.on('error', (err) => {
    if (res.headersSent) {
      res.end();
      return;
    }
    console.error(`[GATEWAY ERROR] SCR connection refused on port ${PYTHON_SCR_PORT}:`, err.message);
    res.writeHead(502, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({
      error: 'Scientific Compute Runtime (SCR) is offline.',
      details: err.message
    }));
  });

  req.pipe(proxyReq);
}

const server = http.createServer((req, res) => {
  for (const [name, value] of Object.entries(SECURITY_HEADERS)) res.setHeader(name, value);
  let parsedUrl;
  try {
    parsedUrl = new URL(req.url, 'http://gateway.local');
  } catch (err) {
    res.writeHead(400, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ error: 'Malformed URL.' }));
    return;
  }
  const pathname = parsedUrl.pathname;

  console.log(`[GATEWAY] ${req.method} ${pathname}`);

  // Enforce gateway-level auth for all API routes except health liveness
  if (pathname.startsWith('/api/') && pathname !== '/api/v1/python/health' && pathname !== '/api/health') {
    const authHeader = req.headers.authorization;
    const secret = getAuthSecret();
    if (authHeader) {
      const check = verifyBearerToken(authHeader, secret);
      if (!check.valid) {
        res.writeHead(check.status || 401, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: check.reason }));
        return;
      }
      // Gateway-local endpoints require secret-verified token when PERSEPHONE_REQUIRE_AUTH=1
      if (!pathname.startsWith('/api/v1/python/') && REQUIRE_AUTH && check.deferredToScr) {
        res.writeHead(401, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ error: 'PERSEPHONE_AUTH_SECRET must be configured on gateway when PERSEPHONE_REQUIRE_AUTH=1.' }));
        return;
      }
    } else if (REQUIRE_AUTH || !isTrustedLocalOrigin(req)) {
      res.writeHead(401, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'Authentication required on API gateway. Supply Authorization: Bearer <token>.' }));
      return;
    }
  }

  // Proxy SCR routes
  if (pathname.startsWith('/api/v1/python/')) {
    proxyRequestToSCR(req, res, pathname + parsedUrl.search);
    return;
  }


  // GET /api/recommendations
  if (pathname === '/api/recommendations' && req.method === 'GET') {
    const recsDir = path.join(AUDIT_DIR, 'recommendations');
    const files = findJsonFiles(recsDir);
    const recommendations = [];

    for (const file of files) {
      try {
        const content = fs.readFileSync(file, 'utf8');
        recommendations.push(JSON.parse(content));
      } catch (err) {
        console.error(`[ERROR] Failed to parse: ${file}`, err);
      }
    }

    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(recommendations));
    return;
  }

  // GET /api/recommendations/:id
  if (pathname.startsWith('/api/recommendations/') && req.method === 'GET') {
    const recId = pathname.substring('/api/recommendations/'.length);
    const recsDir = path.join(AUDIT_DIR, 'recommendations');
    const files = findJsonFiles(recsDir);
    let found = null;

    for (const file of files) {
      try {
        const content = JSON.parse(fs.readFileSync(file, 'utf8'));
        if (content.recommendationId === recId) {
          found = content;
          break;
        }
      } catch (err) {}
    }

    if (found) {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(found));
    } else {
      res.writeHead(404, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'Recommendation not found' }));
    }
    return;
  }

  // GET /api/patients/:id/history
  if (pathname.startsWith('/api/patients/') && pathname.endsWith('/history') && req.method === 'GET') {
    const parts = pathname.split('/');
    const patientId = parts[3];
    const recsDir = path.join(AUDIT_DIR, 'recommendations');
    const files = findJsonFiles(recsDir);
    const history = [];

    for (const file of files) {
      try {
        const content = JSON.parse(fs.readFileSync(file, 'utf8'));
        if (content.patientId === patientId) {
          history.push(content);
        }
      } catch (err) {}
    }

    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(history));
    return;
  }

  // GET /api/features/registry
  if (pathname === '/api/features/registry' && req.method === 'GET') {
    const filePath = path.join(WORKSPACE_ROOT, 'datasets', 'registry', 'datasets.json');
    if (fs.existsSync(filePath)) {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(fs.readFileSync(filePath, 'utf8'));
    } else {
      res.writeHead(404, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'Datasets registry file not found' }));
    }
    return;
  }

  // GET /api/features/cohorts
  if (pathname === '/api/features/cohorts' && req.method === 'GET') {
    const filePath = path.join(WORKSPACE_ROOT, 'datasets', 'features', 'tcga_ovarian_cohort.json');
    if (fs.existsSync(filePath)) {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(fs.readFileSync(filePath, 'utf8'));
    } else {
      res.writeHead(404, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'Ovarian cohort feature store file not found' }));
    }
    return;
  }

  // GET /api/features/cell-lines
  if (pathname === '/api/features/cell-lines' && req.method === 'GET') {
    const filePath = path.join(WORKSPACE_ROOT, 'datasets', 'features', 'ccle_reference_lines.json');
    if (fs.existsSync(filePath)) {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(fs.readFileSync(filePath, 'utf8'));
    } else {
      res.writeHead(404, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ error: 'Cell line features file not found' }));
    }
    return;
  }

  // POST /api/recommendations (save log)
  if (pathname === '/api/recommendations' && req.method === 'POST') {
    saveAuditLog(req, res, 'recommendations', 'recommendationId', 'rec_', 'Invalid recommendation log payload');
    return;
  }

  // POST /api/sessions (save log)
  if (pathname === '/api/sessions' && req.method === 'POST') {
    saveAuditLog(req, res, 'sessions', 'sessionId', 'session_', 'Invalid session log payload');
    return;
  }

  // POST /api/events (save log)
  if (pathname === '/api/events' && req.method === 'POST') {
    saveAuditLog(req, res, 'events', 'eventId', 'event_', 'Invalid event log payload');
    return;
  }

  // Default: static files, only from inside the dashboard folder.
  if (req.method !== 'GET' && req.method !== 'HEAD') {
    res.writeHead(405, { 'Content-Type': 'application/json', Allow: 'GET, HEAD' });
    res.end(JSON.stringify({ error: 'Method not allowed.' }));
    return;
  }
  let requested;
  try {
    requested = decodeURIComponent(pathname === '/' ? '/index.html' : pathname);
  } catch (err) {
    res.writeHead(400, { 'Content-Type': 'text/plain' });
    res.end('Bad request');
    return;
  }
  const filePath = path.resolve(PUBLIC_DIR, '.' + requested);
  const hidden = new Set(['server.js', 'Dockerfile']);
  if (!filePath.startsWith(PUBLIC_DIR + path.sep) || requested.includes('\0') || hidden.has(path.basename(filePath))) {
    res.writeHead(404, { 'Content-Type': 'text/html' });
    res.end('<h1>404 Not Found</h1>', 'utf-8');
    return;
  }
  const extname = path.extname(filePath);
  const contentType = MIME_TYPES[extname] || 'application/octet-stream';

  fs.readFile(filePath, (error, content) => {
    if (error) {
      if (error.code === 'ENOENT') {
        res.writeHead(404, { 'Content-Type': 'text/html' });
        res.end('<h1>404 Not Found</h1>', 'utf-8');
      } else if (error.code === 'EISDIR') {
        res.writeHead(404, { 'Content-Type': 'text/html' });
        res.end('<h1>404 Not Found</h1>', 'utf-8');
      } else {
        res.writeHead(500, { 'Content-Type': 'text/plain' });
        res.end('Server error');
      }
    } else {
      res.writeHead(200, { 'Content-Type': contentType });
      res.end(content, 'utf-8');
    }
  });
});

export function startServer() {
  server.listen(PORT, HOST, () => {
    console.log(`[GATEWAY] API Gateway server listening on http://${HOST}:${PORT}`);
  });
}

// Execute if run directly
if (process.argv[1] && process.argv[1].endsWith('server.js')) {
  startServer();
}
