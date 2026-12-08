import { randomBytes } from 'node:crypto';
import * as oidc from 'openid-client';

const flowAge = 600;
const adminScope = process.env.FOLIO_AUTHENTIK_ADMIN_SCOPE;
const trustedScope = process.env.FOLIO_AUTHENTIK_TRUSTED_SCOPE;
const callbackPath = '/api/auth/authentik/callback';

export function authentik(db, error) {
  const {
    FOLIO_AUTHENTIK_ISSUER: issuer,
    FOLIO_AUTHENTIK_CLIENT_ID: clientId,
    FOLIO_AUTHENTIK_CLIENT_SECRET: clientSecret,
    FOLIO_AUTHENTIK_OWNER_SUBJECT: ownerSubject,
    FOLIO_PUBLIC_URL: publicUrl
  } = process.env;
  if (![issuer, clientId, clientSecret, ownerSubject].some(Boolean)) return null;
  if (![issuer, clientId, clientSecret, publicUrl].every(Boolean)) {
    throw new Error('Set FOLIO_AUTHENTIK_ISSUER, FOLIO_AUTHENTIK_CLIENT_ID, FOLIO_AUTHENTIK_CLIENT_SECRET and FOLIO_PUBLIC_URL to enable authentik.');
  }
  const provider = new URL(issuer);
  const site = new URL(publicUrl);
  if (provider.protocol !== 'https:' || provider.username || provider.password || provider.search || provider.hash ||
      site.protocol !== 'https:' || site.pathname !== '/' || site.search || site.hash || site.username || site.password) {
    throw new Error('Use an HTTPS authentik issuer and an HTTPS Booksnatch public origin.');
  }
  const redirectUri = new URL(callbackPath, site);
  const scope = JSON.stringify([provider.href, clientId, clientSecret, ownerSubject ?? '']);

  db.exec(`
    CREATE TABLE IF NOT EXISTS authentik_flows (
      browser TEXT PRIMARY KEY, state TEXT NOT NULL, nonce TEXT NOT NULL,
      verifier TEXT NOT NULL, expires INTEGER NOT NULL
    );
  `);
  const takeFlow = db.prepare('DELETE FROM authentik_flows WHERE browser = ? RETURNING *');
  let discovery;

  function configuration() {
    discovery ??= oidc.discovery(provider, clientId, { id_token_signed_response_alg: 'RS256' },
      oidc.ClientSecretPost(clientSecret), { timeout: 8, execute: [oidc.enableNonRepudiationChecks] })
      .catch(problem => {
        discovery = undefined;
        throw problem;
      });
    return discovery;
  }

  function cookie(value, age) {
    return `__Host-folio_oidc=${value}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${age}`;
  }

  function redirect(res, url, cookies) {
    res.writeHead(303, { Location: url, 'Set-Cookie': cookies }).end();
  }

  async function handle(req, res, pathname, startSession) {
    if (req.method !== 'GET') throw error(405, 'Method unavailable.');
    if (req.headers.host?.toLowerCase() !== site.host) {
      throw error(400, 'Open Booksnatch at its configured public address to use authentik.');
    }
    const browser = /(?:^|;\s*)__Host-folio_oidc=([0-9a-f]{64})(?:;|$)/.exec(req.headers.cookie ?? '')?.[1];
    if (pathname === '/api/auth/authentik') {
      try {
        const config = await configuration();
        const verifier = oidc.randomPKCECodeVerifier();
        const state = oidc.randomState();
        const nonce = oidc.randomNonce();
        const authorization = oidc.buildAuthorizationUrl(config, {
          scope: ['openid', adminScope, trustedScope].filter(Boolean).join(' '),
          response_type: 'code',
          redirect_uri: redirectUri.href,
          code_challenge: await oidc.calculatePKCECodeChallenge(verifier),
          code_challenge_method: 'S256',
          state,
          nonce
        });
        const now = Date.now();
        db.prepare('DELETE FROM authentik_flows WHERE expires <= ?').run(now);
        if (browser) takeFlow.get(browser);
        if (db.prepare('SELECT count(*) AS count FROM authentik_flows').get().count >= 1000) {
          return redirect(res, '/?sso=busy', cookie('', 0));
        }
        const current = randomBytes(32).toString('hex');
        db.prepare('INSERT INTO authentik_flows VALUES (?, ?, ?, ?, ?)')
          .run(current, state, nonce, verifier, now + flowAge * 1000);
        return redirect(res, authorization.href, cookie(current, flowAge));
      } catch {
        return redirect(res, '/?sso=unavailable', cookie('', 0));
      }
    }
    if (pathname !== callbackPath) throw error(404, 'Page unavailable.');
    const flow = browser && takeFlow.get(browser);
    const clear = cookie('', 0);
    if (!flow || flow.expires <= Date.now()) return redirect(res, '/?sso=failed', clear);
    try {
      const currentUrl = new URL(redirectUri);
      currentUrl.search = new URL(req.url, site).search;
      const tokens = await oidc.authorizationCodeGrant(await configuration(), currentUrl, {
        pkceCodeVerifier: flow.verifier,
        expectedState: flow.state,
        expectedNonce: flow.nonce
      });
      const identity = tokens.claims();
      if (!identity?.sub || (ownerSubject && identity.sub !== ownerSubject)) {
        return redirect(res, '/?sso=denied', clear);
      }
      return redirect(res, '/', [clear, startSession(req,
        Boolean(ownerSubject) || Boolean(adminScope && identity.folio_admin === true),
        Boolean(trustedScope && identity.folio_trusted === true), provider.href + ':' + identity.sub)]);
    } catch {
      return redirect(res, '/?sso=failed', clear);
    }
  }

  return { handle, scope, origin: site.origin, hostname: site.hostname };
}
