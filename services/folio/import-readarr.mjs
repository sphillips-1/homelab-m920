import { readFile, realpath, stat } from 'node:fs/promises';
import { extname, join, relative, resolve } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { safeParts } from './automation.mjs';
import { extensions, words } from './release-profiles.mjs';

async function importLibrary() {
  const [manifest, mode] = process.argv.slice(2);
  if (!manifest || (mode && mode !== '--apply')) throw new Error();
  const books = JSON.parse(await readFile(manifest, 'utf8'));
  if (!Array.isArray(books)) throw new Error();
  const data = resolve(process.env.FOLIO_DATA ?? 'data');
  const media = await realpath(join(data, 'media'));
  const db = new DatabaseSync(join(data, 'folio.sqlite'), { readOnly: mode !== '--apply' });
  const counts = { linked: 0, existing: 0, invalid: 0, conflicts: 0, applied: mode === '--apply' };
  try {
    const existing = db.prepare('SELECT * FROM titles').all();
    const seenFiles = new Set(existing.flatMap(row => JSON.parse(row.files)));
    const byWork = new Map(existing.map(book => [book.format + ':' + book.work, book]));
    const byBook = new Map(existing.map(book => [book.format + ':' + words(book.title) + ':' + words(book.author), book]));
    if (counts.applied) db.exec('BEGIN IMMEDIATE');
    for (const item of books) {
      const { id, title, author = '', format, files } = item ?? {};
      if (typeof id !== 'string' || !/^[\w.-]{1,80}$/.test(id) || typeof title !== 'string' ||
          !title.trim() || title.length > 400 || typeof author !== 'string' || author.length > 400 ||
          !['ebook', 'audio'].includes(format) || !Array.isArray(files) || !files.length || files.length > 1000 ||
          !files.every(name => safeParts(name) && extensions(format).includes(extname(name).slice(1).toLowerCase()))) {
        counts.invalid++;
        continue;
      }
      const valid = await Promise.all(files.map(async name => {
        const path = resolve(media, name);
        const actual = await realpath(path).catch(() => null);
        return actual && !relative(path, actual) && (await stat(path)).isFile();
      }));
      if (!valid.every(Boolean)) {
        counts.invalid++;
        continue;
      }
      const work = 'readarr:' + id;
      const key = format + ':' + words(title) + ':' + words(author);
      const match = byWork.get(format + ':' + work) ?? byBook.get(key);
      if (match && JSON.parse(match.files).length) {
        counts.existing++;
        continue;
      }
      if (files.some(file => seenFiles.has(file))) {
        counts.conflicts++;
        continue;
      }
      const linked = JSON.stringify([...new Set(files)]);
      if (counts.applied) {
        if (match) {
          db.prepare("UPDATE titles SET files=?,request_status='approved' WHERE id=?").run(linked, match.id);
        } else {
          db.prepare("INSERT INTO titles(work,title,author,cover,format,files) VALUES (?,?,?,'',?,?)")
            .run(work, title.trim(), author.trim(), format, linked);
        }
      }
      const row = { files: linked };
      byWork.set(format + ':' + work, row);
      byBook.set(key, row);
      for (const file of files) seenFiles.add(file);
      counts.linked++;
    }
    if (counts.applied) db.exec('COMMIT');
    console.log(JSON.stringify(counts));
  } finally { db.close(); }
}

importLibrary().catch(() => {
  console.error('Readarr import failed. Check the manifest, mounted paths and Booksnatch database.');
  process.exitCode = 1;
});
