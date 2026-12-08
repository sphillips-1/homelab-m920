import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { Readable, Writable } from 'node:stream';
import { finished } from 'node:stream/promises';
import { DatabaseSync } from 'node:sqlite';
import { mkdtemp, mkdir, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

function wave() {
  const bytes = Buffer.alloc(44 + 16000);
  bytes.write('RIFF', 0);
  bytes.writeUInt32LE(bytes.length - 8, 4);
  bytes.write('WAVEfmt ', 8);
  bytes.writeUInt32LE(16, 16);
  bytes.writeUInt16LE(1, 20);
  bytes.writeUInt16LE(1, 22);
  bytes.writeUInt32LE(8000, 24);
  bytes.writeUInt32LE(16000, 28);
  bytes.writeUInt16LE(2, 32);
  bytes.writeUInt16LE(16, 34);
  bytes.write('data', 36);
  bytes.writeUInt32LE(bytes.length - 44, 40);
  return bytes;
}

function pdf() {
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] >>'
  ];
  let content = '%PDF-1.4\n';
  const offsets = objects.map((object, index) => {
    const position = content.length;
    content += (index + 1) + ' 0 obj\n' + object + '\nendobj\n';
    return String(position).padStart(10, '0') + ' 00000 n \n';
  });
  const xref = content.length;
  return content + 'xref\n0 4\n0000000000 65535 f \n' + offsets.join('') +
    'trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n' + xref + '\n%%EOF\n';
}

test('approved audio and ebook requests reach their media routes while manual acquisition remains available', async t => {
  const data = await mkdtemp(join(tmpdir(), 'folio-workflow-'));
  const originalFetch = globalThis.fetch;
  const originals = { ...process.env };
  process.env.FOLIO_DATA = data;
  process.env.FOLIO_QBIT_URL = 'http://client.test';
  process.env.FOLIO_QBIT_PASSWORD = 'private-password';
  process.env.FOLIO_DOWNLOAD_CLIENTS = '[]';
  for (const key of ['FOLIO_AUTHENTIK_ISSUER', 'FOLIO_AUTHENTIK_CLIENT_ID', 'FOLIO_AUTHENTIK_CLIENT_SECRET',
    'FOLIO_AUTHENTIK_OWNER_SUBJECT', 'FOLIO_NOTIFICATIONS', 'FOLIO_ABS_SCAN_URL']) delete process.env[key];
  const autoHash = 'a'.repeat(40);
  const manualHash = 'b'.repeat(40);
  const ebookHash = 'e'.repeat(40);
  const magnet = hash => 'magnet:?xt=urn:btih:' + hash;
  const added = [];
  const removed = [];
  let cleanupAttempts = 0;
  const ready = new Set();
  let searched = 0;
  globalThis.fetch = async (input, options) => {
    const url = new URL(input);
    if (url.hostname === 'index.test') {
      searched++;
      const audio = url.searchParams.get('cat') === '3030';
      return new Response('<rss><channel><item><title>Moon Book A Writer ' + (audio ? 'WAV' : 'PDF') + '</title><link>' +
        magnet(audio ? autoHash : ebookHash) + '</link></item></channel></rss>');
    }
    assert.equal(url.hostname, 'client.test');
    if (url.pathname.endsWith('/login')) return new Response('Ok.', { headers: { 'Set-Cookie': 'SID=mock' } });
    if (url.pathname.endsWith('/add')) {
      const hash = options.body.get('savepath').split('/').pop();
      assert.equal(options.body.get('urls'), magnet(hash));
      added.push(hash);
      return new Response('Ok.');
    }
    const hash = url.searchParams.get('hashes') ?? url.searchParams.get('hash');
    if (url.pathname.endsWith('/delete')) {
      const id = options.body.get('hashes');
      assert.equal(options.body.get('deleteFiles'), 'true');
      assert.equal(id, autoHash);
      if (++cleanupAttempts === 1) return new Response(null, { status: 503 });
      await rm(join(data, 'media', '.downloads', id), { recursive: true });
      removed.push(id);
      return new Response('Ok.');
    }
    if (url.pathname.endsWith('/info')) return Response.json(added.includes(hash) && !removed.includes(hash) ? [{
      hash, progress: +ready.has(hash), amount_left: +!ready.has(hash),
      state: ready.has(hash) ? 'uploading' : 'downloading', save_path: '/downloads/' + hash
    }] : []);
    if (url.pathname.endsWith('/files')) return Response.json([{
      name: { [autoHash]: 'Moon Book.wav', [ebookHash]: 'Moon Book.pdf', [manualHash]: 'Manual Title.epub' }[hash], progress: 1
    }]);
    throw new Error('Unexpected mock route');
  };
  const { handleRequest, closeDatabase } = await import('./server.mjs');
  t.after(async () => {
    globalThis.fetch = originalFetch;
    for (const key of Object.keys(process.env)) if (!Object.hasOwn(originals, key)) delete process.env[key];
    Object.assign(process.env, originals);
    closeDatabase();
    await rm(data, { recursive: true, force: true });
  });
  let owner;
  async function call(path, { method = 'GET', value, cookie = owner, range } = {}) {
    const req = Readable.from(value === undefined ? [] : [Buffer.from(JSON.stringify(value))]);
    Object.assign(req, { url: '/api/' + path, method, headers: { host: 'localhost', cookie, range,
      ...(value === undefined ? {} : { 'content-type': 'application/json' }) } });
    const chunks = [];
    const headers = {};
    const res = new Writable({ write(chunk, encoding, done) { chunks.push(chunk); done(); } });
    res.setHeader = (key, value) => { headers[key.toLowerCase()] = value; };
    res.writeHead = (status, fields) => {
      res.statusCode = status;
      res.headersSent = true;
      for (const [key, value] of Object.entries(fields ?? {})) res.setHeader(key, value);
      return res;
    };
    await handleRequest(req, res);
    await finished(res);
    const bytes = Buffer.concat(chunks);
    return { status: res.statusCode, headers, value: headers['content-type'] === 'application/json' ? JSON.parse(bytes) : bytes };
  }
  const setup = await call('auth/setup', { method: 'POST', value: { username: 'owner', password: 'test-only-password' } });
  assert.equal(setup.status, 200);
  owner = setup.headers['set-cookie'].split(';')[0];
  const userToken = 'c'.repeat(64);
  const user = 'folio_session=' + userToken;
  const db = new DatabaseSync(join(data, 'folio.sqlite'));
  db.prepare('INSERT INTO sessions(token,expires,admin,trusted,actor) VALUES(?,?,0,0,?)')
    .run(createHash('sha256').update(userToken).digest('hex'), Date.now() + 60000, 'regular-user');
  const trustedToken = 'd'.repeat(64);
  db.prepare('INSERT INTO sessions(token,expires,admin,trusted,actor) VALUES(?,?,0,1,?)')
    .run(createHash('sha256').update(trustedToken).digest('hex'), Date.now() + 60000, 'trusted-user');
  db.close();
  const trusted = 'folio_session=' + trustedToken;
  const send = (path, value, method = 'POST', cookie) => call(path, { method, value, cookie });
  assert.equal((await send('sources', { name: 'Mock', url: 'http://index.test/api', ebook: true, audio: true, enabled: true })).status, 200);
  const pending = (await send('titles', { title: 'Moon Book', author: 'A Writer', format: 'audio' }, 'POST', user)).value;
  assert.equal(pending.request_status, 'pending');
  assert.equal((await send('titles/' + pending.id + '/decision', { action: 'approved' }, 'POST', user)).status, 403);
  assert.equal((await send('titles/' + pending.id + '/download', { magnet: magnet(autoHash) }, 'POST', user)).status, 403);
  const settings = { enabled: true, retryMinutes: 1, audioRoot: 'audiobookshelf', ebookRoot: '', stopSeedingAudio: true };
  assert.equal((await send('admin/automation', settings, 'PUT')).status, 200);
  await send('titles/' + pending.id + '/retry', {});
  assert.equal(searched, 0);
  const denied = (await send('titles', { title: 'Denied Work', format: 'audio' }, 'POST', user)).value;
  assert.equal((await send('titles/' + denied.id + '/decision', { action: 'denied' })).value.request_status, 'denied');
  assert.equal((await send('titles/' + pending.id + '/decision', { action: 'approved' })).value.request_status, 'approved');

  async function until(check) {
    for (let attempt = 0; attempt < 100; attempt++) {
      if (await check()) return;
      await new Promise(resolve => setTimeout(resolve, 10));
    }
    assert.fail('Timed out waiting for the mock download or import');
  }
  await until(() => added.length === 1);
  async function complete(hash, name, bytes) {
    const folder = join(data, 'media', '.downloads', hash);
    await mkdir(folder, { recursive: true });
    await writeFile(join(folder, name), bytes);
    ready.add(hash);
  }
  await complete(autoHash, 'Moon Book.wav', wave());
  await until(async () => (await send('titles/' + pending.id + '/retry', {})).status === 202);
  await until(async () => (await call('titles')).value.find(title => title.id === pending.id).files.length);
  await until(async () => (await send('titles/' + pending.id + '/retry', {})).status === 202);
  await until(async () => (await call('titles')).value.find(title => title.id === pending.id).acquisition.detail.includes('cleanup pending'));
  assert.deepEqual(removed, []);
  await until(async () => (await send('titles/' + pending.id + '/retry', {})).status === 202);
  await until(() => removed.length === 1);
  const item = (await call('titles')).value.find(title => title.id === pending.id);
  assert.match(item.files[0], /^audiobookshelf[/]/);
  assert.equal(item.hasDownload, false);
  const played = await call('titles/' + pending.id + '/files/0', { cookie: user, range: 'bytes=0-3' });
  assert.equal(played.status, 206);
  assert.equal(played.headers['content-type'], 'audio/wav');
  assert.equal(played.value.toString(), 'RIFF');

  const ebook = (await send('titles', { title: 'Moon Book', author: 'A Writer', format: 'ebook' }, 'POST', trusted)).value;
  assert.equal(ebook.request_status, 'approved');
  assert.notEqual(ebook.id, pending.id);
  await until(() => added.includes(ebookHash));
  await complete(ebookHash, 'Moon Book.pdf', pdf());
  await until(async () => (await send('titles/' + ebook.id + '/retry', {})).status === 202);
  await until(async () => (await call('titles')).value.find(title => title.id === ebook.id).files.length);
  const read = await call('titles/' + ebook.id + '/files/0', { cookie: user });
  assert.equal(read.headers['content-type'], 'application/pdf');
  assert.equal(read.value.toString(), pdf());

  assert.equal((await send('admin/automation', { ...settings, enabled: false }, 'PUT')).status, 200);
  const manual = (await send('titles', { title: 'Manual Title', format: 'ebook' })).value;
  const submitted = await Promise.all([
    send('titles/' + manual.id + '/download', { magnet: magnet(manualHash) }),
    send('titles/' + manual.id + '/download', { magnet: magnet(manualHash) })
  ]);
  assert.ok(submitted.some(response => response.status === 202));
  assert.ok(submitted.every(response => [202, 409].includes(response.status)));
  await complete(manualHash, 'Manual Title.epub', 'mock epub');
  assert.equal((await call('titles/' + manual.id + '/download')).value.complete, true);
  assert.deepEqual((await call('titles')).value.find(title => title.id === manual.id).files, []);
  assert.equal((await send('titles/' + manual.id + '/download', {}, 'PUT')).status, 200);
  assert.equal((await call('titles/' + manual.id + '/files/0')).value.toString(), 'mock epub');
  const local = (await send('titles', { title: 'Local Ebook', format: 'ebook' })).value;
  await writeFile(join(data, 'media', 'Local Ebook.epub'), 'local data');
  assert.equal((await send('titles/' + local.id + '/files', { files: ['Local Ebook.epub'] }, 'PUT')).status, 200);
  assert.equal((await call('titles/' + local.id + '/files/0')).value.toString(), 'local data');
  assert.deepEqual(added, [autoHash, ebookHash, manualHash]);
});
