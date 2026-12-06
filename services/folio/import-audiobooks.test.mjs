import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const run = (name, args, options = {}) => {
  const result = spawnSync(process.execPath, [fileURLToPath(new URL(name, import.meta.url)), ...args], {
    encoding: 'utf8', ...options
  });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.trim();
};

test('imports catalogued and uncatalogued audio without duplicate Folio links', () => {
  const data = mkdtempSync(join(tmpdir(), 'folio-bulk-import-'));
  try {
    const shared = 'holyarrs-audiobooks/';
    const tracks = ['Writer/Series/Book/02.mp3', 'Writer/Series/Book/01.mp3'];
    const bonus = 'Writer/Series/Book/bonus.mp3';
    for (const file of [...tracks, bonus, 'Fallback/Disc 2/01.m4b', 'Fallback/Disc 1/01.m4b', 'Standalone.aac', 'Other.epub']) {
      const path = join(data, 'media', shared, file);
      mkdirSync(dirname(path), { recursive: true });
      writeFileSync(path, 'unchanged');
    }
    const catalogPath = join(data, 'absdatabase.sqlite');
    const catalog = new DatabaseSync(catalogPath);
    catalog.exec(`
      CREATE TABLE libraryItems (id, mediaId, path, mediaType, isMissing, isInvalid);
      CREATE TABLE books (id, title, audioFiles);
      CREATE TABLE bookAuthors (bookId, authorId);
      CREATE TABLE authors (id, name);
      INSERT INTO libraryItems VALUES ('a', 'b', '/audiobooks/Books/Writer/Series/Book', 'book', 0, 0);
      INSERT INTO bookAuthors VALUES ('b', 'c');
      INSERT INTO authors VALUES ('c', 'Catalog Author');
    `);
    const metadata = [...tracks, bonus, 'gone.mp3'].map((name, index) => ({
      metadata: { path: (index % 2 ? '/audiobooks/' : '/audiobooks/Books/') + name },
      exclude: name === bonus
    }));
    catalog.prepare("INSERT INTO books VALUES ('b', 'Catalog title', ?)").run(JSON.stringify(metadata));
    catalog.close();

    const database = new DatabaseSync(join(data, 'folio.sqlite'));
    database.exec(`
      CREATE TABLE titles (id INTEGER PRIMARY KEY, work, title, author, cover, format, files, UNIQUE(work,format));
    `);
    database.prepare("INSERT INTO titles VALUES (1, 'manual', 'My book title', '', '', 'audio', ?)")
      .run(JSON.stringify([shared + tracks[1]]));

    const manifest = run('./deploy/read-audiobookshelf-catalog.mjs', [catalogPath]);
    assert.equal(JSON.parse(manifest)[0].author, 'Catalog Author');
    const options = { env: { ...process.env, FOLIO_DATA: data }, input: manifest };
    assert.equal(run('./import-audiobooks.mjs', ['--pending'], options), 'yes');
    const first = JSON.parse(run('./import-audiobooks.mjs', [], options));
    assert.deepEqual(first, {
      added: 2, extended: 1, alreadyLinked: 0, linkedFiles: 5,
      catalogBooks: 1, folderBooks: 2, supportedFiles: 6, excludedFiles: 1, catalogTracksUnavailable: 1
    });
    const rows = database.prepare('SELECT title, files FROM titles ORDER BY id').all();
    assert.equal(rows[0].title, 'My book title');
    assert.deepEqual(JSON.parse(rows[0].files), tracks.map(file => shared + file));
    assert.deepEqual(JSON.parse(rows[1].files), [
      shared + 'Fallback/Disc 1/01.m4b', shared + 'Fallback/Disc 2/01.m4b'
    ]);
    assert.equal(run('./import-audiobooks.mjs', ['--pending'], options), 'no');
    const second = JSON.parse(run('./import-audiobooks.mjs', [], options));
    assert.equal(second.added + second.extended, 0);
    assert.deepEqual(database.prepare('SELECT title, files FROM titles ORDER BY id').all(), rows);
    database.close();
  } finally {
    rmSync(data, { recursive: true, force: true });
  }
});
