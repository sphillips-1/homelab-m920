import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { spawnSync } from 'node:child_process';
import { mkdtemp, mkdir, readFile, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { monitoring } from './monitoring.mjs';
import { notifications } from './notifications.mjs';
import { requests } from './requests.mjs';

const error = (status, message) => Object.assign(new Error(message), { status });
const schema = "CREATE TABLE titles(id INTEGER PRIMARY KEY,work TEXT,title TEXT,author TEXT,cover TEXT,format TEXT,files TEXT DEFAULT '[]',UNIQUE(work,format));";

test('follows discover current and future titles and share requests across catalogs', async () => {
  const db = new DatabaseSync(':memory:');
  db.exec('PRAGMA foreign_keys=ON;' + schema);
  try {
    const queue = requests(db, error);
    const follow = monitoring({ db, requests: queue, error,
      hardcover: { enabled: true, volumes: async () => [
        { work: 'hardcover:10', title: 'Moon', author: 'A Writer', releaseDate: '2020-01-01' },
        { work: 'hardcover:11', title: 'Moon II', author: 'A Writer', releaseDate: '2099-01-01' }
      ] },
      fetchRequest: async () => Response.json({ docs: [{ key: '/works/OL1W', title: 'Moon', author_name: ['A Writer'] }] })
    });
    const author = follow.save('one', { kind: 'author', name: 'A Writer', format: 'ebook', autoRequest: true });
    follow.save('one', { kind: 'series', name: 'Moon Saga', target: '1', format: 'ebook', autoRequest: true });
    follow.save('one', { kind: 'series', name: 'Moon Saga', target: '1', format: 'audio', autoRequest: true });
    await follow.refresh();
    const rows = db.prepare('SELECT title,format,request_status FROM titles ORDER BY id').all();
    assert.deepEqual(rows.map(row => [row.title, row.format, row.request_status]),
      [['Moon', 'ebook', 'pending'], ['Moon', 'audio', 'pending']]);
    assert.equal(follow.books('one').filter(book => book.release_date === '2099-01-01').length, 2);
    assert.equal(follow.books('two').length, 0);
    follow.remove(author.id, 'two');
    assert.equal(follow.list('one').length, 3);
    follow.remove(author.id, 'one');
    assert.equal(follow.list('one').length, 2);
  } finally { db.close(); }
});

test('notifications retry independently and Audiobookshelf refreshes only for audiobook imports', async () => {
  const db = new DatabaseSync(':memory:');
  const previous = { ...process.env };
  process.env.FOLIO_NOTIFICATIONS = JSON.stringify([
    { id: 'hook', kind: 'webhook', url: 'https://mock.test/hook', events: ['import'] },
    { id: 'discord', kind: 'discord', url: 'https://mock.test/discord', events: ['approval'] },
    { id: 'slack', kind: 'slack', url: 'https://mock.test/slack', events: ['failure'] }
  ]);
  process.env.FOLIO_ABS_SCAN_URL = 'https://mock.test/scan';
  process.env.FOLIO_ABS_SCAN_TOKEN = 'mock-secret';
  const sent = [];
  let failHook = true;
  try {
    const delivery = notifications(db, async (url, options) => {
      sent.push({ url, ...options });
      return new Response(null, { status: failHook && url.endsWith('/hook') ? 503 : 204 });
    });
    const title = { id: 1, title: 'Moon <@here> @everyone', author: 'A Writer', format: 'audio' };
    delivery.emit('import', { ...title, format: 'ebook' });
    delivery.emit('import', title);
    delivery.emit('approval', title);
    delivery.emit('failure', title, 'Test failure');
    await delivery.deliver();
    assert.equal(sent.filter(request => request.url.endsWith('/scan')).length, 1);
    const discord = sent.find(request => request.url.endsWith('/discord'));
    assert.deepEqual(JSON.parse(discord.body).allowed_mentions, { parse: [] });
    const slack = sent.find(request => request.url.endsWith('/slack'));
    assert.match(slack.body, /&lt;@here&gt;/);
    assert.equal(delivery.status().find(row => row.target === 'hook').pending, 2);
    assert.equal(JSON.stringify(delivery.status()).includes('mock-secret'), false);
    failHook = false;
    db.exec('UPDATE notification_outbox SET next_at=0');
    await delivery.deliver();
    assert.deepEqual(delivery.status(), []);
  } finally {
    for (const key of ['FOLIO_NOTIFICATIONS', 'FOLIO_ABS_SCAN_URL', 'FOLIO_ABS_SCAN_TOKEN']) {
      if (previous[key] === undefined) delete process.env[key];
      else process.env[key] = previous[key];
    }
    db.close();
  }
});

test('Readarr manifest preview and import are repeatable; database and configuration restore', async t => {
  const root = await mkdtemp(join(tmpdir(), 'folio-backup-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const data = join(root, 'data');
  const media = join(data, 'media', 'readarr-books');
  await mkdir(media, { recursive: true });
  const db = new DatabaseSync(join(data, 'folio.sqlite'));
  db.exec('PRAGMA journal_mode=WAL;' + schema);
  requests(db, error);
  await writeFile(join(media, 'Moon.epub'), 'mock ebook');
  const manifest = join(root, 'readarr.json');
  await writeFile(manifest, JSON.stringify([
    { id: '1', title: 'Moon', author: 'A Writer', format: 'ebook', files: ['readarr-books/Moon.epub'] },
    { id: '2', title: 'Other', format: 'ebook', files: ['../other.epub'] }
  ]));
  const run = (...args) => spawnSync(process.execPath, args, { encoding: 'utf8', env: { ...process.env, FOLIO_DATA: data } });
  try {
    const preview = run('import-readarr.mjs', manifest);
    assert.equal(preview.status, 0, preview.stderr);
    assert.deepEqual(JSON.parse(preview.stdout), { linked: 1, existing: 0, invalid: 1, conflicts: 0, applied: false });
    assert.equal(db.prepare('SELECT count(*) AS total FROM titles').get().total, 0);
    assert.equal(JSON.parse(run('import-readarr.mjs', manifest, '--apply').stdout).linked, 1);
    assert.equal(JSON.parse(run('import-readarr.mjs', manifest, '--apply').stdout).existing, 1);
    const config = join(root, '.env');
    await writeFile(config, 'FOLIO_QBIT_PASSWORD=mock-secret\n');
    const snapshot = join(root, 'snapshot');
    const backedUp = run('folio-backup.mjs', 'backup', data, snapshot, config);
    assert.equal(backedUp.status, 0, backedUp.stderr);
    const restored = join(root, 'restored');
    const restore = run('folio-backup.mjs', 'restore', snapshot, restored);
    assert.equal(restore.status, 0, restore.stderr);
    assert.equal(await readFile(join(restored, 'folio.env'), 'utf8'), 'FOLIO_QBIT_PASSWORD=mock-secret\n');
    const copy = new DatabaseSync(join(restored, 'folio.sqlite'), { readOnly: true });
    try {
      assert.equal(copy.prepare('SELECT work FROM titles').get().work, 'readarr:1');
    } finally { copy.close(); }
    assert.equal(run('folio-backup.mjs', 'restore', snapshot, restored).status, 1);
  } finally { db.close(); }
});
