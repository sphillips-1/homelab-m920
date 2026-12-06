const address = process.env.FOLIO_QBIT_URL;
const username = process.env.FOLIO_QBIT_USER ?? 'admin';
const password = process.env.FOLIO_QBIT_PASSWORD;
const enabled = Boolean(address && password);
const origin = enabled ? new URL(address).origin : '';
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

async function login() {
  const response = await call('auth/login', new URLSearchParams({ username, password }));
  const session = response.headers.getSetCookie()[0]?.split(';')[0];
  if (!response.ok || !session || (await response.text()).trim() !== 'Ok.') {
    throw new Error('qBittorrent rejected Folio’s credentials.');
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
  async add(magnet, hash) {
    const form = new FormData();
    form.set('urls', magnet);
    form.set('savepath', '/downloads/' + hash);
    form.set('autoTMM', 'false');
    form.set('useDownloadPath', 'false');
    form.set('stopped', 'false');
    if ((await request('torrents/add', form)).trim() !== 'Ok.') {
      throw Object.assign(new Error('qBittorrent could not add this magnet.'), { status: 502 });
    }
  },
  async info(hash) {
    const records = await request('torrents/info?hashes=' + hash, undefined, true);
    return records.find(item => item.hash.toLowerCase() === hash);
  },
  files(hash) {
    return request('torrents/files?hash=' + hash, undefined, true);
  }
};
