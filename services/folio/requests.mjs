import { words } from './release-profiles.mjs';

export function requests(db, error, emit = () => {}) {
  const columns = db.prepare('PRAGMA table_info(titles)').all();
  if (!columns.some(column => column.name === 'request_status')) {
    db.exec("ALTER TABLE titles ADD COLUMN request_status TEXT NOT NULL DEFAULT 'approved'");
  }
  if (!columns.some(column => column.name === 'requested_by')) db.exec('ALTER TABLE titles ADD COLUMN requested_by TEXT');
  db.exec(`
    CREATE TABLE IF NOT EXISTS request_history (
      id INTEGER PRIMARY KEY, title_id INTEGER NOT NULL, title TEXT NOT NULL, format TEXT NOT NULL,
      action TEXT NOT NULL, actor TEXT, reason TEXT NOT NULL, at INTEGER NOT NULL
    );
    CREATE INDEX IF NOT EXISTS request_history_title ON request_history(title_id,id);
  `);
  const event = db.prepare('INSERT INTO request_history(title_id,title,format,action,actor,reason,at) VALUES (?,?,?,?,?,?,?)');
  const find = db.prepare('SELECT * FROM titles WHERE work=? AND format=?');
  const byFormat = db.prepare('SELECT * FROM titles WHERE format=?');
  const insert = db.prepare(`
    INSERT INTO titles(id,work,title,author,cover,format,request_status,requested_by)
    VALUES (max(coalesce((SELECT max(id) FROM titles),0),
                coalesce((SELECT max(title_id) FROM request_history),0))+1,?,?,?,?,?,?,?)
    RETURNING *
  `);

  function create(book, role, actor) {
    const { work, title, author = '', cover = '', format } = book;
    if (typeof title !== 'string' || !title.trim() || title.length > 400 ||
        typeof author !== 'string' || author.length > 400 ||
        typeof cover !== 'string' || !/^(?:id:\d+|isbn:\d{10,13})?$/.test(cover) ||
        !['ebook', 'audio'].includes(format) ||
        (work !== undefined && (typeof work !== 'string' || !/^(?:OL\d+W|hardcover:[1-9]\d{0,9})$/.test(work)))) {
      throw error(400, 'Enter a valid title and format.');
    }
    if (role === 'requester' && !actor) throw error(403, 'Sign out and sign back in to place requests.');
    const key = work ?? 'manual:' + JSON.stringify([title.trim().toLowerCase(), author.trim().toLowerCase()]);
    const identity = words(title);
    const writer = words(author);
    const status = role === 'requester' ? 'pending' : 'approved';
    db.exec('BEGIN IMMEDIATE');
    let created;
    try {
      const duplicate = find.get(key, format) ?? (writer && identity ? byFormat.all(format).find(row =>
        words(row.title) === identity && words(row.author) === writer) : null);
      if (duplicate) {
        db.exec('COMMIT');
        return duplicate;
      }
      created = insert.get(key, title.trim(), author.trim(), cover, format, status, actor);
      event.run(created.id, created.title, format, 'requested', actor, '', Date.now());
      if (status === 'approved') {
        event.run(created.id, created.title, format, 'approved', actor, '', Date.now());
        emit('approval', created);
      }
      db.exec('COMMIT');
    } catch (problem) {
      db.exec('ROLLBACK');
      throw problem;
    }
    return created;
  }

  function decide(id, action, reason = '', actor) {
    if (!['approved', 'denied'].includes(action) || typeof reason !== 'string' || reason.length > 500) {
      throw error(400, 'Choose approve or deny and enter a reason up to 500 characters.');
    }
    db.exec('BEGIN IMMEDIATE');
    let title;
    try {
      title = db.prepare("UPDATE titles SET request_status=? WHERE id=? AND request_status='pending' RETURNING *").get(action, id);
      if (!title) throw error(409, 'Only pending requests can be decided.');
      event.run(id, title.title, title.format, action, actor, reason, Date.now());
        db.exec('COMMIT');
    } catch (problem) {
      db.exec('ROLLBACK');
      throw problem;
    }
    return title;
  }

  function remove(title, actor) {
    db.exec('BEGIN IMMEDIATE');
    try {
      db.prepare('DELETE FROM titles WHERE id=?').run(title.id);
      event.run(title.id, title.title, title.format, 'removed', actor, '', Date.now());
      db.exec('COMMIT');
    } catch (problem) {
      db.exec('ROLLBACK');
      throw problem;
    }
  }

  return { create, decide, remove,
    history: before => db.prepare('SELECT id,title_id,title,format,action,reason,at FROM request_history WHERE id<? ORDER BY id DESC LIMIT 100').all(before) };
}
