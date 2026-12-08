import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtemp, mkdir, writeFile, rm, realpath } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { downloadClients } from './download-clients.mjs';
import { sourceManager } from './sources.mjs';

test('Newznab and a failed source are reported independently; clients route and reconcile downloads', async t => {
  const media = await realpath(await mkdtemp(join(tmpdir(), 'folio-clients-')));
  const db = new DatabaseSync(':memory:');
  const completed = new Map();
  const calls = [];
  const nzb = '<nzb><file subject="Moon Book.epub"/></nzb>';
  const origin = 'http://mock.test';
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (input, init) => {
    const req = new Request(input, init);
    const url = new URL(req.url);
    const send = data => Response.json(data);
    const payload = await req.text();
    if (url.pathname === '/prowlarr/api/v1/indexer') {
      assert.equal(req.headers.get('X-Api-Key'), 'prowlarr-secret');
      return send([
        { id: 1, enable: true, name: 'Book feed', protocol: 'usenet',
          capabilities: { categories: [{ id: 7000, subCategories: [{ id: 7020 }] }] }, fields: [{ value: 'private tracker password' }] },
        { id: 2, enable: true, name: 'Audio feed', protocol: 'torrent', capabilities: { categories: [{ id: 3030 }] } },
        { id: 3, enable: true, name: 'Other feed', protocol: 'torrent', capabilities: { categories: [{ id: 2000 }] } }
      ]);
    }
    if (url.pathname === '/indexer') {
      return new Response(url.searchParams.get('t') === 'caps' ? '<caps></caps>' :
        '<rss><channel><item><title>Moon Book EPUB</title><enclosure url="' + origin + '/release"/></item></channel></rss>');
    }
    if (url.pathname === '/release') return new Response(nzb);
    if (url.pathname === '/broken') return new Response(null, { status: 503 });
    if (url.pathname === '/sab/api') {
      const mode = url.searchParams.get('mode');
      const marker = url.searchParams.get('nzbname');
      if (mode === 'version') return send({ version: '4.5' });
      if (mode === 'addfile') {
        assert.match(payload, /<nzb>/);
        calls.push('sab');
        completed.set('sab', marker);
        return send({ status: true, nzo_ids: ['mock'] });
      }
      if (mode === 'history') return send({ history: { slots: completed.has('sab') ?
        [{ name: completed.get('sab'), status: 'Completed', storage: '/done/sab' }] : [] } });
      return send({ queue: { slots: [] } });
    }
    if (url.pathname === '/RPC2') {
      const rpc = /<methodName>(.*?)<\/methodName>/.exec(payload)?.[1];
      const hash = 'c'.repeat(40);
      const response = {
        'system.client_version': '<string>0.9.8</string>', 'load.raw_start': '<int>0</int>',
        download_list: '<string>' + hash.toUpperCase() + '</string>',
        'd.size_bytes': '<i8>100</i8>', 'd.left_bytes': '<i8>0</i8>', 'd.is_multi_file': '<int>0</int>',
        'd.directory': '<string>/done/' + hash + '/</string>',
        'f.multicall': '<string>Moon &amp; Stars.epub</string>'
      }[rpc];
      assert.ok(response, rpc);
      return new Response('<methodResponse><params><param><value>' + response + '</value></param></params></methodResponse>');
    }
    const request = JSON.parse(payload);
    if (url.pathname === '/aria2/jsonrpc') {
      assert.equal(request.params[0], 'token:mock-secret');
      const hash = 'a'.repeat(40);
      const result = {
        'aria2.getVersion': { version: '1.37.0' },
        'aria2.addUri': hash.slice(0, 16),
        'aria2.tellStatus': request.params[1] === '0'.repeat(16) ? {
          infoHash: hash, status: 'active', totalLength: '100', completedLength: '100',
          dir: '/done/' + hash, files: [{ selected: 'true', length: '100', completedLength: '100', path: '/done/' + hash + '/Moon.epub' }]
        } : { followedBy: ['0'.repeat(16)] }
      }[request.method];
      return send({ result });
    }
    if (url.pathname === '/transmission/rpc') {
      if (!req.headers.get('x-transmission-session-id')) {
        return new Response(null, { status: 409, headers: { 'X-Transmission-Session-Id': 'session' } });
      }
      const argumentsByMethod = {
        'torrent-get': { torrents: [{ percentDone: 1, leftUntilDone: 0, downloadDir: '/done/' + 'f'.repeat(40),
          files: [{ name: 'Moon Book.m4b', length: 1, bytesCompleted: 1 }] }] }
      };
      return send({ result: 'success', arguments: argumentsByMethod[request.method] ?? {} });
    }
    if (url.pathname === '/deluge/json') {
      if (request.method === 'auth.login') return Response.json({ result: true }, { headers: { 'Set-Cookie': '_session_id=mock' } });
      assert.equal(req.headers.get('Cookie'), '_session_id=mock');
      if (request.method === 'core.get_torrent_status') return send({ result: { progress: 100, is_finished: true,
        save_path: '/done/' + 'd'.repeat(40), state: 'Seeding', files: [{ path: 'Moon Book.epub', index: 0 }], file_progress: [1] } });
      return send({ result: true });
    }
    if (request.method === 'append') {
      calls.push('nzbget');
      completed.set('nzbget', request.params[0].slice(0, -4));
      return send({ result: 1 });
    }
    if (request.method === 'history') return send({ result: completed.has('nzbget') ?
      [{ Name: completed.get('nzbget'), Status: 'SUCCESS/ALL', DestDir: '/done/nzbget' }] : [] });
    return send({ result: request.method === 'version' ? '24' : [] });
  };
  const old = process.env.FOLIO_DOWNLOAD_CLIENTS;
  t.after(async () => {
    if (old === undefined) delete process.env.FOLIO_DOWNLOAD_CLIENTS;
    else process.env.FOLIO_DOWNLOAD_CLIENTS = old;
    globalThis.fetch = originalFetch;
    db.close();
    await rm(media, { force: true, recursive: true });
  });
  process.env.FOLIO_DOWNLOAD_CLIENTS = JSON.stringify([
    { id: 'sab', type: 'sabnzbd', apiKey: 'private', formats: ['ebook'], url: origin + '/sab/api' },
    { id: 'nzbget', type: 'nzbget', formats: ['audio'], url: origin + '/jsonrpc' },
    { id: 'trans', type: 'transmission', formats: ['audio'], url: origin + '/transmission/rpc' },
    { id: 'deluge', type: 'deluge', formats: ['ebook'], url: origin + '/deluge/json' },
    { id: 'aria2', type: 'aria2', formats: ['ebook'], url: origin + '/aria2/jsonrpc', token: 'mock-secret' },
    { id: 'rtorrent', type: 'rtorrent', formats: ['ebook'], url: origin + '/RPC2' }
  ].map(config => ({ ...config, mediaRoot: 'incoming', remoteRoot: '/done' })));
  const clients = downloadClients(db, { enabled: true }, media);
  const sources = sourceManager(db, async req => req.value, (res, value) => value,
    (status, message) => Object.assign(new Error(message), { status }));
  for (const [name, path] of [['Feed', '/indexer'], ['Offline', '/broken']]) {
    await sources.manage({ method: 'POST', value: { name, url: origin + path,
      ebook: true, audio: false, enabled: true, protocol: 'nzb' } }, {}, null);
  }
  assert.deepEqual(await sources.test(1), { ok: true });
  const title = { id: 1, title: 'Moon Book', format: 'ebook' };
  const found = await sources.search(title);
  assert.deepEqual(found.failures, ['Offline']);
  assert.equal(found.results[0].protocol, 'nzb');
  const release = await sources.resolve(title, found.results[0].id);
  assert.equal(release.nzb.toString(), nzb);
  for (const [id, format, hash] of [['sab', 'ebook', release.hash], ['nzbget', 'audio', 'e'.repeat(64)]]) {
    assert.equal(clients.route('nzb', format), id);
    assert.deepEqual(await clients.test(id), { ok: true });
    clients.bind(hash, id);
    assert.equal(await clients.info(hash), undefined);
    await clients.add(null, hash, release.nzb);
    await assert.rejects(clients.add(null, hash, release.nzb), /unresolved/);
    await mkdir(join(media, 'incoming', id), { recursive: true });
    await writeFile(join(media, 'incoming', id, 'Moon Book.epub'), 'data');
    assert.equal((await clients.info(hash)).progress, 1);
    assert.equal(clients.canRearm(hash), true);
    await assert.rejects(clients.rearm(hash), { status: 409 });
    assert.equal((await clients.files(hash))[0].path, 'incoming/' + id + '/Moon Book.epub');
  }
  assert.deepEqual(calls, ['sab', 'nzbget']);
  const prowlarr = { url: origin + '/prowlarr', apiKey: 'prowlarr-secret' };
  const preview = await sources.importProwlarr(prowlarr);
  assert.equal(preview.imported, 0);
  assert.deepEqual(preview.candidates.map(source => [source.name, source.protocol, source.ebook, source.audio]),
    [['Book feed', 'nzb', true, false], ['Audio feed', 'torrent', false, true]]);
  assert.equal(JSON.stringify(preview).includes('secret'), false);
  assert.equal(JSON.stringify(preview).includes('private tracker password'), false);
  assert.equal((await sources.importProwlarr({ ...prowlarr, apply: true })).imported, 2);
  assert.equal((await sources.importProwlarr({ ...prowlarr, apply: true })).imported, 0);
  assert.equal(clients.route('torrent', 'audio'), 'trans');
  assert.deepEqual(await clients.test('trans'), { ok: true });
  const hash = 'f'.repeat(40);
  clients.bind(hash, 'trans');
  assert.equal((await clients.info(hash)).progress, 1);
  assert.equal((await clients.files(hash))[0].name, 'Moon Book.m4b');
  const delugeHash = 'd'.repeat(40);
  assert.equal(clients.route('torrent', 'ebook'), 'deluge');
  assert.deepEqual(await clients.test('deluge'), { ok: true });
  clients.bind(delugeHash, 'deluge');
  await clients.add('magnet:mock', delugeHash);
  assert.equal((await clients.info(delugeHash)).progress, 1);
  assert.equal((await clients.files(delugeHash))[0].name, 'Moon Book.epub');
  const ariaHash = 'a'.repeat(40);
  assert.deepEqual(await clients.test('aria2'), { ok: true });
  clients.bind(ariaHash, 'aria2');
  await clients.add('magnet:mock', ariaHash);
  assert.equal((await clients.info(ariaHash)).progress, 1);
  assert.equal((await clients.files(ariaHash))[0].name, 'Moon.epub');
  const rtorrentHash = 'c'.repeat(40);
  assert.deepEqual(await clients.test('rtorrent'), { ok: true });
  clients.bind(rtorrentHash, 'rtorrent');
  await clients.add(null, rtorrentHash, Buffer.from('torrent'));
  assert.equal((await clients.info(rtorrentHash)).progress, 1);
  assert.equal((await clients.files(rtorrentHash))[0].name, 'Moon & Stars.epub');
  assert.equal(JSON.stringify(clients.list()).includes('private'), false);
});
