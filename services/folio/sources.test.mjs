import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';
import { sourceManager } from './sources.mjs';

test('searches matching Torznab feeds and resolves releases for the original request', async t => {
  const db = new DatabaseSync(':memory:');
  t.after(() => db.close());
  const manager = sourceManager(db, async req => req.body, (_, value) => value,
    (status, message) => Object.assign(new Error(message), { status }));
  const feed = 'https://indexer.example';
  const config = { name: 'Indexer', url: feed + '/api', apiKey: 'key', ebook: false, audio: true, enabled: true };
  const source = await manager.manage({ method: 'POST', body: config });
  assert.equal(source.hasKey, true);
  assert.equal(source.api_key, undefined);
  await manager.manage({ method: 'POST', body: { ...config, name: 'Offline indexer', url: 'https://offline.example/api' } });
  await manager.manage({ method: 'POST', body: { ...config, name: 'Empty indexer', url: 'https://empty.example/api' } });

  const magnetHash = 'a'.repeat(40);
  const magnet = 'magnet:?xt=urn:btih:' + magnetHash;
  const info = 'd6:lengthi1e4:name8:book.m4b12:piece lengthi16384e6:pieces20:01234567890123456789e';
  const torrent = 'd4:info' + info + 'e';
  const requests = t.mock.method(globalThis, 'fetch', async address => {
    const url = new URL(address);
    if (url.hostname === 'offline.example') return new Response('', { status: 503 });
    if (url.hostname === 'empty.example') return new Response('<rss><channel></channel></rss>');
    if (url.href === feed + '/download?token=abc') return new Response(torrent);
    assert.equal(url.origin, feed);
    assert.equal(url.searchParams.get('cat'), '3030');
    assert.equal(url.searchParams.get('apikey'), 'key');
    assert.equal(url.searchParams.get('q'), 'Book');
    return new Response(`<rss xmlns:torznab="http://torznab.com/schemas/2015/feed"><channel>
      <item><title>Book &amp; Audio</title><enclosure url="${feed}/download?token=abc"/>
        <torznab:attr name="seeders" value="9"/></item>
      <item><title>Another edition</title><torznab:attr name="magneturl" value="${magnet}"/></item>
      <item><title>External</title><enclosure url="https://other.example/download"/></item>
    </channel></rss>`);
  });

  const title = { id: 1, title: 'Book', format: 'audio' };
  assert.deepEqual(await manager.search({ ...title, format: 'ebook' }), { results: [], searched: [], failures: [] });
  assert.equal(requests.mock.callCount(), 0);
  const { results, searched, failures, failureDetails } = await manager.search(title);
  assert.deepEqual(searched, ['Indexer', 'Empty indexer']);
  assert.deepEqual(failures, ['Offline indexer']);
  assert.deepEqual(failureDetails, [{ source: 'Offline indexer', reason: 'HTTP 503' }]);
  assert.equal(results.length, 2);
  const [{ id, ...release }, second] = results;
  assert.deepEqual(release, { title: 'Book & Audio', seeders: 9, source: 'Indexer' });
  await assert.rejects(manager.resolve({ ...title, id: 2 }, id), { status: 404 });
  assert.deepEqual(await manager.resolve(title, id), {
    hash: createHash('sha1').update(info).digest('hex'),
    torrent: Buffer.from(torrent)
  });
  assert.deepEqual(await manager.resolve(title, second.id), { hash: magnetHash, magnet });
  await manager.manage({ method: 'PUT', body: { ...config, apiKey: undefined, enabled: false } }, null, source.id);
  await assert.rejects(manager.resolve(title, id), { status: 404 });
  await manager.manage({ method: 'DELETE' }, null, source.id);
  assert.deepEqual((await manager.manage({ method: 'GET' })).map(entry => entry.name), ['Offline indexer', 'Empty indexer']);
});
