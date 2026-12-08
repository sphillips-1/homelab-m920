import { words } from './release-profiles.mjs';

export function monitoring({ db, hardcover, requests, error, fetchRequest = fetch }) {
  db.exec(`
    CREATE TABLE IF NOT EXISTS follows (
      id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, kind TEXT NOT NULL,
      target TEXT NOT NULL, name TEXT NOT NULL, format TEXT NOT NULL, auto_request INTEGER NOT NULL,
      next_at INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '',
      UNIQUE(actor,kind,target,format)
    );
    CREATE TABLE IF NOT EXISTS follow_books (
      follow_id INTEGER NOT NULL REFERENCES follows(id) ON DELETE CASCADE,
      work TEXT NOT NULL, title TEXT NOT NULL, author TEXT NOT NULL, release_date TEXT,
      PRIMARY KEY(follow_id,work)
    );
  `);
  const one = db.prepare('SELECT id,kind,target,name,format,auto_request,detail FROM follows WHERE id=? AND actor=?');
  let running = false;

  function save(actor, { kind, target, name, format, autoRequest }) {
    if (!['author', 'series'].includes(kind) || typeof name !== 'string' || !name.trim() || name.length > 150 ||
        !['ebook', 'audio'].includes(format) || typeof autoRequest !== 'boolean' ||
        (kind === 'series' && (!hardcover.enabled || typeof target !== 'string' || !/^[1-9]\d{0,9}$/.test(target) ||
          Number(target) > 2147483647))) throw error(400, 'Choose a catalog author or series and a format.');
    if (db.prepare('SELECT count(*) AS total FROM follows WHERE actor=?').get(actor).total >= 100) {
      throw error(409, 'You can follow up to 100 authors and series.');
    }
    const id = db.prepare(`INSERT INTO follows(actor,kind,target,name,format,auto_request) VALUES (?,?,?,?,?,?)
      ON CONFLICT(actor,kind,target,format) DO UPDATE SET name=excluded.name,auto_request=excluded.auto_request,next_at=0 RETURNING id`)
      .get(actor, kind, kind === 'author' ? words(name) : target, name.trim(), format, +autoRequest).id;
    return one.get(id, actor);
  }

  async function authorBooks(name) {
    const params = new URLSearchParams({ author: name, fields: 'key,title,author_name', limit: '50', sort: 'new' });
    const response = await fetchRequest('https://openlibrary.org/search.json?' + params, {
      signal: AbortSignal.timeout(8000), headers: { 'User-Agent': 'Folio/0.1 (personal library)' }
    });
    if (!response.ok) throw new Error();
    const result = await response.json();
    return result.docs.filter(item => item.author_name?.some(author => words(author) === words(name))).map(item => ({
      work: item.key.split('/').pop(), title: item.title, author: name
    }));
  }

  async function refresh() {
    if (running) return;
    running = true;
    try {
      const due = db.prepare('SELECT * FROM follows WHERE next_at<=? ORDER BY next_at,id LIMIT 20').all(Date.now());
      for (const follow of due) {
        try {
          const books = follow.kind === 'author' ? await authorBooks(follow.name) : await hardcover.volumes(Number(follow.target));
          if (!one.get(follow.id, follow.actor)) continue;
          const store = db.prepare('INSERT OR REPLACE INTO follow_books VALUES (?,?,?,?,?)');
          for (const book of books) {
            const { work, title, author = '', releaseDate } = book;
            if (typeof work !== 'string' || typeof title !== 'string' || !title.trim() || title.length > 400 || author.length > 400) continue;
            const date = /^\d{4}-\d{2}-\d{2}$/.test(releaseDate ?? '') ? releaseDate : null;
            store.run(follow.id, work, title, author, date);
            if (follow.auto_request && (!date || date <= new Date().toISOString().slice(0, 10))) {
              requests.create({ work, title, author, format: follow.format }, 'requester', follow.actor);
            }
          }
          db.prepare("UPDATE follows SET next_at=?,detail='' WHERE id=?").run(Date.now() + 86400000, follow.id);
        } catch {
          db.prepare('UPDATE follows SET next_at=?,detail=? WHERE id=?')
            .run(Date.now() + 3600000, 'Catalog refresh failed. Check the catalog connection and follow details.', follow.id);
        }
      }
    } finally { running = false; }
  }

  return { save, refresh,
    remove: (id, actor) => db.prepare('DELETE FROM follows WHERE id=? AND actor=?').run(id, actor),
    list: actor => db.prepare('SELECT id,kind,target,name,format,auto_request,detail FROM follows WHERE actor=? ORDER BY id').all(actor),
    books: actor => db.prepare(`SELECT b.work,b.title,b.author,b.release_date,f.format,f.name AS follow
      FROM follow_books b JOIN follows f ON f.id=b.follow_id WHERE f.actor=? ORDER BY b.release_date IS NULL,b.release_date,b.title LIMIT 500`).all(actor) };
}
