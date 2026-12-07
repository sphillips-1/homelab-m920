import { storageAdmin } from './storage-settings.mjs';
import { audiobookChapters } from './audiobook.mjs';
import { hardcoverCatalog } from './hardcover.mjs';
import { mediaTypes as types } from './media-types.mjs';
import { auth } from './auth.mjs';
import { downloader, magnetHash } from './downloader.mjs';
import { sourceManager } from './sources.mjs';
import { createServer } from 'node:http';
import { createReadStream } from 'node:fs';
import { mkdir, readdir, realpath, stat } from 'node:fs/promises';
import { basename, dirname, extname, isAbsolute, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DatabaseSync } from 'node:sqlite';
import { pipeline } from 'node:stream/promises';

const root = dirname(fileURLToPath(import.meta.url));
const data = resolve(process.env.FOLIO_DATA ?? join(root, 'data'));
const inbox = join(data, 'media');
await mkdir(inbox, { recursive: true });
const mediaRoot = await realpath(inbox);
const db = new DatabaseSync(join(data, 'folio.sqlite'));
db.exec(`
  PRAGMA journal_mode = WAL;
  PRAGMA foreign_keys = ON;
  CREATE TABLE IF NOT EXISTS titles (
    id INTEGER PRIMARY KEY,
    work TEXT NOT NULL, title TEXT NOT NULL, author TEXT NOT NULL,
    cover TEXT NOT NULL, format TEXT NOT NULL CHECK(format IN ('ebook', 'audio')),
    files TEXT NOT NULL DEFAULT '[]',
    UNIQUE(work, format)
  );
  CREATE TABLE IF NOT EXISTS downloads (
    title_id INTEGER PRIMARY KEY REFERENCES titles(id) ON DELETE CASCADE,
    hash TEXT UNIQUE NOT NULL
  );
`);

const assets = {
  '/': ['index.html', 'text/html'],
  '/app.js': ['app.js', 'text/javascript'],
  '/player.js': ['player.js', 'text/javascript'],
  '/style.css': ['style.css', 'text/css']
};
const formatOf = name => types[extname(name).toLowerCase()]?.split('/')[0] === 'audio'
  ? 'audio' : types[extname(name).toLowerCase()] ? 'ebook' : null;
const unpack = row => ({ ...row, files: JSON.parse(row.files) });
const titleById = db.prepare('SELECT * FROM titles WHERE id = ?');
const error = (status, message) => Object.assign(new Error(message), { status });

async function mediaPath(name) {
  const real = await realpath(resolve(mediaRoot, name)).catch(() => null);
  const within = real && relative(mediaRoot, real);
  if (!within || within.startsWith('..') || isAbsolute(within) || !(await stat(real)).isFile()) {
    throw error(404, 'Media file is missing.');
  }
  return real;
}

async function scan(folder = mediaRoot) {
  const files = [];
  for (const entry of await readdir(folder, { withFileTypes: true })) {
    if (folder === mediaRoot && entry.name === '.downloads') continue;
    const path = join(folder, entry.name);
    if (entry.isDirectory()) files.push(...await scan(path));
    if (entry.isFile() && formatOf(entry.name)) {
      files.push(relative(mediaRoot, path).split(process.platform === 'win32' ? '\\' : '/').join('/'));
    }
  }
  return files.sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
}

async function body(req) {
  if (req.headers['content-type'] !== 'application/json') throw error(415, 'Expected JSON.');
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > 65536) throw error(413, 'Request is too large.');
    chunks.push(chunk);
  }
  try {
    const value = JSON.parse(Buffer.concat(chunks));
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error();
    return value;
  } catch {
    throw error(400, 'Invalid JSON object.');
  }
}

function json(res, value, status = 200) {
  res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(value));
}

async function stream(req, res, path, type, attachment) {
  const { size } = await stat(path);
  const headers = { 'Content-Type': type, 'Accept-Ranges': 'bytes' };
  if (attachment) {
    const filename = encodeURIComponent(basename(path)).replace(/[!'()*]/g, c => '%' + c.charCodeAt(0).toString(16));
    headers['Content-Disposition'] = "attachment; filename*=UTF-8''" + filename;
  }
  let start = 0;
  let end = size - 1;
  const range = req.headers.range;
  if (range) {
    const match = /^bytes=(\d*)-(\d*)$/.exec(range);
    if (match?.[1]) {
      start = Number(match[1]);
      if (match[2]) end = Math.min(end, Number(match[2]));
    } else if (match?.[2]) {
      start = Math.max(0, size - Number(match[2]));
    }
    if (!match || (!match[1] && !match[2]) || start > end) {
      res.writeHead(416, { 'Content-Range': `bytes */${size}` }).end();
      return;
    }
    headers['Content-Range'] = `bytes ${start}-${end}/${size}`;
  }
  headers['Content-Length'] = end - start + 1;
  res.writeHead(range ? 206 : 200, headers);
  if (req.method === 'HEAD' || size === 0) res.end();
  else await pipeline(createReadStream(path, { start, end }), res);
}

const searchCache = new Map();
const hardcover = hardcoverCatalog(process.env.FOLIO_HARDCOVER_TOKEN);
async function search(query) {
  if (!query || query.length > 150) throw error(400, 'Enter a title or author up to 150 characters.');
  const cached = searchCache.get(query);
  if (cached && Date.now() - cached.time < 300000) return cached.results;
  try {
    const params = new URLSearchParams({ q: query, fields: 'key,title,author_name,cover_i', limit: '16' });
    const response = await fetch('https://openlibrary.org/search.json?' + params, {
      signal: AbortSignal.timeout(8000), headers: { 'User-Agent': 'Folio/0.1 (personal library)' }
    });
    if (!response.ok) throw new Error();
    const { docs } = await response.json();
    const results = docs.map(item => ({
      work: item.key.split('/').pop(),
      title: item.title,
      author: item.author_name?.join(', ') ?? '',
      cover: item.cover_i ? 'id:' + item.cover_i : ''
    }));
    if (searchCache.size >= 100) searchCache.delete(searchCache.keys().next().value);
    searchCache.set(query, { time: Date.now(), results });
    return results;
  } catch {
    throw error(502, 'Open Library is unavailable. Try again or add a title manually.');
  }
}

const authentication = auth(db, body, json, error);
const manageStorage = process.env.FOLIO_ADMIN_STORAGE === '1' ? storageAdmin(db, body, json, error) : null;
const sources = sourceManager(db, body, json, error);
const downloadByTitle = db.prepare('SELECT hash FROM downloads WHERE title_id = ?');
const downloadByHash = db.prepare('SELECT title_id FROM downloads WHERE hash = ?');
const reserveDownload = db.prepare('INSERT OR IGNORE INTO downloads VALUES (?, ?)');
const storeFiles = db.prepare('UPDATE titles SET files = ? WHERE id = ? RETURNING *');

async function handleDownload(req, res, title) {
  if (req.method === 'POST') {
    const { magnet, releaseId } = await body(req);
    if (!downloader.enabled) throw error(503, 'Configure qBittorrent credentials to enable downloads.');
    if (title.files.length) throw error(409, 'This title already has linked files.');
    const release = releaseId === undefined ? { magnet, hash: magnetHash(magnet) } : await sources.resolve(title, releaseId);
    const { hash } = release;
    if (!hash) throw error(400, 'Enter a magnet link with a 40-character BTIH hash.');
    const current = titleById.get(title.id);
    if (!current) throw error(404, 'Title unavailable.');
    if (unpack(current).files.length) throw error(409, 'This title already has linked files.');
    const existing = downloadByTitle.get(title.id);
    if (existing && existing.hash !== hash) throw error(409, 'This request already has a download.');
    reserveDownload.run(title.id, hash);
    if (downloadByHash.get(hash)?.title_id !== title.id) {
      throw error(409, 'This torrent is already assigned to another request.');
    }
    // Reserve the hash before calling qBittorrent so retrying an interrupted submission uses the same torrent.
    if (!await downloader.info(hash)) await downloader.add(release.magnet, hash, release.torrent);
    return json(res, { submitted: true }, 202);
  }
  const existing = downloadByTitle.get(title.id);
  if (!existing) throw error(404, 'This request has no download.');
  const torrent = await downloader.info(existing.hash);
  const complete = Boolean(torrent && torrent.progress === 1 && torrent.amount_left === 0 &&
    torrent.save_path?.replace(/\/$/, '') === '/downloads/' + existing.hash);
  if (req.method === 'GET') {
    return json(res, { progress: torrent?.progress ?? 0, state: torrent?.state ?? 'Awaiting submission', complete });
  }
  if (req.method === 'PUT') {
    await body(req);
    if (!complete) throw error(409, 'The download must finish before you can link its files.');
    const files = [];
    const entries = await downloader.files(existing.hash);
    for (const entry of entries) {
      if (entry.progress !== 1 || formatOf(entry.name) !== title.format) continue;
      const parts = entry.name.split('/');
      if (parts.some(part => !part || part === '.' || part === '..' || /[\\:]/.test(part))) continue;
      const name = ['.downloads', existing.hash, ...parts].join('/');
      await mediaPath(name);
      files.push(name);
    }
    if (!files.length) throw error(409, 'No downloaded files match the requested format.');
    const sorted = files.sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    const updated = storeFiles.get(JSON.stringify(sorted), title.id);
    if (!updated) throw error(404, 'Title unavailable.');
    return json(res, unpack(updated));
  }
  throw error(405, 'Method unavailable.');
}

const allowedHosts = new Set(['localhost', '127.0.0.1', '[::1]']);
if (authentication.hostname) allowedHosts.add(authentication.hostname);
for (const name of (process.env.FOLIO_ALLOWED_HOSTS ?? '').split(',')) {
  if (name.trim()) allowedHosts.add(name.trim().toLowerCase());
}
const server = createServer(async (req, res) => {
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('Content-Security-Policy', "default-src 'self'; img-src 'self' https://covers.openlibrary.org; object-src 'none'; frame-ancestors 'none'; base-uri 'none'");
  try {
    const hostHeader = req.headers.host?.toLowerCase().replace(/:\d+$/, '');
    if (!allowedHosts.has(hostHeader)) throw error(403, 'Host is unavailable.');
    const { pathname, searchParams } = new URL(req.url, 'http://localhost');
    const method = req.method;
    const reading = method === 'GET' || method === 'HEAD';
    if (reading && Object.hasOwn(assets, pathname)) {
      const [file, type] = assets[pathname];
      res.setHeader('Cache-Control', 'no-cache');
      return await stream(req, res, join(root, 'public', file), type + '; charset=utf-8');
    }
    res.setHeader('Cache-Control', 'no-store');
    if (!reading && req.headers.origin) {
      const expected = authentication.origin ?? new URL((process.env.FOLIO_SECURE_COOKIE === '1' ? 'https://' : 'http://') + req.headers.host).origin;
      if (req.headers.origin !== expected) throw error(403, 'Request origin is unavailable.');
    }
    if (pathname === '/api/auth' || pathname.startsWith('/api/auth/')) {
      return await authentication.handle(req, res, pathname);
    }
    if (!authentication.signedIn(req)) throw error(401, 'Sign in to Folio.');
    const sourcePath = /^\/api\/sources(?:\/([1-9]\d{0,14}))?$/.exec(pathname);
    if (sourcePath) {
      if (!authentication.isAdmin(req)) throw error(403, 'Administrator access required.');
      return await sources.manage(req, res, sourcePath[1] ? Number(sourcePath[1]) : null);
    }
    if (pathname === '/api/admin/storage') {
      if (!manageStorage) throw error(404, 'Storage administration is unavailable.');
      if (!authentication.isAdmin(req)) throw error(403, 'Administrator access required.');
      return await manageStorage(req, res);
    }
    if (method === 'GET' && pathname === '/api/titles') {
      const enabledSources = sources.available();
      return json(res, db.prepare('SELECT * FROM titles ORDER BY id DESC').all().map(row => ({
        ...unpack(row), hasDownload: Boolean(downloadByTitle.get(row.id)), downloaderEnabled: downloader.enabled,
        sourcesAvailable: enabledSources.some(source => source[row.format])
      })));
    }
    if (method === 'GET' && pathname === '/api/files') return json(res, await scan());
    if (method === 'GET' && pathname === '/api/search') return json(res, await search(searchParams.get('q')?.trim()));
    if (method === 'GET' && pathname === '/api/series') {
      const query = searchParams.get('q')?.trim();
      if (!query || query.length > 150) throw error(400, 'Enter a series name up to 150 characters.');
      if (!hardcover.enabled || query.length < 2) return json(res, []);
      try {
        return json(res, await hardcover.search(query));
      } catch {
        throw error(502, 'Hardcover series search is unavailable. Try again.');
      }
    }
    const seriesId = /^\/api\/series\/([1-9]\d{0,9})$/.exec(pathname);
    if (method === 'GET' && seriesId) {
      const id = Number(seriesId[1]);
      if (!hardcover.enabled || id > 2147483647) throw error(404, 'Series is unavailable.');
      try {
        return json(res, await hardcover.volumes(id));
      } catch {
        throw error(502, 'Hardcover volumes are unavailable. Close and reopen the series to retry.');
      }
    }
    if (method === 'POST' && pathname === '/api/titles') {
      const { work, title, author = '', cover = '', format } = await body(req);
      if (typeof title !== 'string' || !title.trim() || title.length > 400 ||
          typeof author !== 'string' || author.length > 400 ||
          typeof cover !== 'string' || !/^(?:id:\d+|isbn:\d{10,13})?$/.test(cover) ||
          !['ebook', 'audio'].includes(format) ||
          (work !== undefined && (typeof work !== 'string' || !/^(?:OL\d+W|hardcover:[1-9]\d{0,9})$/.test(work)))) {
        throw error(400, 'Enter a valid title and format.');
      }
      const key = work ?? 'manual:' + JSON.stringify([title.trim().toLowerCase(), author.trim().toLowerCase()]);
      db.prepare('INSERT INTO titles(work,title,author,cover,format) VALUES(?,?,?,?,?) ON CONFLICT(work,format) DO NOTHING')
        .run(key, title.trim(), author.trim(), cover, format);
      return json(res, unpack(db.prepare('SELECT * FROM titles WHERE work = ? AND format = ?').get(key, format)));
    }
    const match = /^\/api\/titles\/(\d+)(?:\/files(?:\/(\d+))?|\/download|\/releases|\/chapters)?$/.exec(pathname);
    if (!match) throw error(404, 'Page unavailable.');
    const row = titleById.get(Number(match[1]));
    if (!row) throw error(404, 'Title unavailable.');
    const title = unpack(row);
    if (method === 'GET' && pathname.endsWith('/chapters') && title.format === 'audio') {
      return json(res, await audiobookChapters(title.files, mediaPath));
    }
    if (pathname.endsWith('/releases')) {
      if (method !== 'POST') throw error(405, 'Method unavailable.');
      await body(req);
      if (title.files.length) throw error(409, 'This title already has linked files.');
      return json(res, await sources.search(title));
    }
    if (pathname.endsWith('/download')) return await handleDownload(req, res, title);
    if (method === 'PUT' && pathname.endsWith('/files')) {
      const { files } = await body(req);
      if (!Array.isArray(files) || files.length === 0 || files.length > 1000 ||
          !files.every(name => typeof name === 'string' && formatOf(name) === title.format)) {
        throw error(400, 'Select files that match the requested format.');
      }
      const available = new Set([...await scan(), ...title.files]);
      for (const name of files) {
        if (!available.has(name)) throw error(404, 'A selected file is unavailable. Refresh the file list.');
        await mediaPath(name);
      }
      const updated = storeFiles.get(JSON.stringify([...new Set(files)]), title.id);
      if (!updated) throw error(404, 'Title unavailable.');
      return json(res, unpack(updated));
    }
    if (method === 'DELETE' && pathname === '/api/titles/' + title.id) {
      // Requiring JSON prevents cross-origin form submissions from mutating the library.
      await body(req);
      db.prepare('DELETE FROM titles WHERE id = ?').run(title.id);
      return json(res, {});
    }
    if (reading && match[2] !== undefined) {
      const name = title.files[Number(match[2])];
      if (!name) throw error(404, 'Media file is missing.');
      const type = types[extname(name).toLowerCase()];
      return await stream(req, res, await mediaPath(name), type, type === types['.epub'] || searchParams.has('download'));
    }
    throw error(405, 'Method unavailable.');
  } catch (problem) {
    if (res.headersSent || res.destroyed) return;
    if (!problem.status) console.error(problem);
    json(res, { error: problem.status ? problem.message : 'Something went wrong.' }, problem.status ?? 500);
  }
});

const host = process.env.FOLIO_HOST ?? '127.0.0.1';
const port = Number(process.env.PORT ?? 6270);
server.listen(port, host, () => console.log(`Folio is listening on http://${host}:${server.address().port}`));
