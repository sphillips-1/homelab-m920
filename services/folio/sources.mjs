import { createHash, randomUUID } from 'node:crypto';
import { magnetHash } from './downloader.mjs';

const categories = { ebook: '7020', audio: '3030' };
const maxBytes = 2 * 1024 * 1024;

class SourceResponseError extends Error {}

function endpoint(value) {
  const url = new URL(value);
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.hash) throw new Error();
  return url;
}

async function fetchSource(url) {
  return fetch(url, { redirect: 'manual', signal: AbortSignal.timeout(8000) });
}

async function readLimited(response) {
  if (!response.ok || !response.body) {
    await response.body?.cancel();
    throw new SourceResponseError(response.ok ? 'empty response' : 'HTTP ' + response.status);
  }
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body) {
    size += chunk.length;
    if (size > maxBytes) throw new SourceResponseError('response exceeded the size limit');
    chunks.push(chunk);
  }
  return Buffer.concat(chunks, size);
}

function xmlText(value = '') {
  const entities = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" };
  return value.trim().replace(/<!\[CDATA\[([\s\S]*?)\]\]>|&(#x[\da-f]+|#\d+|amp|lt|gt|quot|apos);/gi,
    (_, literal, entity) => {
      if (literal !== undefined) return literal;
      if (!entity.startsWith('#')) return entities[entity] ?? _;
      const code = entity[1].toLowerCase() === 'x' ? parseInt(entity.slice(2), 16) : Number(entity.slice(1));
      return code <= 0x10ffff ? String.fromCodePoint(code) : '\uFFFD';
    });
}

function releases(xml, source) {
  if (/<error\b/i.test(xml)) throw new SourceResponseError('indexer returned an API error');
  if (!/<rss\b/i.test(xml)) throw new SourceResponseError('response was not an RSS feed');
  const results = [];
  for (const [, item] of xml.matchAll(/<item\b[^>]*>([\s\S]*?)<\/item>/gi)) {
    const field = name => xmlText(item.match(new RegExp('<' + name + '(?:\\s[^>]*)?>([\\s\\S]*?)</' + name + '>', 'i'))?.[1]);
    const attributes = Object.create(null);
    let enclosure = '';
    let enclosureSize;
    for (const [, tag, values] of item.matchAll(/<(\w+:attr|enclosure)\s+([^>]+)>/gi)) {
      const attrs = Object.fromEntries([...values.matchAll(/([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')/g)]
        .map(([, key, double, single]) => [key, xmlText(double ?? single)]));
      if (tag.toLowerCase() === 'enclosure') {
        enclosure = attrs.url;
        enclosureSize = attrs.length;
      }
      else if (attrs.name) attributes[attrs.name.toLowerCase()] = attrs.value;
    }
    const title = field('title').slice(0, 400);
    const links = [attributes.magneturl, enclosure, field('link')].filter(link => link && link.length <= 8192);
    const magnet = source.protocol === 'torrent' ? links.find(magnetHash) : undefined;
    const link = magnet ?? links.find(value => {
      try {
        const url = endpoint(value);
        return url.origin === new URL(source.url).origin;
      } catch { return false; }
    });
    const seeders = Number.parseInt(attributes.seeders, 10);
    const size = Number(attributes.size || enclosureSize || field('size'));
    if (title && link) results.push({ title, link, ...(Number.isSafeInteger(size) && size > 0 ? { size } : {}),
      ...(attributes.language || field('language') ? { language: attributes.language || field('language') } : {}), seeders: Number.isSafeInteger(seeders) && seeders > 0 ? seeders : 0 });
    if (results.length === 30) break;
  }
  return results.sort((a, b) => b.seeders - a.seeders);
}

// Hash the original bencoded info dictionary, as required by BitTorrent v1.
function torrentHash(bytes) {
  let offset = 0;
  const invalid = () => { throw new Error('Invalid torrent'); };
  function string() {
    const start = offset;
    while (bytes[offset] >= 48 && bytes[offset] <= 57) offset++;
    if (offset === start || offset - start > 8 || bytes[offset] !== 58) invalid();
    const length = Number(bytes.toString('ascii', start, offset++));
    const value = bytes.subarray(offset, offset + length);
    offset += length;
    if (offset > bytes.length) invalid();
    return value;
  }
  function value(depth) {
    if (depth > 64) invalid();
    const type = bytes[offset];
    if (type === 100 || type === 108) {
      offset++;
      while (bytes[offset] !== 101) {
        if (type === 100) string();
        value(depth + 1);
      }
      offset++;
    } else if (type === 105) {
      const end = bytes.indexOf(101, ++offset);
      if (end === -1 || end - offset > 24 || !/^-?\d+$/.test(bytes.toString('ascii', offset, end))) invalid();
      offset = end + 1;
    } else {
      string();
    }
  }
  if (bytes[offset++] !== 100) invalid();
  let hash;
  while (bytes[offset] !== 101) {
    const key = string().toString();
    const start = offset;
    value(0);
    if (key === 'info') {
      if (hash || bytes[start] !== 100) invalid();
      hash = createHash('sha1').update(bytes.subarray(start, offset)).digest('hex');
    }
  }
  if (!hash || offset + 1 !== bytes.length) invalid();
  return hash;
}

export function sourceManager(db, body, json, error) {
  db.exec(`CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, url TEXT NOT NULL,
    api_key TEXT NOT NULL, ebook INTEGER NOT NULL, audio INTEGER NOT NULL, enabled INTEGER NOT NULL
  )`);
  if (!db.prepare('PRAGMA table_info(sources)').all().some(column => column.name === 'protocol')) {
    db.exec("ALTER TABLE sources ADD COLUMN protocol TEXT NOT NULL DEFAULT 'torrent'");
  }
  const list = db.prepare('SELECT * FROM sources ORDER BY id');
  const get = db.prepare('SELECT * FROM sources WHERE id = ?');
  const secretParameter = name => /^(?:api[-_]?key|key|token|access[-_]?token|pass(?:word|key)?|auth|secret)$/i.test(name);
  const safeUrl = value => {
    const url = new URL(value);
    for (const name of [...url.searchParams.keys()]) if (secretParameter(name)) url.searchParams.delete(name);
    return url.href;
  };
  const settings = ({ url, api_key, ...source }) => ({ ...source, url: safeUrl(url), hasKey: Boolean(api_key) });
  const cached = new Map();

  async function manage(req, res, id) {
    const source = id ? get.get(id) : null;
    if (id && !source) throw error(404, 'Source unavailable.');
    if (!id && req.method === 'GET') return json(res, list.all().map(settings));
    if (id && req.method === 'DELETE') {
      await body(req);
      db.prepare('DELETE FROM sources WHERE id = ?').run(id);
      return json(res, {});
    }
    if ((!id && req.method !== 'POST') || (id && req.method !== 'PUT')) throw error(405, 'Method unavailable.');
    const { name, url, apiKey, ebook, audio, enabled, protocol = source?.protocol ?? 'torrent' } = await body(req);
    let address;
    try {
      if (typeof url !== 'string' || url.length > 2048) throw new Error();
      address = endpoint(url);
      if ([...address.searchParams.keys()].some(secretParameter)) throw new Error();
    } catch { throw error(400, 'Enter an HTTP or HTTPS Torznab or Newznab API URL and put the API key in its own field.'); }
    if (!['torrent', 'nzb'].includes(protocol) || typeof name !== 'string' || !name.trim() || name.length > 80 ||
        (apiKey !== undefined && (typeof apiKey !== 'string' || apiKey.length > 512)) ||
        ![ebook, audio, enabled].every(flag => typeof flag === 'boolean') || (!ebook && !audio)) {
      throw error(400, 'Enter a source name and select at least one format.');
    }
    const savedUrl = source && safeUrl(source.url) === address.href ? source.url : address.href;
    const values = [name.trim(), savedUrl, apiKey ?? (source?.url === savedUrl ? source.api_key : ''), +ebook, +audio, +enabled, protocol];
    if (!id && list.all().length >= 20) throw error(409, 'Booksnatch supports up to 20 sources.');
    const saved = id
      ? db.prepare('UPDATE sources SET name=?, url=?, api_key=?, ebook=?, audio=?, enabled=?, protocol=? WHERE id=? RETURNING *').get(...values, id)
      : db.prepare('INSERT INTO sources (name,url,api_key,ebook,audio,enabled,protocol) VALUES (?,?,?,?,?,?,?) RETURNING *').get(...values);
    return json(res, settings(saved));
  }

  async function search(title) {
    const sources = list.all().filter(source => source.enabled && source[title.format]);
    const groups = await Promise.all(sources.map(async source => {
      try {
        const url = new URL(source.url);
        for (const [key, val] of Object.entries({ t: 'search', cat: categories[title.format], q: title.title.slice(0, 200) })) {
          url.searchParams.set(key, val);
        }
        if (source.api_key) url.searchParams.set('apikey', source.api_key);
        const xml = (await readLimited(await fetchSource(url))).toString('utf8');
        const found = releases(xml, source).map(({ link, ...result }) => {
          const id = randomUUID();
          while (cached.size >= 5000) cached.delete(cached.keys().next().value);
          cached.set(id, { link, titleId: title.id, source, expires: Date.now() + 10 * 60_000 });
          return { ...result, id, source: source.name, ...(source.protocol === 'nzb' ? { protocol: 'nzb' } : {}) };
        });
        return { found, searched: source.name };
      } catch (problem) {
        let reason = 'could not read the feed';
        if (problem instanceof SourceResponseError) reason = problem.message;
        else if (problem?.name === 'TimeoutError' || problem?.name === 'AbortError') reason = 'request timed out';
        else if (problem instanceof TypeError) reason = 'could not connect to the feed';
        return { failed: source.name, reason };
      }
    }));
    const failureDetails = groups.filter(group => group.failed).map(({ failed, reason }) => ({ source: failed, reason }));
    return {
      results: groups.flatMap(group => group.found ?? []).sort((a, b) => b.seeders - a.seeders),
      searched: groups.flatMap(group => group.searched ? [group.searched] : []),
      failures: failureDetails.map(detail => detail.source),
      ...(failureDetails.length ? { failureDetails } : {})
    };
  }

  async function resolve(title, id) {
    const release = cached.get(id);
    const source = release && get.get(release.source.id);
    if (!release || release.titleId !== title.id || release.expires < Date.now() ||
        !source?.enabled || !source[title.format] || source.protocol !== release.source.protocol || source.url !== release.source.url || source.api_key !== release.source.api_key) {
      throw error(404, 'This release is unavailable. Search sources again.');
    }
    const hash = magnetHash(release.link);
    if (hash) return { magnet: release.link, hash };
    try {
      const response = await fetchSource(release.link);
      if (source.protocol === 'nzb') {
        const nzb = await readLimited(response);
        if (!/<nzb(?:\s|>)/i.test(nzb.toString('utf8'))) throw new Error();
        return { protocol: 'nzb', nzb, hash: createHash('sha256').update(nzb).digest('hex') };
      }
      if (response.status >= 300 && response.status < 400) {
        const magnet = response.headers.get('location');
        await response.body?.cancel();
        const hash = magnetHash(magnet);
        if (hash) return { magnet, hash };
        throw new Error();
      }
      const torrent = await readLimited(response);
      return { torrent, hash: torrentHash(torrent) };
    } catch { throw error(502, 'The source could not provide the release file.'); }
  }

  async function test(id) {
    const source = get.get(id);
    if (!source) throw error(404, 'Source unavailable.');
    try {
      const url = new URL(source.url);
      url.searchParams.set('t', 'caps');
      if (source.api_key) url.searchParams.set('apikey', source.api_key);
      const xml = (await readLimited(await fetchSource(url))).toString();
      if (!/<caps[\s>]/i.test(xml)) throw new Error();
      return { ok: true };
    } catch { throw error(502, 'Source capability check failed. Check its URL and API key.'); }
  }

  async function importProwlarr({ url, apiKey, apply = false }) {
    let base;
    try {
      if (typeof url !== 'string' || url.length > 1000 || typeof apiKey !== 'string' || !apiKey ||
          apiKey.length > 512 || typeof apply !== 'boolean') throw new Error();
      base = endpoint(url);
      if (base.search) throw new Error();
      base.pathname = base.pathname.replace(/\/?$/, '/');
    } catch { throw error(400, 'Enter a Prowlarr server URL and API key.'); }
    let indexers;
    try {
      const response = await fetch(new URL('api/v1/indexer', base), { headers: { 'X-Api-Key': apiKey },
        redirect: 'error', signal: AbortSignal.timeout(8000) });
      indexers = JSON.parse(await readLimited(response));
      if (!Array.isArray(indexers)) throw new Error();
    } catch { throw error(502, 'Could not read Prowlarr indexers. Check its server URL and API key.'); }

    const existing = new Set(list.all().map(source => source.url));
    const candidates = [];
    for (const indexer of indexers) {
      if (!indexer?.enable || !Number.isSafeInteger(indexer.id) || indexer.id < 1 ||
          typeof indexer.name !== 'string' || !indexer.name.trim() ||
          !['torrent', 'usenet'].includes(indexer.protocol)) continue;
      const advertised = indexer.capabilities?.categories;
      if (!Array.isArray(advertised)) continue;
      const ids = advertised.flatMap(category => [Number(category?.id),
        ...(Array.isArray(category?.subCategories) ? category.subCategories.map(item => Number(item?.id)) : [])]);
      const ebook = ids.includes(Number(categories.ebook));
      const audio = ids.includes(Number(categories.audio));
      if (!ebook && !audio) continue;
      const feed = new URL(indexer.id + '/api', base).href;
      if (existing.has(feed)) continue;
      candidates.push({ name: indexer.name.trim().slice(0, 80), url: feed, ebook, audio,
        protocol: indexer.protocol === 'usenet' ? 'nzb' : 'torrent' });
      existing.add(feed);
    }
    if (apply) {
      db.exec('BEGIN IMMEDIATE');
      try {
        if (list.all().length + candidates.length > 20) throw error(409, 'Import would exceed Booksnatch’s 20-source limit.');
        const insert = db.prepare('INSERT INTO sources(name,url,api_key,ebook,audio,enabled,protocol) VALUES (?,?,?,?,?,1,?)');
        for (const item of candidates) insert.run(item.name, item.url, apiKey, +item.ebook, +item.audio, item.protocol);
        db.exec('COMMIT');
      } catch (problem) {
        db.exec('ROLLBACK');
        throw problem;
      }
    }
    return { imported: apply ? candidates.length : 0, candidates };
  }

  return { manage, search, resolve, test, importProwlarr, available: () => db.prepare('SELECT ebook, audio FROM sources WHERE enabled = 1').all() };
}
