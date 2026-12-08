import { createHash, randomBytes, scrypt, timingSafeEqual } from 'node:crypto';
import { promisify } from 'node:util';
import { authentik } from './authentik.mjs';

const derive = promisify(scrypt);
const sessionAge = 7 * 24 * 60 * 60;
const digest = value => createHash('sha256').update(value).digest('hex');

export function auth(db, readBody, json, error) {
  db.exec(`
    CREATE TABLE IF NOT EXISTS owner (
      id INTEGER PRIMARY KEY CHECK(id = 1),
      username TEXT NOT NULL, salt TEXT NOT NULL, password TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sessions (
      token TEXT PRIMARY KEY, expires INTEGER NOT NULL
    );
  `);
  if (!db.prepare("PRAGMA table_info(sessions)").all().some(column => column.name === 'admin')) {
    db.exec('ALTER TABLE sessions ADD COLUMN admin INTEGER NOT NULL DEFAULT 0');
  }
  const columns = db.prepare('PRAGMA table_info(sessions)').all();
  if (!columns.some(column => column.name === 'trusted')) db.exec('ALTER TABLE sessions ADD COLUMN trusted INTEGER NOT NULL DEFAULT 0');
  if (!columns.some(column => column.name === 'actor')) db.exec('ALTER TABLE sessions ADD COLUMN actor TEXT');
  const sso = authentik(db, error);
  const sessionKey = value => digest(sso ? sso.scope + ':' + value : value);
  const deleteSession = db.prepare('DELETE FROM sessions WHERE token = ?');
  const owner = db.prepare('SELECT * FROM owner WHERE id = 1');
  const validSession = db.prepare('SELECT admin, trusted, actor FROM sessions WHERE token = ? AND expires > ?');
  let attempts = 0;
  let resetAt = 0;

  function token(req) {
    return /(?:^|;\s*)folio_session=([0-9a-f]{64})(?:;|$)/.exec(req.headers.cookie ?? '')?.[1];
  }

  function session(req) {
    const value = token(req);
    return value ? validSession.get(sessionKey(value), Date.now()) : undefined;
  }

  function signedIn(req) {
    return Boolean(session(req));
  }

  function isAdmin(req) {
    return session(req)?.admin === 1;
  }

  function role(req) {
    const current = session(req);
    return current?.admin ? 'admin' : current?.trusted ? 'trusted' : current ? 'requester' : null;
  }

  function actor(req) {
    return session(req)?.actor ?? null;
  }

  function sessionCookie(value, age) {
    const secure = sso || process.env.FOLIO_SECURE_COOKIE === '1' ? '; Secure' : '';
    return `folio_session=${value}; Path=/; HttpOnly; SameSite=Strict; Max-Age=${age}${secure}`;
  }

  function startSession(req, admin = false, trusted = false, subject = 'local-owner') {
    const previous = token(req);
    if (previous) deleteSession.run(sessionKey(previous));
    const now = Date.now();
    const value = randomBytes(32).toString('hex');
    db.prepare('DELETE FROM sessions WHERE expires <= ?').run(now);
    db.prepare('INSERT INTO sessions (token, expires, admin, trusted, actor) VALUES (?, ?, ?, ?, ?)')
      .run(sessionKey(value), now + sessionAge * 1000, +admin, +trusted, digest(subject));
    return sessionCookie(value, sessionAge);
  }

  async function handle(req, res, pathname) {
    if (req.method === 'GET' && pathname === '/api/auth') {
      return json(res, { setup: !sso && !owner.get(), authenticated: signedIn(req), role: role(req), authentik: Boolean(sso), authentikOrigin: sso?.origin, sourcesAdmin: isAdmin(req), storageAdmin: process.env.FOLIO_ADMIN_STORAGE === '1' && isAdmin(req) });
    }
    if (sso && (pathname === '/api/auth/authentik' || pathname === '/api/auth/authentik/callback')) {
      return await sso.handle(req, res, pathname, startSession);
    }
    if (req.method !== 'POST') throw error(405, 'Method unavailable.');
    const credentials = await readBody(req);
    if (pathname === '/api/auth/logout') {
      const value = token(req);
      if (value) deleteSession.run(sessionKey(value));
      res.setHeader('Set-Cookie', sessionCookie('', 0));
      return json(res, {});
    }
    if (sso) throw error(403, 'Sign in with authentik.');
    const setup = pathname === '/api/auth/setup';
    if (!setup && pathname !== '/api/auth/login') throw error(404, 'Page unavailable.');
    const account = owner.get();
    if (setup && account) throw error(409, 'The owner account already exists.');
    if (!setup && !account) throw error(409, 'Create the owner account first.');
    const { username, password } = credentials;
    if (typeof username !== 'string' || !username.trim() || username.length > 80 ||
        typeof password !== 'string' || password.length > 256 || password.length < (setup ? 12 : 1)) {
      throw error(400, setup ? 'Enter a username and a password with at least 12 characters.' : 'Enter your username and password.');
    }
    const now = Date.now();
    if (now >= resetAt) {
      attempts = 0;
      resetAt = now + 60000;
    }
    if (attempts >= 8) throw error(429, 'Too many attempts. Try again in a minute.');
    attempts++;
    const salt = account?.salt ?? randomBytes(16).toString('hex');
    const hash = await derive(password, salt, 64);
    if (setup) {
      const created = db.prepare('INSERT OR IGNORE INTO owner VALUES (1, ?, ?, ?)')
        .run(username.trim(), salt, hash.toString('hex'));
      if (!created.changes) throw error(409, 'The owner account already exists.');
    } else if (!timingSafeEqual(hash, Buffer.from(account.password, 'hex')) || username.trim() !== account.username) {
      throw error(401, 'Username or password is incorrect.');
    }
    attempts = 0;
    res.setHeader('Set-Cookie', startSession(req, true));
    return json(res, {});
  }

  return { signedIn, isAdmin, role, actor, handle, origin: sso?.origin, hostname: sso?.hostname };
}
