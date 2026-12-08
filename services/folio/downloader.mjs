const address = process.env.FOLIO_QBIT_URL;
const username = process.env.FOLIO_QBIT_USER ?? 'admin';
const password = process.env.FOLIO_QBIT_PASSWORD;
const enabled = Boolean(address && password);
let origin = '';
if (enabled) {
  try {
    const url = new URL(address);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) throw new Error();
    origin = url.origin;
  } catch { throw new Error('Invalid qBittorrent server URL.'); }
}
let cookie;
let loginPending;

async function call(endpoint, body) {
  return fetch(origin + '/api/v2/' + endpoint, {
    method: body ? 'POST' : 'GET',
    headers: { Referer: origin + '/', ...(cookie ? { Cookie: cookie } : {}) },
    body,
    redirect: 'error',
    signal: AbortSignal.timeout(8000)
  });
}

export async function qbitSession(response) {
  const session = response.headers.getSetCookie()[0]?.split(';')[0];
  if (!session || !response.ok) return null;
  if (response.status === 204 || (response.status === 200 && (await response.text()).trim() === 'Ok.')) {
    return session;
  }
  return null;
}

async function login() {
  const response = await call('auth/login', new URLSearchParams({ username, password }));
  const session = await qbitSession(response);
  if (!session) {
    throw new Error('qBittorrent rejected Booksnatch’s credentials.');
  }
  cookie = session;
}

async function ensureLogin() {
  if (!cookie) {
    loginPending ??= login().finally(() => { loginPending = undefined; });
    await loginPending;
  }
}

async function request(endpoint, body, preferJson = false) {
  if (!enabled) throw Object.assign(new Error('Configure qBittorrent credentials to enable downloads.'), { status: 503 });
  try {
    await ensureLogin();
    const previous = cookie;
    let response = await call(endpoint, body);
    if ([401, 403].includes(response.status)) {
      if (previous === cookie) cookie = undefined;
      await response.body?.cancel();
      await ensureLogin();
      response = await call(endpoint, body);
    }
    if (!response.ok) throw new Error('qBittorrent rejected the request.');
    return preferJson ? await response.json() : await response.text();
  } catch (problem) {
    throw Object.assign(new Error(problem.message.startsWith('qBittorrent')
      ? problem.message : 'Could not reach qBittorrent.'), { status: 502 });
  }
}

export function magnetHash(value) {
  if (typeof value !== 'string' || !value.startsWith('magnet:?') || value.length > 8192) return null;
  const topic = new URLSearchParams(value.slice(8)).getAll('xt').find(item => /^urn:btih:/i.test(item));
  const hash = topic?.slice(9).toLowerCase();
  return /^[a-f0-9]{40}$/.test(hash) ? hash : null;
}

export const downloader = {
  enabled,
  test: () => request('app/version'),
  async add(magnet, hash, torrent) {
    const form = new FormData();
    if (torrent) form.set('torrents', new Blob([torrent], { type: 'application/x-bittorrent' }), 'release.torrent');
    else form.set('urls', magnet);
    form.set('savepath', '/downloads/' + hash);
    form.set('autoTMM', 'false');
    form.set('useDownloadPath', 'false');
    form.set('stopped', 'false');
    const result = (await request('torrents/add', form)).trim();
    // Current qBittorrent returns counts, while older WebUI APIs return plain text.
    const added = result.startsWith('{') ? JSON.parse(result) : null;
    if (result !== 'Ok.' && !(added?.success_count > 0 || added?.pending_count > 0)) {
      throw Object.assign(new Error('qBittorrent could not add this release.'), { status: 502 });
    }
  },
  async info(hash) {
    const records = await request('torrents/info?hashes=' + hash, undefined, true);
    return records.find(item => item.hash.toLowerCase() === hash);
  },
  async removeCompleted(hash) {
    const torrent = await this.info(hash);
    if (!torrent) return;
    if (torrent.progress !== 1 || torrent.amount_left !== 0 || torrent.save_path?.replace(/\/$/, '') !== '/downloads/' + hash) {
      throw Object.assign(new Error('Cleanup requires a completed qBittorrent download in the dedicated Booksnatch folder.'), { status: 409 });
    }
    await request('torrents/delete', new URLSearchParams({ hashes: hash, deleteFiles: 'true' }));
    if (await this.info(hash)) throw Object.assign(new Error('qBittorrent has not confirmed removal. Booksnatch will retry.'), { status: 502 });
  },
  files(hash) {
    return request('torrents/files?hash=' + hash, undefined, true);
  }
};
