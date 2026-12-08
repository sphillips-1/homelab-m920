import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, readFile, rm, realpath } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { automation } from './automation.mjs';
import { profiles, rank } from './release-profiles.mjs';

test('automation ranks, reserves, resumes after restart and imports once', async t => {
  const mediaRoot = await realpath(await mkdtemp(join(tmpdir(), 'folio-auto-')));
  const database = join(mediaRoot, 'test.sqlite');
  let db = new DatabaseSync(database);
  t.after(async () => {
    db.close();
    await rm(mediaRoot, { recursive: true, force: true });
  });
  db.exec("CREATE TABLE titles(id INTEGER PRIMARY KEY, title TEXT, author TEXT, format TEXT, files TEXT DEFAULT '[]', request_status TEXT DEFAULT 'approved'); CREATE TABLE downloads(title_id INTEGER PRIMARY KEY,hash TEXT UNIQUE); INSERT INTO titles(id,title,author,format) VALUES (1,'Moon Book','A Writer','ebook'),(2,'Moon Book','A Writer','audio'),(3,'Moon Book','A Writer','ebook')");
  const releaseList = [
    { id: 'bad', title: 'Moon Book A Writer PDF', language: 'fr', size: 400, seeders: 99 },
    { id: 'second', title: 'Moon Book A Writer EPUB', language: 'en', size: 400, seeders: 30 },
    { id: 'best', title: 'Moon Book A Writer EPUB Retail', language: 'en', size: 400, seeders: 2 }
  ];
  const attempts = [];
  let submissions = 0;
  let searches = 0;
  let ready = false;
  const hash = 'a'.repeat(40);
  const deps = {
    mediaRoot, mediaPath: name => realpath(join(mediaRoot, name)), error: (status, message) => Object.assign(new Error(message), { status }),
    sources: { search: async title => {
      searches++;
      return { results: title.format === 'ebook' ? releaseList : [], failures: [] };
    }, resolve: async (title, id) => {
      attempts.push(id);
      return { hash, magnet: 'magnet:test' };
    } },
    downloader: { info: async () => submissions ? { progress: +ready, amount_left: +!ready, save_path: '/downloads/' + hash } : undefined,
      add: async () => { submissions++; }, files: async () => [{ name: 'Moon Book.epub', progress: 1 }] }
  };
  let profile = profiles(db, deps.error);
  profile.save('ebook', { language: 'en', formats: ['epub'], minBytes: 10, maxBytes: 1000, preferred: ['Retail'] });
  const ranked = rank({ title: 'Moon Book', author: 'A Writer', format: 'ebook' }, releaseList, profile.get('ebook'));
  assert.deepEqual(ranked.map(row => [row.id, row.rank]), [['best', 1], ['second', 2], ['bad', null]]);
  let worker = automation({ ...deps, db, profiles: profile });
  await worker.tick();
  assert.equal(searches, 0);
  worker.save({ enabled: true, retryMinutes: 1, ebookRoot: 'ebooks', audioRoot: '' });
  await worker.tick();
  assert.equal(submissions, 1);
  assert.equal(attempts[0], 'best');
  assert.match(worker.status(3).detail, /already assigned/);
  assert.equal(worker.status(2).state, 'wanted');
  db.close();
  db = new DatabaseSync(database);
  profile = profiles(db, deps.error);
  worker = automation({ ...deps, db, profiles: profile });
  await mkdir(join(mediaRoot, '.downloads', hash), { recursive: true });
  await writeFile(join(mediaRoot, '.downloads', hash, 'Moon Book.epub'), 'book data');
  ready = true;
  worker.retry(1);
  await worker.tick();
  await worker.tick();
  assert.equal(submissions, 1);
  assert.equal(worker.status(1).state, 'imported');
  const [path] = JSON.parse(db.prepare('SELECT files FROM titles WHERE id=1').get().files);
  assert.match(path, /^ebooks\//);
  assert.equal(await readFile(join(mediaRoot, path), 'utf8'), 'book data');
  assert.equal(await readFile(join(mediaRoot, '.downloads', hash, 'Moon Book.epub'), 'utf8'), 'book data');
});

test('a wanted title is searched again when due and ambiguous completed files are held', async () => {
  const db = new DatabaseSync(':memory:');
  db.exec("CREATE TABLE titles(id INTEGER PRIMARY KEY,title TEXT,author TEXT,format TEXT,files TEXT DEFAULT '[]',request_status TEXT); CREATE TABLE downloads(title_id INTEGER PRIMARY KEY,hash TEXT UNIQUE); INSERT INTO titles(id,title,author,format,request_status) VALUES(1,'Moon Book','A Writer','ebook','approved')");
  const hash = 'f'.repeat(40);
  let available = false;
  let searches = 0;
  const error = (status, message) => Object.assign(new Error(message), { status });
  const worker = automation({ db, error, profiles: profiles(db, error),
    mediaPath: async () => assert.fail('Review must not access or import ambiguous files'),
    sources: {
      async search() {
        searches++;
        return { results: available ? [{ title: 'Moon Book A Writer EPUB', seeders: 3 }] : [], failures: [] };
      },
      resolve: async () => ({ hash, magnet: 'magnet:mock' })
    },
    downloader: {
      info: async () => ({ progress: 1, amount_left: 0, save_path: '/downloads/' + hash }),
      files: async () => [{ name: 'Moon Book.epub', progress: 1 }, { name: 'Moon Book 2.epub', progress: 1 }]
    }
  });
  try {
    worker.save({ enabled: true, retryMinutes: 1, ebookRoot: '', audioRoot: '' });
    await worker.tick();
    assert.equal(worker.status(1).state, 'wanted');
    assert.ok(worker.status(1).nextAt > Date.now());
    available = true;
    await worker.tick();
    assert.equal(searches, 1);
    db.exec('UPDATE acquisition_jobs SET next_at=0');
    await worker.tick();
    assert.equal(searches, 2);
    assert.equal(worker.status(1).state, 'review');
    assert.equal(db.prepare('SELECT files FROM titles').get().files, '[]');
    await worker.tick();
    assert.equal(searches, 2);
  } finally { db.close(); }
});

test('ebook bundles and mixed audiobook tracks require review', async () => {
  const { matchFiles, extensions } = await import('./release-profiles.mjs');
  assert.deepEqual(matchFiles({ title: 'Moon Book', format: 'ebook' },
    ['Moon Book.epub', 'Other.epub'], { formats: extensions('ebook') }), []);
  assert.deepEqual(matchFiles({ title: 'Moon Book', format: 'audio' },
    ['Moon Book/01.mp3', 'Other/02.mp3'], { formats: extensions('audio') }), []);
});
