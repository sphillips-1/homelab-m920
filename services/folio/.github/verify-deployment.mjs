import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import { qbitSession } from '../downloader.mjs';

const required = [
  'FOLIO_PUBLIC_URL', 'FOLIO_AUTHENTIK_ISSUER', 'FOLIO_AUTHENTIK_CLIENT_ID',
  'FOLIO_AUTHENTIK_CLIENT_SECRET', 'FOLIO_QBIT_PASSWORD'
];
const missing = required.filter(name => !process.env[name]?.trim());
if (missing.length) throw new Error('Missing production settings: ' + missing.join(', '));

const publicUrl = new URL(process.env.FOLIO_PUBLIC_URL);
const issuer = new URL(process.env.FOLIO_AUTHENTIK_ISSUER);
assert.equal(publicUrl.protocol, 'https:', 'Folio needs a public HTTPS origin.');
assert.equal(publicUrl.href, publicUrl.origin + '/', 'Set FOLIO_PUBLIC_URL to the HTTPS origin only.');
assert.equal(issuer.protocol, 'https:', 'The authentik issuer must use HTTPS.');
assert.ok(issuer.pathname.endsWith('/'), 'Use the exact issuer from authentik, including its trailing slash.');

function request(url, options = {}) {
  return fetch(url, { ...options, redirect: 'manual', signal: AbortSignal.timeout(8000) });
}

const discovery = await request(new URL('.well-known/openid-configuration', issuer));
assert.ok(discovery.ok, 'Authentik discovery did not respond successfully.');
const metadata = await discovery.json();
assert.equal(metadata.issuer, issuer.href, 'Authentik discovery returned a different issuer.');
assert.ok(metadata.id_token_signing_alg_values_supported?.includes('RS256'), 'Enable RS256 signing for the authentik provider.');
for (const key of ['authorization_endpoint', 'token_endpoint', 'jwks_uri']) {
  assert.equal(new URL(metadata[key]).protocol, 'https:', 'Authentik endpoints must use HTTPS.');
}

async function waitFor(url) {
  for (let attempt = 0; attempt < 12; attempt++) {
    const response = await request(url).catch(() => null);
    if (response?.ok) return response;
    await response?.body?.cancel();
    if (attempt < 11) await delay(2500);
  }
  throw new Error('Service did not become ready at ' + url.origin);
}

if (process.argv[2] === 'preflight') {
  console.log('Production settings and authentik discovery verified.');
} else if (process.argv[2] === 'live') {
  const auth = await waitFor(new URL('/api/auth', publicUrl));
  const state = await auth.json();
  assert.ok(state.authentik && !state.setup && !state.authenticated, 'Folio is not enforcing authentik sign-in.');
  const signIn = await request(new URL('/api/auth/authentik', publicUrl));
  assert.equal(signIn.status, 303, 'Folio did not initiate authentik sign-in.');
  const redirect = new URL(signIn.headers.get('location'), publicUrl);
  assert.equal(redirect.origin + redirect.pathname, metadata.authorization_endpoint, 'Folio did not redirect to authentik.');
  assert.equal(redirect.searchParams.get('client_id'), process.env.FOLIO_AUTHENTIK_CLIENT_ID, 'The authentik client ID does not match.');
  assert.equal(redirect.searchParams.get('redirect_uri'), new URL('/api/auth/authentik/callback', publicUrl).href, 'Unexpected callback URL.');
  assert.equal(redirect.searchParams.get('code_challenge_method'), 'S256', 'The authentik sign-in request omitted PKCE.');

  const adminScope = process.env.FOLIO_AUTHENTIK_ADMIN_SCOPE;
  if (adminScope) {
    assert.ok(redirect.searchParams.get('scope')?.split(' ').includes(adminScope), 'Folio sign-in omitted the admin scope.');
    assert.ok(metadata.scopes_supported?.includes(adminScope), 'Authentik discovery omitted the Folio admin scope.');
  }

  const webUi = new URL('http://127.0.0.1:6271/');
  await (await waitFor(webUi)).body?.cancel();
  const username = process.env.FOLIO_QBIT_USER || 'admin';
  const password = process.env.FOLIO_QBIT_PASSWORD;

  async function login(user, secret) {
    const response = await request(new URL('api/v2/auth/login', webUi), {
      method: 'POST',
      headers: { Referer: webUi.href },
      body: new URLSearchParams({ username: user, password: secret })
    });
    return qbitSession(response);
  }

  function docker(...args) {
    try {
      return execFileSync('docker', args, { encoding: 'utf8', timeout: 10000, stdio: ['ignore', 'pipe', 'pipe'] }).trim();
    } catch {
      throw new Error('Could not read dedicated qBittorrent startup state from Docker.');
    }
  }

  let cookie = await login(username, password);
  if (!cookie) {
    const container = docker('compose', '--project-name', 'folio', '-f', 'compose.yaml', '-f', 'compose.m920.yaml', 'ps', '-q', 'qbittorrent');
    assert.match(container, /^[a-f0-9]{12,64}$/, 'Could not identify the dedicated qBittorrent container.');
    const started = docker('inspect', '--format', '{{.State.StartedAt}}', container);
    const logs = docker('logs', '--since', started, container);
    const temporary = [...logs.matchAll(/A temporary password is provided for this session:\s*(\S+)/g)].at(-1)?.[1];
    assert.ok(temporary, 'qBittorrent rejected the configured credentials and reported no temporary password.');
    const initialCookie = await login('admin', temporary);
    assert.ok(initialCookie, 'qBittorrent rejected its temporary password.');
    const update = await request(new URL('api/v2/app/setPreferences', webUi), {
      method: 'POST',
      headers: { Referer: webUi.href, Cookie: initialCookie },
      body: new URLSearchParams({ json: JSON.stringify({ web_ui_username: username, web_ui_password: password }) })
    });
    assert.ok(update.ok, 'Could not set the initial qBittorrent credentials.');
    await update.body?.cancel();
    cookie = await login(username, password);
    assert.ok(cookie, 'qBittorrent rejected the newly configured credentials.');
  }
  const logout = await request(new URL('api/v2/auth/logout', webUi), {
    method: 'POST', headers: { Referer: webUi.href, Cookie: cookie }
  });
  await logout.body?.cancel();
  console.log('Folio requires authentik and starts a valid sign-in request. qBittorrent credentials verified.');
} else {
  throw new Error('Use preflight or live.');
}
