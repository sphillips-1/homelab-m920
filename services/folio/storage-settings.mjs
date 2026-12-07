export const videoMediaRoot = '/srv/homelab/video-data/media';
export const defaultMediaPath = videoMediaRoot + '/audiobooks/Books';

export function initializeStorageSettings(db) {
  db.exec(`
    CREATE TABLE IF NOT EXISTS storage_settings (
      id INTEGER PRIMARY KEY CHECK(id = 1),
      settings TEXT NOT NULL
    );
  `);
}

export function readStorageSettings(db) {
  const table = db.prepare("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'storage_settings'");
  if (!table.get()) return null;
  const row = db.prepare('SELECT settings FROM storage_settings WHERE id = 1').get();
  return row ? JSON.parse(row.settings) : null;
}

export function validateStorageSettings(value) {
  const { enabled, source, reimport } = value;
  if (typeof enabled !== 'boolean' || typeof reimport !== 'boolean' || typeof source !== 'string') return null;
  const path = source.trim();
  if (path.length > 1024 || !path.startsWith(videoMediaRoot + '/') ||
      /[\x00-\x1f\x7f\\]/.test(path) ||
      path.slice(videoMediaRoot.length + 1).split('/').some(part => !part || part === '.' || part === '..')) {
    return null;
  }
  return { enabled, source: path, reimport };
}

export function storageAdmin(db, readBody, json, error) {
  initializeStorageSettings(db);
  const running = {
    enabled: process.env.FOLIO_HOLYARRS_MEDIA !== 'false',
    source: process.env.FOLIO_HOLYARRS_MEDIA_PATH || defaultMediaPath,
    reimport: process.env.FOLIO_REIMPORT_AUDIOBOOKS === 'true'
  };
  const defaults = {
    enabled: process.env.FOLIO_DEFAULT_HOLYARRS_MEDIA !== 'false',
    source: process.env.FOLIO_DEFAULT_HOLYARRS_MEDIA_PATH || defaultMediaPath,
    reimport: process.env.FOLIO_DEFAULT_REIMPORT_AUDIOBOOKS === 'true'
  };
  const save = db.prepare('INSERT INTO storage_settings VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET settings = excluded.settings');
  return async (req, res) => {
    if (req.method === 'GET') return json(res, { running, defaults, saved: readStorageSettings(db) });
    if (req.method === 'DELETE') {
      await readBody(req);
      db.prepare('DELETE FROM storage_settings WHERE id = 1').run();
      return json(res, { running, defaults, saved: null });
    }
    if (req.method !== 'PUT') throw error(405, 'Method unavailable.');
    const saved = validateStorageSettings(await readBody(req));
    if (!saved) throw error(400, 'Choose a directory beneath ' + videoMediaRoot + ' and valid storage options.');
    save.run(JSON.stringify(saved));
    return json(res, { running, defaults, saved });
  };
}
