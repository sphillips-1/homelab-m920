import { readdir } from 'node:fs/promises';
import { basename, extname, join, resolve } from 'node:path';
import { stdin } from 'node:process';
import { DatabaseSync } from 'node:sqlite';
import { mediaTypes } from './media-types.mjs';

const mount = 'holyarrs-audiobooks';
const data = resolve(process.env.FOLIO_DATA ?? 'data');
const db = new DatabaseSync(join(data, 'folio.sqlite'));
db.exec(`
  PRAGMA busy_timeout = 5000;
  CREATE TABLE IF NOT EXISTS library_imports (
    name TEXT PRIMARY KEY,
    completed_at INTEGER NOT NULL
  );
`);
const marker = mount;
const completion = db.prepare('SELECT 1 FROM library_imports WHERE name = ?');

if (process.argv.includes('--pending')) {
  console.log(completion.get(marker) ? 'no' : 'yes');
  db.close();
} else {
  await importLibrary();
  db.close();
}

async function inventory(folder, prefix = '') {
  const files = [];
  for (const entry of await readdir(folder, { withFileTypes: true })) {
    if (entry.name.startsWith('.') || (!prefix && entry.name === 'Folio' && process.env.FOLIO_ABS_IMPORT_ROOT)) continue;
    const key = prefix + entry.name;
    if (entry.isDirectory()) files.push(...await inventory(join(folder, entry.name), key + '/'));
    if (entry.isFile() && mediaTypes[extname(entry.name).toLowerCase()]?.startsWith('audio/')) files.push(key);
  }
  return files;
}

function catalogPath(path) {
  if (typeof path !== 'string' || !path.startsWith('/audiobooks/')) return null;
  const relativePath = path.slice('/audiobooks/'.length).replace(/^Books\//, '');
  return process.env.FOLIO_ABS_IMPORT_ROOT && relativePath.startsWith('Folio/') ? null : relativePath;
}

function fromFolders(files) {
  const groups = new Map();
  for (const file of files) {
    const segments = file.split('/');
    const filename = segments.pop();
    const titleFromFile = basename(filename, extname(filename));
    while (segments.length > 1 && /^(?:cd|disc|disk|part|volume|vol)[ ._-]*\d+$/i.test(segments.at(-1))) {
      segments.pop();
    }
    const folder = segments.join('/');
    const key = folder || file;
    if (!groups.has(key)) {
      groups.set(key, {
        work: 'holyarrs-folder:' + key,
        title: segments.at(-1) ?? titleFromFile,
        author: segments.length > 1 ? segments[0] : '',
        files: []
      });
    }
    groups.get(key).files.push(mount + '/' + file);
  }
  return [...groups.values()];
}

async function importLibrary() {
  const bytes = [];
  for await (const chunk of stdin) bytes.push(chunk);
  const catalog = JSON.parse(Buffer.concat(bytes));
  if (!Array.isArray(catalog)) throw new Error('Expected the Audiobookshelf catalog.');
  const files = (await inventory(join(data, 'media', mount))).sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
  if (!files.length) throw new Error('The HolyArrs mount contains no supported audiobook files.');

  const found = new Set(files);
  const knownTracks = new Set();
  const excluded = new Set();
  const playable = new Set();
  let unavailable = 0;
  const books = [];
  for (const item of catalog) {
    const tracks = new Set();
    for (const track of item.tracks) {
      const path = catalogPath(track.path);
      if (!path) continue;
      if (found.has(path)) {
        knownTracks.add(path);
        if (track.excluded) excluded.add(path);
        else {
          playable.add(path);
          tracks.add(mount + '/' + path);
        }
      } else if (!track.excluded) {
        unavailable++;
      }
    }
    if (tracks.size) books.push({
      work: 'audiobookshelf:' + item.id,
      title: item.title?.trim() || 'Untitled audiobook',
      author: item.author,
      files: [...tracks]
    });
  }
  const folderBooks = fromFolders(files.filter(file => !knownTracks.has(file)));
  books.push(...folderBooks);
  const result = linkBooks(books);
  console.log(JSON.stringify({
    ...result,
    catalogBooks: books.length - folderBooks.length,
    folderBooks: folderBooks.length,
    supportedFiles: files.length,
    excludedFiles: [...excluded].filter(file => !playable.has(file)).length,
    catalogTracksUnavailable: unavailable
  }));
}

function linkBooks(books) {
  const byWork = new Map();
  const byFile = new Map();
  const insert = db.prepare(`
    INSERT INTO titles(work,title,author,cover,format,files) VALUES(?,?,?,'','audio',?)
    RETURNING id
  `);
  const update = db.prepare('UPDATE titles SET files = ? WHERE id = ?');
  const remember = row => {
    byWork.set(row.work, row);
    for (const file of row.files) {
      if (!byFile.has(file)) byFile.set(file, row);
    }
  };

  let added = 0;
  let extended = 0;
  let alreadyLinked = 0;
  db.exec('BEGIN IMMEDIATE');
  try {
    for (const row of db.prepare("SELECT id, work, files FROM titles WHERE format = 'audio'").all()) {
      remember({ ...row, files: JSON.parse(row.files) });
    }
    for (const book of books) {
      const pending = book.files.filter(file => !byFile.has(file));
      if (!pending.length) {
        alreadyLinked++;
        continue;
      }
      const attached = new Set(book.files.map(file => byFile.get(file)).filter(Boolean));
      const [single] = attached;
      const target = byWork.get(book.work) ??
        (attached.size === 1 && single.files.every(file => book.files.includes(file)) ? single : null);
      if (target) {
        const allowed = new Set([...target.files, ...pending]);
        const files = [...new Set([...book.files.filter(file => allowed.has(file)), ...target.files])];
        update.run(JSON.stringify(files), target.id);
        remember({ ...target, files });
        extended++;
      } else {
        const { id } = insert.get(book.work, book.title, book.author ?? '', JSON.stringify(pending));
        remember({ id, work: book.work, files: pending });
        added++;
      }
    }
    db.prepare('INSERT OR REPLACE INTO library_imports VALUES (?, ?)').run(marker, Date.now());
    db.exec('COMMIT');
  } catch (error) {
    db.exec('ROLLBACK');
    throw error;
  }
  const linkedFiles = new Set(books.flatMap(book => book.files.filter(file => byFile.has(file)))).size;
  return { added, extended, alreadyLinked, linkedFiles };
}
