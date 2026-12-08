import { readdir, realpath } from 'node:fs/promises';
import { resolve, relative } from 'node:path';
import { safeParts } from './automation.mjs';

const kinds = { sabnzbd: 'nzb', nzbget: 'nzb', transmission: 'torrent', deluge: 'torrent', aria2: 'torrent', rtorrent: 'torrent' };
const timeout = () => AbortSignal.timeout(8000);
const failure = message => Object.assign(new Error(message), { status: 502 });

async function checked(response) {
  if (!response.ok) throw new Error();
  return response.json();
}

function headers(config) {
  return config.username ? { Authorization: 'Basic ' + Buffer.from(config.username + ':' + (config.password ?? '')).toString('base64') } : {};
}

function sab(config) {
  async function api(mode, values = {}, body) {
    const url = new URL(config.url);
    url.search = new URLSearchParams({ mode, output: 'json', apikey: config.apiKey, ...values });
    const data = await checked(await fetch(url, { method: body ? 'POST' : 'GET', body, redirect: 'error', signal: timeout() }));
    if (data.status === false) throw new Error();
    return data;
  }
  return {
    test: () => api('version'),
    async submit(marker, bytes) {
      const form = new FormData();
      form.set('nzbfile', new Blob([bytes]), marker + '.nzb');
      const result = await api('addfile', { nzbname: marker, cat: config.category ?? '*' }, form);
      if (!result.nzo_ids?.length) throw new Error();
    },
    async status(marker) {
      const [queue, history] = await Promise.all([
        api('queue', { search: marker }), api('history', { search: marker, limit: '50' })
      ]);
      const queued = queue.queue?.slots?.find(job => job.filename === marker);
      const done = history.history?.slots?.find(job => job.name === marker || job.nzb_name === marker + '.nzb');
      if (queued) return { state: queued.status, progress: Number(queued.percentage) / 100 };
      if (done) return { state: done.status === 'Completed' ? 'completed' : 'failed', folder: done.storage };
    }
  };
}

function nzbget(config) {
  async function rpc(method, params = []) {
    const response = await fetch(config.url, { method: 'POST', redirect: 'error', signal: timeout(),
      headers: { ...headers(config), 'Content-Type': 'application/json' }, body: JSON.stringify({ method, params, id: 1 }) });
    const data = await checked(response);
    if (data.error) throw new Error();
    return data.result;
  }
  return {
    test: () => rpc('version'),
    async submit(marker, bytes) {
      const result = await rpc('append', [marker + '.nzb', Buffer.from(bytes).toString('base64'),
        config.category ?? '', 0, false, false, marker, 0, 'SCORE']);
      if (!(result > 0)) throw new Error();
    },
    async status(marker) {
      const [queue, history] = await Promise.all([rpc('listgroups'), rpc('history', [false])]);
      const queued = queue.find(job => job.NZBName === marker);
      const done = history.find(job => job.Name === marker || job.NZBName === marker);
      if (queued) return { state: queued.Status, progress: queued.FileSizeMB ? 1 - queued.RemainingSizeMB / queued.FileSizeMB : 0 };
      if (done) return { state: done.Status?.startsWith('SUCCESS/') ? 'completed' : 'failed', folder: done.FinalDir || done.DestDir };
    }
  };
}

function transmission(config) {
  let session;
  async function rpc(method, args) {
    const call = () => fetch(config.url, { method: 'POST', redirect: 'error', signal: timeout(),
      headers: { ...headers(config), 'Content-Type': 'application/json', ...(session ? { 'X-Transmission-Session-Id': session } : {}) },
      body: JSON.stringify({ method, arguments: args }) });
    let response = await call();
    if (response.status === 409) {
      session = response.headers.get('X-Transmission-Session-Id');
      await response.body?.cancel();
      response = await call();
    }
    const data = await checked(response);
    if (data.result !== 'success') throw new Error();
    return data.arguments;
  }
  const info = async (hash, fields) => (await rpc('torrent-get', { ids: [hash], fields })).torrents[0];
  return {
    test: () => rpc('session-get'),
    add: (magnet, hash, torrent) => rpc('torrent-add', { 'download-dir': config.remoteRoot + '/' + hash,
      ...(torrent ? { metainfo: Buffer.from(torrent).toString('base64') } : { filename: magnet }) }),
    async info(hash) {
      const item = await info(hash, ['percentDone', 'leftUntilDone', 'downloadDir', 'error', 'status']);
      return item && { progress: item.percentDone, amount_left: item.leftUntilDone,
        save_path: item.downloadDir === config.remoteRoot + '/' + hash ? '/downloads/' + hash : '',
        state: item.error ? 'error' : item.leftUntilDone === 0 ? 'Completed' : 'Downloading' };
    },
    async files(hash) {
      const item = await info(hash, ['files']);
      return item.files.map(file => ({ name: file.name, progress: Number(file.length === file.bytesCompleted),
        path: config.mediaRoot + '/' + hash + '/' + file.name }));
    }
  };
}

function deluge(config) {
  let session;
  async function rpc(method, params = []) {
    const response = await fetch(config.url, { method: 'POST', redirect: 'error', signal: timeout(),
      headers: { 'Content-Type': 'application/json', ...(session ? { Cookie: session } : {}) },
      body: JSON.stringify({ method, params, id: 1 }) });
    const data = await checked(response);
    if (method === 'auth.login') session = response.headers.getSetCookie()[0]?.split(';')[0];
    if (data.error) throw new Error();
    return data.result;
  }
  async function request(method, params) {
    if (!session || !await rpc('auth.check_session')) {
      if (!await rpc('auth.login', [config.password]) || !session) throw new Error();
    }
    return rpc(method, params);
  }
  const get = (hash, fields) => request('core.get_torrent_status', [hash, fields]);
  return {
    test: async () => { if (!await request('web.connected')) throw new Error(); },
    async add(magnet, hash, torrent) {
      const options = { download_location: config.remoteRoot + '/' + hash, move_completed: false, add_paused: false };
      const result = torrent ? await request('core.add_torrent_file', ['release.torrent', Buffer.from(torrent).toString('base64'), options])
        : await request('core.add_torrent_magnet', [magnet, options]);
      if (!result) throw new Error();
    },
    async info(hash) {
      const item = await get(hash, ['progress', 'is_finished', 'save_path', 'state']);
      if (!item || !Object.keys(item).length) return undefined;
      return { progress: item.progress / 100, amount_left: item.is_finished ? 0 : 1,
        save_path: item.save_path === config.remoteRoot + '/' + hash ? '/downloads/' + hash : '',
        state: item.state === 'Error' ? 'error' : item.state };
    },
    async files(hash) {
      const item = await get(hash, ['files', 'file_progress']);
      return item.files.map(file => ({ name: file.path, progress: item.file_progress[file.index],
        path: config.mediaRoot + '/' + hash + '/' + file.path }));
    }
  };
}

function aria2(config) {
  async function rpc(method, params = [], missing = false) {
    const response = await fetch(config.url, { method: 'POST', redirect: 'error', signal: timeout(),
      headers: { ...headers(config), 'Content-Type': 'application/json' },
      body: JSON.stringify({ jsonrpc: '2.0', method: 'aria2.' + method, id: 'folio',
        params: config.token ? ['token:' + config.token, ...params] : params }) });
    const data = await checked(response);
    if (data.error) {
      if (missing && /not found/i.test(data.error.message)) return;
      throw new Error();
    }
    return data.result;
  }
  async function find(hash) {
    let file = await rpc('tellStatus', [hash.slice(0, 16)], true);
    // Magnet metadata and payload can have separate GIDs.
    if (file?.followedBy?.length === 1) file = await rpc('tellStatus', [file.followedBy[0]], true);
    if (!file) {
      const fields = ['gid', 'dir', 'infoHash'];
      const groups = await Promise.all([
        rpc('tellActive', [fields]), rpc('tellWaiting', [0, 1000, fields]), rpc('tellStopped', [0, 1000, fields])
      ]);
      const recovered = groups.flat().find(row => row.infoHash?.toLowerCase() === hash && row.dir === config.remoteRoot + '/' + hash);
      if (recovered) file = await rpc('tellStatus', [recovered.gid], true);
    }
    if (file?.infoHash && file.infoHash.toLowerCase() !== hash) throw new Error();
    return file;
  }
  return {
    test: () => rpc('getVersion'),
    add(magnet, hash, torrent) {
      const options = { dir: config.remoteRoot + '/' + hash, gid: hash.slice(0, 16), pause: 'false', 'pause-metadata': 'false' };
      return torrent ? rpc('addTorrent', [Buffer.from(torrent).toString('base64'), [], options]) : rpc('addUri', [[magnet], options]);
    },
    async info(hash) {
      const item = await find(hash);
      if (!item) return;
      const total = Number(item.totalLength);
      const complete = Number(item.completedLength);
      return { progress: total ? complete / total : 0, amount_left: total ? total - complete : 1,
        save_path: item.dir === config.remoteRoot + '/' + hash ? '/downloads/' + hash : '',
        state: item.status === 'removed' ? 'missingFiles' : item.status };
    },
    async files(hash) {
      const prefix = config.remoteRoot + '/' + hash + '/';
      const item = await find(hash);
      return item.files.filter(file => file.selected === 'true' && file.path?.startsWith(prefix)).map(file => {
        const name = file.path.slice(prefix.length);
        return { name, path: config.mediaRoot + '/' + hash + '/' + name,
          progress: Number(file.length === file.completedLength) };
      });
    }
  };
}

const escaped = value => value.replace(/[&<>"]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[char]);
const decoded = value => value.replace(/&(amp|lt|gt|quot|apos);/g, (_, entity) =>
  ({ amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" })[entity]);

function rtorrent(config) {
  async function rpc(method, params = []) {
    const argumentsXml = params.map(value => typeof value === 'string' ? '<string>' + escaped(value) + '</string>'
      : '<base64>' + Buffer.from(value).toString('base64') + '</base64>')
      .map(value => '<param><value>' + value + '</value></param>').join('');
    const response = await fetch(config.url, { method: 'POST', redirect: 'error', signal: timeout(),
      headers: { ...headers(config), 'Content-Type': 'text/xml' },
      body: '<?xml version="1.0"?><methodCall><methodName>' + method + '</methodName><params>' + argumentsXml + '</params></methodCall>' });
    if (!response.ok) throw new Error();
    const xml = await response.text();
    if (!/<methodResponse(?:\s|>)/i.test(xml) || /<fault(?:\s|>)/i.test(xml)) throw new Error();
    return [...xml.matchAll(/<(string|i4|i8|int|boolean)>([\s\S]*?)<\/\1>/g)].map(([, , value]) => decoded(value));
  }
  const base = hash => config.remoteRoot + '/' + hash;
  return {
    test: () => rpc('system.client_version'),
    async add(magnet, hash, torrent) {
      const result = await rpc(torrent ? 'load.raw_start' : 'load.start', ['', torrent ?? magnet,
        'd.directory_base.set=' + base(hash)]);
      if (result[0] !== '0') throw new Error();
    },
    async info(hash) {
      const known = await rpc('download_list', ['', 'main']);
      if (!known.some(item => item.toLowerCase() === hash)) return;
      const [size, left, files, directory] = (await Promise.all([
        rpc('d.size_bytes', [hash]), rpc('d.left_bytes', [hash]), rpc('d.is_multi_file', [hash]), rpc('d.directory', [hash])
      ])).map(result => result[0]);
      const validFolder = directory?.replace(/\/$/, '') === base(hash);
      return { progress: Number(size) ? 1 - Number(left) / Number(size) : 0, amount_left: Number(left),
        save_path: validFolder ? '/downloads/' + hash : '', state: Number(left) ? 'Downloading' : files === undefined ? 'error' : 'Completed' };
    },
    async files(hash) {
      const names = await rpc('f.multicall', [hash, '', 'f.path=']);
      return names.map(name => ({ name, progress: 1, path: config.mediaRoot + '/' + hash + '/' + name }));
    }
  };
}

export function downloadClients(db, qbit, mediaRoot) {
  db.exec("CREATE TABLE IF NOT EXISTS client_submissions (hash TEXT PRIMARY KEY, client TEXT NOT NULL, attempted INTEGER NOT NULL DEFAULT 0)");
  const stored = db.prepare('SELECT client,attempted FROM client_submissions WHERE hash=?');
  const clients = new Map([['qbittorrent', { type: 'qbittorrent', protocol: 'torrent', api: qbit, formats: ['ebook', 'audio'], enabled: qbit.enabled }]]);
  let settings;
  try {
    settings = JSON.parse(process.env.FOLIO_DOWNLOAD_CLIENTS ?? '[]');
    if (!Array.isArray(settings)) throw new Error();
    for (const config of settings) {
      const url = new URL(config.url);
      if (!/^[a-z0-9_-]{1,50}$/.test(config.id) || clients.has(config.id) || !Object.hasOwn(kinds, config.type) ||
          !['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search || url.hash ||
          !safeParts(config.mediaRoot) || !/^\/[^\\]+$/.test(config.remoteRoot) ||
          !Array.isArray(config.formats) || !config.formats.length || !config.formats.every(format => ['ebook', 'audio'].includes(format)) ||
          (config.type === 'sabnzbd' && !config.apiKey) ||
          (config.type === 'rtorrent' && !/^\/[a-zA-Z0-9_./-]+$/.test(config.remoteRoot))) throw new Error();
      config.remoteRoot = config.remoteRoot.replace(/\/$/, '');
      const api = { transmission, deluge, aria2, rtorrent, sabnzbd: sab, nzbget }[config.type](config);
      clients.set(config.id, { ...config, protocol: kinds[config.type], api, enabled: true });
    }
  } catch { throw new Error('Invalid FOLIO_DOWNLOAD_CLIENTS configuration.'); }

  function route(protocol, format) {
    const matching = [...clients.entries()].filter(([, client]) =>
      client.enabled && client.protocol === protocol && client.formats.includes(format));
    return matching.find(([id]) => id !== 'qbittorrent')?.[0] ?? matching[0]?.[0];
  }

  function bind(hash, id) {
    db.prepare('INSERT OR IGNORE INTO client_submissions(hash,client) VALUES (?,?)').run(hash, id);
  }

  function selection(hash) {
    const client = clients.get(stored.get(hash)?.client ?? 'qbittorrent');
    if (!client?.enabled) throw failure('The assigned download client is unavailable. Check its configuration.');
    return client;
  }

  async function handle(client, fn) {
    try { return await fn(); }
    catch (problem) {
      if (problem.status) throw problem;
      throw failure(client.type + ' request failed. Check the client connection, credentials and history.');
    }
  }

  const marker = hash => 'folio-' + hash;
  const canRearm = hash => {
    const assignment = stored.get(hash);
    return Boolean(assignment?.attempted && clients.get(assignment.client)?.protocol === 'nzb');
  };
  const roots = new Set(['.downloads', ...[...clients.values()].map(client => client.mediaRoot).filter(Boolean)]);
  return {
    isDownloadRoot: name => roots.has(name),
    get enabled() { return [...clients.values()].some(client => client.enabled); },
    route, bind, canRearm,
    canRemoveCompleted: hash => (stored.get(hash)?.client ?? 'qbittorrent') === 'qbittorrent' && qbit.enabled,
    removeCompleted: hash => qbit.removeCompleted(hash),
    async rearm(hash) {
      const client = selection(hash);
      const job = await handle(client, () => client.api.status(marker(hash)));
      if (job) throw Object.assign(new Error('The client already has this job. Use Retry automation to track it.'), { status: 409 });
      db.prepare('UPDATE client_submissions SET attempted=0 WHERE hash=?').run(hash);
    },
    list: () => [...clients].map(([id, { type, protocol, formats, enabled }]) => ({ id, type, protocol, formats, enabled })),
    async test(id) {
      const client = clients.get(id);
      if (!client?.enabled) throw failure('Download client is unavailable.');
      await handle(client, () => client.api.test());
      return { ok: true };
    },
    async add(magnet, hash, bytes) {
      const client = selection(hash);
      if (client.protocol === 'torrent') return handle(client, () => client.api.add(magnet, hash, bytes));
      // Usenet clients lack a shared idempotency API. Reconcile uncertain submissions by their stable names.
      const claimed = db.prepare('UPDATE client_submissions SET attempted=1 WHERE hash=? AND attempted=0').run(hash);
      if (!claimed.changes) throw failure('Usenet submission is unresolved. Check this release in the assigned client’s queue and history.');
      await handle(client, () => client.api.submit(marker(hash), bytes));
    },
    async info(hash) {
      const client = selection(hash);
      if (client.protocol === 'torrent') return handle(client, () => client.api.info(hash));
      const job = await handle(client, () => client.api.status(marker(hash)));
      return job && { progress: job.state === 'completed' ? 1 : job.progress ?? 0,
        amount_left: job.state === 'completed' ? 0 : 1, save_path: '/downloads/' + hash,
        state: job.state === 'failed' ? 'error' : job.state };
    },
    async files(hash) {
      const client = selection(hash);
      if (client.protocol === 'torrent') return handle(client, () => client.api.files(hash));
      const job = await handle(client, () => client.api.status(marker(hash)));
      const remote = client.remoteRoot.replace(/\/$/, '');
      const path = job?.folder?.replaceAll('\\', '/');
      const sub = path?.startsWith(remote + '/') && path.slice(remote.length + 1);
      if (job?.state !== 'completed' || !safeParts(sub)) throw failure('Completed Usenet path is outside the configured download root.');
      const local = client.mediaRoot + '/' + sub;
      const root = resolve(mediaRoot, local);
      const actual = await realpath(root).catch(() => null);
      if (!actual || relative(root, actual)) throw failure('Completed Usenet path is missing from the Booksnatch media mount.');
      const entries = [];
      async function scan(folder, prefix = '') {
        for (const entry of await readdir(folder, { withFileTypes: true })) {
          const name = prefix + entry.name;
          if (!safeParts(name)) continue;
          if (entry.isDirectory()) await scan(resolve(folder, entry.name), name + '/');
          if (entry.isFile()) entries.push({ name, progress: 1, path: local + '/' + name });
          if (entries.length > 5000) throw failure('Completed Usenet download contains too many files.');
        }
      }
      await scan(root);
      return entries;
    }
  };
}
