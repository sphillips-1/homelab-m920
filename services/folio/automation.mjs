import { env } from 'node:process';
import { constants, createReadStream } from 'node:fs';
import { copyFile, link, mkdir, realpath, unlink } from 'node:fs/promises';
import { createHash, randomUUID } from 'node:crypto';
import { basename, extname, relative, resolve } from 'node:path';
import { matchFiles, rank } from './release-profiles.mjs';

export const safeParts = path => typeof path === 'string' && path.split('/').every(part =>
  part && part !== '.' && part !== '..' && !/[\\:\x00-\x1f]/.test(part));
const safeName = value => value.replace(/[^\p{L}\p{N} ._-]/gu, '_').trim().slice(0, 90).replace(/[. ]+$/, '') || 'Unknown';

async function digest(path) {
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(path)) hash.update(chunk);
  return hash.digest('hex');
}

async function organize(title, files, root, mediaRoot, mediaPath, error) {
  if (!root) return files;
  const destination = root + '/' + safeName(title.author) + '/' + safeName(title.title) + ' [' + title.id + ']';
  let folder = mediaRoot;
  for (const part of destination.split('/')) {
    const next = resolve(folder, part);
    await mkdir(next).catch(problem => { if (problem.code !== 'EEXIST') throw problem; });
    folder = await realpath(next);
    if (relative(next, folder)) throw error(409, 'An organized import directory is redirected. Check the library mount.');
  }
  const linked = [];
  for (const [index, file] of files.entries()) {
    const ext = extname(file);
    const target = destination + '/' + String(index + 1).padStart(3, '0') + ' ' + safeName(basename(file, ext)) + ext;
    const output = resolve(mediaRoot, target);
    const input = await mediaPath(file);
    try {
      try { await link(input, output); }
      catch (problem) {
        if (!['EXDEV', 'EPERM', 'EACCES', 'ENOTSUP', 'EMLINK', 'EROFS'].includes(problem.code)) throw problem;
        const temporary = output + '.' + randomUUID() + '.part';
        try {
          await copyFile(input, temporary, constants.COPYFILE_EXCL);
          try { await link(temporary, output); }
          catch (problem) {
            if (!['EPERM', 'ENOTSUP', 'EMLINK'].includes(problem.code)) throw problem;
            await copyFile(temporary, output, constants.COPYFILE_EXCL);
          }
        } finally { await unlink(temporary).catch(() => {}); }
      }
    } catch (problem) {
      if (problem.code !== 'EEXIST') throw problem;
      const existing = await mediaPath(target);
      if (relative(output, existing) || await digest(input) !== await digest(existing)) {
        throw error(409, 'The organized import destination already contains different data. Move the conflicting file before retrying.');
      }
    }
    linked.push(target);
  }
  return linked;
}

export function automation({ db, sources, downloader, profiles, mediaRoot, mediaPath, error, emit = () => {} }) {
  db.exec('CREATE TABLE IF NOT EXISTS automation_settings (id INTEGER PRIMARY KEY CHECK(id=1), settings TEXT NOT NULL)');
  db.exec("CREATE TABLE IF NOT EXISTS acquisition_jobs (title_id INTEGER PRIMARY KEY REFERENCES titles(id) ON DELETE CASCADE, state TEXT NOT NULL, next_at INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '', hash TEXT UNIQUE, magnet TEXT, torrent BLOB)");
  const getJob = db.prepare('SELECT * FROM acquisition_jobs WHERE title_id=?');
  const getStatus = db.prepare('SELECT state,detail,next_at,hash,torrent IS NOT NULL AS has_payload FROM acquisition_jobs WHERE title_id=?');
  const getTitle = db.prepare('SELECT * FROM titles WHERE id=?');
  const ownHash = db.prepare('SELECT title_id FROM downloads WHERE hash=?');
  const acquiredHash = db.prepare('SELECT title_id FROM acquisition_jobs WHERE hash=?');
  const reserve = db.prepare('INSERT OR IGNORE INTO downloads VALUES (?,?)');
  const current = new Set();
  let running = false;
  function settings() {
    const saved = JSON.parse(db.prepare('SELECT settings FROM automation_settings WHERE id=1').get()?.settings ?? '{}');
    return { enabled: false, retryMinutes: 60, ebookRoot: '', stopSeedingAudio: false, ...saved,
      audioRoot: saved.audioRoot || env.FOLIO_ABS_IMPORT_ROOT || '' };
  }

  function importFiles(title, files, config = settings()) {
    return organize(title, files, config[title.format + 'Root'], mediaRoot, mediaPath, error);
  }

  function save({ enabled, retryMinutes, ebookRoot, audioRoot, stopSeedingAudio = false }) {
    if (typeof enabled !== 'boolean' || !Number.isInteger(retryMinutes) || retryMinutes < 1 || retryMinutes > 10080 ||
        ![ebookRoot, audioRoot].every(root => root === '' || (typeof root === 'string' && root.length <= 200 &&
          safeParts(root) && !root.startsWith('.')))) throw error(400, 'Use relative media roots and a retry interval from 1 to 10080 minutes.');
    if (typeof stopSeedingAudio !== 'boolean' || (stopSeedingAudio && !audioRoot)) {
      throw error(400, 'Choose an organized audiobook import root before enabling download removal.');
    }
    for (const root of [ebookRoot, audioRoot]) {
      const parts = root.split('/');
      if (parts.some((_, index) => downloader.isDownloadRoot?.(parts.slice(0, index + 1).join('/')))) {
        throw error(400, 'Choose an import root outside the downloader folders.');
      }
    }
    const saved = { enabled, retryMinutes, ebookRoot, audioRoot, stopSeedingAudio };
    db.prepare('INSERT OR REPLACE INTO automation_settings VALUES (1,?)').run(JSON.stringify(saved));
    return saved;
  }

  function update(id, state, detail = '', delay = 0) {
    db.prepare('UPDATE acquisition_jobs SET state=?,detail=?,next_at=? WHERE title_id=?').run(state, detail, Date.now() + delay, id);
  }

  function review(title, detail) {
    if (getJob.get(title.id)?.detail !== detail) emit('failure', title, detail);
    update(title.id, 'review', detail);
  }

  async function poll(title, job, config) {
    const torrent = await downloader.info(job.hash);
    if (!torrent) {
      if (job.state === 'downloading') return update(title.id, 'downloading', 'Download missing from the client. Restore it to resume.', 60000);
      await downloader.add(job.magnet, job.hash, job.torrent);
      update(title.id, 'submitting', 'Waiting for the client to report the release.', 60000);
      return;
    }
    if (job.state === 'submitting') {
      db.exec('BEGIN IMMEDIATE');
      try {
        update(title.id, 'downloading');
        db.prepare('UPDATE acquisition_jobs SET magnet=NULL,torrent=NULL WHERE title_id=?').run(title.id);
        emit('grab', title);
        db.exec('COMMIT');
      } catch (problem) {
        db.exec('ROLLBACK');
        throw problem;
      }
    }
    if (['error', 'missingFiles'].includes(torrent.state)) {
      const detail = 'Download client reports ' + torrent.state + '. Check the client queue and history.';
      if (job.detail !== detail) emit('failure', title, detail);
      return update(title.id, 'downloading', detail, 60000);
    }
    if (torrent.progress !== 1 || torrent.amount_left !== 0) return update(title.id, 'downloading', '', 15000);
    if (torrent.save_path?.replace(/\/$/, '') !== '/downloads/' + job.hash) {
      return review(title, 'Download completed outside Booksnatch’s expected download directory.');
    }
    const entries = await downloader.files(job.hash);
    const candidates = new Map(entries.filter(entry => entry.progress === 1 && safeParts(entry.name))
      .map(entry => [entry.name, entry.path ?? '.downloads/' + job.hash + '/' + entry.name]));
    const selected = matchFiles(title, [...candidates.keys()], profiles.get(title.format));
    if (!selected.length || selected.length > 1000) {
      return review(title, 'Downloaded files could not be matched unambiguously. Review Download status to link them manually.');
    }
    const files = selected.map(name => candidates.get(name))
      .sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
    for (const file of files) {
      const actual = await mediaPath(file);
      if (relative(resolve(mediaRoot, file), actual)) {
        return review(title, 'A download file resolves through a symbolic link. Review the files manually.');
      }
    }
    if (getTitle.get(title.id)?.files !== '[]') return;
    await importCompleted(title, job.hash, files, config, entries);
  }

  async function importCompleted(title, hash, files, config = settings(), entries) {
    const root = config[title.format + 'Root'];
    const wantsRemoval = title.format === 'audio' && config.stopSeedingAudio;
    const supportedClient = wantsRemoval && downloader.canRemoveCompleted?.(hash);
    if (supportedClient && !root) throw error(409, 'Configure an organized audiobook import root first.');
    const prefix = '.downloads/' + hash + '/';
    const contents = supportedClient ? (entries ?? await downloader.files(hash)) : [];
    const canRemove = supportedClient && contents.length && contents.every(entry =>
      safeParts(entry.name) && !entry.path && (files.includes(prefix + entry.name) ||
        /\.(?:nfo|txt|jpe?g|png)$/i.test(entry.name)));
    const detail = wantsRemoval && !canRemove ? (supportedClient ?
      'Original download retained because additional files were not imported.' :
      'Automatic cleanup is available only for Booksnatch-managed qBittorrent downloads.') : '';
    const imported = await importFiles(title, files, config);
    db.exec('BEGIN IMMEDIATE');
    try {
      const saved = db.prepare("UPDATE titles SET files=? WHERE id=? AND files='[]' RETURNING *").get(JSON.stringify(imported), title.id);
      if (!saved) throw error(409, 'This title already has linked files.');
      db.prepare(`INSERT INTO acquisition_jobs(title_id,state,hash,detail) VALUES (?,?,?,?)
        ON CONFLICT(title_id) DO UPDATE SET state=excluded.state,hash=excluded.hash,detail=excluded.detail,next_at=0,magnet=NULL,torrent=NULL`)
        .run(title.id, canRemove ? 'cleanup' : 'imported', hash, detail);
      emit('import', title);
      db.exec('COMMIT');
      return saved;
    } catch (problem) {
      db.exec('ROLLBACK');
      throw problem;
    }
  }

  async function cleanup(title) {
    const job = getJob.get(title.id);
    try {
      const files = JSON.parse(title.files);
      if (!files.length || !downloader.canRemoveCompleted(job.hash)) throw error(409, 'The assigned qBittorrent client is unavailable.');
      for (const file of files) {
        if (!safeParts(file) || file.startsWith('.downloads/') ||
            relative(resolve(mediaRoot, file), await mediaPath(file))) {
          throw error(409, 'Booksnatch could not verify the organized audiobook paths.');
        }
      }
      await downloader.removeCompleted(job.hash);
      db.prepare('DELETE FROM downloads WHERE title_id=? AND hash=?').run(title.id, job.hash);
      update(title.id, 'imported', 'Download removed from qBittorrent.');
    } catch (problem) {
      const detail = 'Audiobook imported. Download cleanup pending. ' +
        (problem.status ? problem.message : 'Check qBittorrent and the organized library mount.');
      update(title.id, 'cleanup', detail, 60000);
      if (detail !== job.detail) emit('failure', title, detail);
    }
  }

  function remember(id, release) {
    db.prepare(`INSERT INTO acquisition_jobs(title_id,state,hash,magnet,torrent) VALUES (?,'submitting',?,?,?)
      ON CONFLICT(title_id) DO UPDATE SET state='submitting',hash=excluded.hash,magnet=excluded.magnet,torrent=excluded.torrent`)
      .run(id, release.hash, release.magnet ?? null, release.torrent ?? release.nzb ?? null);
  }

  async function acquire(title, delay) {
    const manual = db.prepare('SELECT hash FROM downloads WHERE title_id=?').get(title.id);
    if (manual) {
      db.prepare("UPDATE acquisition_jobs SET hash=?,state='downloading' WHERE title_id=?").run(manual.hash, title.id);
      return;
    }
    const search = await sources.search(title);
    const results = rank(title, search.results, profiles.get(title.format));
    let failure = '';
    for (const result of results.filter(result => result.eligible)) {
      const client = downloader.route?.(result.protocol ?? 'torrent', title.format);
      if (downloader.route && !client) {
        failure = 'No download client accepts ' + (result.protocol ?? 'torrent') + ' releases for this format.';
        continue;
      }
      let release;
      try { release = await sources.resolve(title, result.id); }
      catch (problem) { failure = problem.message; continue; }
      if (!settings().enabled || getTitle.get(title.id)?.files !== '[]') return;
      db.exec('BEGIN IMMEDIATE');
      try {
        const previous = acquiredHash.get(release.hash);
        if (previous && previous.title_id !== title.id) {
          failure = 'Matching release is already assigned to another request.';
          db.exec('ROLLBACK');
          continue;
        }
        reserve.run(title.id, release.hash);
        if (ownHash.get(release.hash)?.title_id !== title.id) {
          failure = 'Matching release is already assigned to another request.';
          db.exec('ROLLBACK');
          continue;
        }
        remember(title.id, release);
        if (client) downloader.bind(release.hash, client);
        db.exec('COMMIT');
        return;
      } catch (problem) {
        db.exec('ROLLBACK');
        throw problem;
      }
    }
    const detail = failure || (search.failures.length ? 'Source failures: ' + search.failures.join(', ') : 'No eligible release found.');
    if ((failure || search.failures.length) && getJob.get(title.id)?.detail !== detail) emit('failure', title, detail);
    update(title.id, 'wanted', detail, delay);
  }

  async function process(title, config) {
    const delay = config.retryMinutes * 60000;
    current.add(title.id);
    try {
      if (!getJob.get(title.id).hash) await acquire(title, delay);
      const job = getJob.get(title.id);
      if (job?.hash && getTitle.get(title.id)?.files === '[]') await poll(title, job, config);
    } catch (problem) {
      const importErrors = {
        ENOSPC: 'The organized import destination is out of space.',
        EROFS: 'The organized import destination is read-only.',
        EACCES: 'Booksnatch cannot read the download or write to the organized import destination.',
        EPERM: 'Booksnatch lacks permission to organize these files.',
        ENOENT: 'A download or library directory is no longer mounted.'
      };
      const detail = [404, 409, 502, 503].includes(problem.status) ? problem.message
        : importErrors[problem.code] ?? 'Could not import media. Check the download mount, permissions and destination files.';
      const latest = getJob.get(title.id);
      update(title.id, latest?.hash ? latest.state : 'wanted', detail, delay);
      if (latest?.detail !== detail && getTitle.get(title.id)) emit('failure', title, detail);
    } finally {
      current.delete(title.id);
    }
  }

  async function tick() {
    const config = settings();
    if (running) return;
    running = true;
    try {
      const pendingCleanup = db.prepare("SELECT titles.* FROM titles JOIN acquisition_jobs ON title_id=titles.id WHERE state='cleanup' AND next_at<=? ORDER BY next_at LIMIT 25").all(Date.now());
      for (const title of pendingCleanup) {
        if (!current.has(title.id)) await exclusive(title.id, () => cleanup(title));
      }
      if (!config.enabled) return;
      db.exec("INSERT OR IGNORE INTO acquisition_jobs(title_id,state) SELECT id,'wanted' FROM titles WHERE files='[]' AND request_status='approved'");
      const titles = db.prepare("SELECT titles.* FROM titles JOIN acquisition_jobs ON title_id=titles.id WHERE files='[]' AND request_status='approved' AND state IN ('wanted','submitting','downloading') AND next_at<=? ORDER BY next_at,titles.id LIMIT 25").all(Date.now());
      for (const title of titles) {
        if (!settings().enabled) break;
        if (!current.has(title.id) && getTitle.get(title.id)?.files === '[]') await process(title, config);
      }
    } finally { running = false; }
  }

  function retry(id) {
    if (current.has(id)) throw error(409, 'This request is being processed.');
    db.prepare("UPDATE acquisition_jobs SET state=CASE WHEN hash IS NULL THEN 'wanted' WHEN state='review' THEN 'downloading' ELSE state END, next_at=0 WHERE title_id=? AND state IN ('wanted','review','submitting','downloading','cleanup')").run(id);
  }

  async function exclusive(id, work) {
    if (current.has(id)) throw error(409, 'This request is being processed.');
    current.add(id);
    try { return await work(); }
    finally { current.delete(id); }
  }

  async function rearm(id) {
    return exclusive(id, async () => {
      const job = getJob.get(id);
      if (job?.state !== 'submitting' || !job.torrent || !downloader.canRearm?.(job.hash)) {
        throw error(409, 'This request has no unresolved Usenet submission.');
      }
      await downloader.rearm(job.hash);
    });
  }

  return { settings, save, importFiles, tick, retry, rearm, exclusive, remember, update, importCompleted, busy: id => current.has(id),
    status: id => {
      const job = getStatus.get(id);
      if (!job) return undefined;
      return { state: job.state, detail: job.detail, nextAt: job.next_at,
        canRearm: job.state === 'submitting' && Boolean(job.has_payload && downloader.canRearm?.(job.hash)) };
    } };
}
