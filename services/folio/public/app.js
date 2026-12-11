import { listeningProgress, mountPlayer } from './player.js';

const select = selector => document.querySelector(selector);
const make = (tag, value, className) => {
  const element = document.createElement(tag);
  if (value) element.textContent = value;
  if (className) element.className = className;
  return element;
};
const button = (label, action, className) => {
  const element = make('button', label, className);
  element.type = 'button';
  element.addEventListener('click', action);
  return element;
};
const dialog = select('#dialog');
const fields = select('#fields');
const editor = select('#editor');
const dialogStatus = select('#dialog-status');
const save = select('#save');
const status = select('#status');
const seriesResult = select('#series-result');
const seriesResults = select('#series-results');
const formats = { ebook: 'Ebook', audio: 'Audiobook' };
let titles = [];
let results = [];
let query = '';
let externalSearch = false;
let filter = 'all';
let searchVersion = 0;
let accountVersion = 0;
let submitEditor;
let authenticated = false;
let setup = false;
let authentikEnabled = false;
let storageAdmin = false;
let sourcesAdmin = false;
let playerView;

async function api(path, method = 'GET', data) {
  const response = await fetch('/api/' + path, {
    method,
    headers: data ? { 'Content-Type': 'application/json' } : {},
    body: data && JSON.stringify(data)
  });
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('auth')) {
      showAccount(false);
    }
    throw new Error(result.error);
  }
  return result;
}

function showAccount(needsSetup) {
  closePlayer();
  accountVersion++;
  setup = needsSetup;
  authenticated = false;
  storageAdmin = false;
  sourcesAdmin = false;
  select('#sources').hidden = true;
  select('#storage-settings').hidden = true;
  select('#source-list').replaceChildren();
  select('#admin-link').hidden = true;
  select('#admin').hidden = true;
  select('#acquisition-settings').replaceChildren();
  select('#follows').hidden = true;
  for (const id of ['follows-list', 'upcoming-list', 'follow-books-list', 'follows-status']) select('#' + id).replaceChildren();
  select('#storage-form').hidden = true;
  searchVersion++;
  titles = [];
  results = [];
  query = '';
  externalSearch = false;
  if (dialog.open) dialog.close();
  for (const id of ['workspace', 'navigation', 'manual', 'logout']) select('#' + id).hidden = true;
  select('#items').replaceChildren();
  seriesResults.replaceChildren();
  select('#account').hidden = false;
  select('#account-form').hidden = authentikEnabled;
  select('#authentik-link').hidden = !authentikEnabled;
  select('#account-heading').textContent = setup ? 'Create your owner account' : 'Sign in to Booksnatch';
  select('#account-submit').textContent = setup ? 'Create account' : 'Sign in';
  const password = select('#account-form [name=password]');
  password.autocomplete = setup ? 'new-password' : 'current-password';
  password.minLength = setup ? 12 : 1;
}

async function enterWorkspace(account) {
  const state = account ?? await api('auth');
  storageAdmin = state.storageAdmin === true;
  sourcesAdmin = state.sourcesAdmin === true;
  select('#sources').hidden = !sourcesAdmin;
  select('#storage-settings').hidden = !storageAdmin;
  select('#admin-link').hidden = !(sourcesAdmin || storageAdmin);
  authenticated = true;
  select('#account').hidden = true;
  for (const id of ['workspace', 'navigation', 'manual', 'logout']) select('#' + id).hidden = false;
  status.textContent = '';
  render();
  await refresh();
}

select('#account-form').addEventListener('submit', async event => {
  event.preventDefault();
  const submit = select('#account-submit');
  const message = select('#account-status');
  submit.disabled = true;
  message.textContent = '';
  const form = event.currentTarget;
  try {
    await api(setup ? 'auth/setup' : 'auth/login', 'POST', Object.fromEntries(new FormData(form)));
    form.reset();
    try { await enterWorkspace(); } catch (problem) { report(problem); }
  } catch (problem) {
    if (setup && problem.message === 'The owner account already exists.') showAccount(false);
    message.textContent = problem.message;
  } finally {
    submit.disabled = false;
  }
});

select('#logout').addEventListener('click', async () => {
  try {
    await api('auth/logout', 'POST', {});
    if (authentikEnabled) history.replaceState({ folioSignedOut: true }, '');
    showAccount(false);
    select('#account-status').textContent = '';
  } catch (problem) { report(problem); }
});

async function refresh() {
  titles = await api('titles');
  render();
}

function showEditor(title, elements, label, submit) {
  select('#dialog-title').textContent = title;
  fields.replaceChildren(...elements);
  dialogStatus.textContent = '';
  save.textContent = label;
  save.hidden = false;
  save.disabled = !submit;
  submitEditor = submit;
  dialog.showModal();
}

function manual() {
  const title = make('input');
  title.required = true;
  title.maxLength = 400;
  const author = make('input');
  author.maxLength = 400;
  const format = make('select');
  for (const [key, label] of Object.entries(formats)) format.add(new Option(label, key));
  const inputs = [['Title', title], ['Author', author], ['Format', format]].map(([label, input]) => {
    const container = make('label', label, 'stack');
    container.append(input);
    return container;
  });
  showEditor('Add a title', inputs, 'Request title', () =>
    api('titles', 'POST', { title: title.value, author: author.value, format: format.value }));
}

async function attach(title) {
  const files = [...new Set([...await api('files'), ...title.files])];
  const pattern = title.format === 'ebook' ? /\.(epub|pdf)$/i : /\.(mp3|m4[ab]|ogg|opus|flac|wav|aac|wma|mka|webm)$/i;
  const filter = make('input');
  filter.type = 'search';
  filter.placeholder = 'Filter by filename or folder';
  filter.setAttribute('aria-label', 'Filter files by filename or folder');
  const list = make('div', null, 'file-list');
  const options = files.filter(file => pattern.test(file)).map(file => {
    const label = make('label');
    const checkbox = make('input');
    checkbox.type = 'checkbox';
    checkbox.value = file;
    checkbox.checked = title.files.includes(file);
    label.append(checkbox, make('span', file));
    list.append(label);
    return checkbox;
  });
  const hint = make('p', options.length
    ? 'Select the files for this title. Audiobook tracks play in filename order.'
    : 'Place supported files in the Booksnatch media folder, then reopen this dialog.');
  const noMatches = make('p', 'No files match your filter.');
  noMatches.hidden = true;
  filter.addEventListener('input', () => {
    const query = filter.value.trim().toLowerCase();
    let visible = 0;
    for (const option of options) {
      const matches = option.value.toLowerCase().includes(query);
      option.parentElement.hidden = !matches;
      if (matches) visible++;
    }
    noMatches.hidden = visible > 0;
  });
  showEditor(title.title, options.length ? [hint, filter, list, noMatches] : [hint], 'Link files', options.length ? () => api('titles/' + title.id + '/files', 'PUT', {
    files: options.filter(option => option.checked).map(option => option.value)
  }) : null);
}

function submitMagnet(title) {
  const magnet = make('input');
  magnet.placeholder = 'magnet:?xt=urn:btih:…';
  magnet.required = true;
  magnet.maxLength = 8192;
  const label = make('label', 'Magnet link', 'stack');
  label.append(magnet);
  showEditor(title.title, [label], 'Send to downloader', () =>
    api('titles/' + title.id + '/download', 'POST', { magnet: magnet.value.trim() }));
}

async function searchSources(title) {
  const path = 'titles/' + title.id;
  const message = make('p', 'Searching sources…');
  message.setAttribute('role', 'status');
  showEditor(title.title, [message], 'Send to downloader', null);
  save.hidden = true;
  try {
    const { results, searched, failures, failureDetails } = await api(path + '/releases', 'POST', {});
    if (!dialog.open || !fields.contains(message)) return;
    message.textContent = [
      !searched.length && !failures.length ? 'No enabled sources for this format.' : '',
      searched.length ? (results.length ? 'Searched ' : 'No releases found in ') + searched.join(', ') + '.' : '',
      failures.length ? 'Could not search ' + (failureDetails?.map(({ source, reason }) =>
        source + ' (' + reason + ')') ?? failures).join(', ') + '.' : '',
      results.length && !title.downloaderEnabled ? 'Configure a download client for this format.' : ''
    ].filter(Boolean).join(' ');
    if (!results.length) return;
    const options = make('select');
    options.required = true;
    options.add(new Option('Choose a release', ''));
    for (const release of results) {
      options.add(new Option([release.rank ? '#' + release.rank : 'Manual only', release.title, release.source,
        release.protocol === 'nzb' ? 'NZB' : release.seeders + ' seeders'].join(' · '), release.id));
    }
    const label = make('label', 'Release', 'stack');
    label.append(options);
    const explanation = make('p');
    explanation.setAttribute('role', 'status');
    options.addEventListener('change', () => {
      const choice = results.find(release => release.id === options.value);
      explanation.textContent = choice ? [
        ...choice.rules.map(rule => rule.name + (rule.passed ? ' passed' : ' rejected')),
        ...(!choice.clientAvailable ? ['No client routed for this release'] : []),
        ...(choice.preferred.length ? ['Preferred terms ' + choice.preferred.join(', ')] : [])
      ].join(' · ') : '';
    });
    fields.append(label, explanation);
    if (title.downloaderEnabled) {
      save.hidden = false;
      save.disabled = true;
      submitEditor = () => api(path + '/download', 'POST', { releaseId: options.value });
      options.addEventListener('change', () => { save.disabled = !results.find(release => release.id === options.value)?.clientAvailable; });
    }
  } catch (problem) {
    message.textContent = problem.message;
  }
}

async function inspectDownload(title) {
  const path = 'titles/' + title.id + '/download';
  const download = await api(path);
  const actions = make('div', null, 'actions');
  actions.append(button('Refresh status', async event => {
    const control = event.currentTarget;
    control.disabled = true;
    try {
      const updated = await api(path);
      if (!dialog.open || !actions.isConnected) return;
      dialog.close();
      showDownload(updated);
    } catch (problem) {
      if (actions.isConnected) dialogStatus.textContent = problem.message;
    } finally {
      control.disabled = false;
    }
  }, 'outline'));
  function showDownload(current) {
    const summary = current.state === 'Awaiting submission'
      ? 'The client has yet to report this download.'
      : 'Download · ' + Math.round(current.progress * 100) + '% · ' + current.state;
    const retry = button('Retry magnet', () => {
      dialog.close();
      submitMagnet(title);
    }, 'outline');
    if (!current.complete && title.magnetEnabled) actions.append(retry);
    if (current.state === 'Awaiting submission' && title.sourcesAvailable) {
      actions.append(button('Search sources', () => {
        dialog.close();
        searchSources(title);
      }, 'outline'));
    }
    const inputs = (current.files ?? []).slice(0, 1000).map(file => {
      const field = inputField(file, 'checkbox', title.acquisition?.state !== 'review');
      return { file, ...field };
    });
    const listing = make('div', null, 'stack');
    listing.append(...inputs.map(field => field.label));
    if (current.complete && !inputs.length) listing.append(make('p', 'No downloaded files match this format.'));
    showEditor(title.title, [make('p', summary), actions, listing],
      'Link selected files', inputs.length ? () => api(path, 'PUT',
        { files: inputs.filter(field => field.input.checked).map(field => field.file) }) : null);
  }
  showDownload(download);
}

function report(problem) {
  status.textContent = problem.message;
}

editor.addEventListener('submit', async event => {
  event.preventDefault();
  if (!submitEditor || save.disabled) return;
  save.disabled = true;
  select('#close').disabled = true;
  try {
    await submitEditor();
    dialog.close();
    try { await refresh(); } catch (problem) { report(problem); }
  } catch (problem) {
    dialogStatus.textContent = problem.message;
  } finally {
    save.disabled = false;
    select('#close').disabled = false;
  }
});
dialog.addEventListener('cancel', event => {
  if (select('#close').disabled) event.preventDefault();
});
select('#close').addEventListener('click', () => dialog.close());
select('#manual').addEventListener('click', manual);

function coverFor(item) {
  const cover = make('div', null, 'cover');
  cover.append(make('span', item.title));
  if (item.cover) {
    const [kind, value] = item.cover.split(':');
    const img = make('img');
    img.alt = '';
    img.loading = 'lazy';
    img.addEventListener('error', () => img.remove());
    img.src = 'https://covers.openlibrary.org/b/' + kind + '/' + value + '-M.jpg?default=false';
    cover.append(img);
  }
  return cover;
}

function workKey(item) {
  return item.work ?? 'manual:' + JSON.stringify([item.title.trim().toLowerCase(), item.author.trim().toLowerCase()]);
}

function cardFor(item) {
  const card = make('article', null, 'card');
  const actions = make('div', null, 'actions');
  card.append(coverFor(item), make('h3', item.title), make('p', item.author), actions);
  const key = workKey(item);
  for (const [format, label] of Object.entries(formats)) {
    const existing = titles.find(title => title.work === key && title.format === format);
    const request = button(existing ? (existing.files.length ? label + ' available' : label + ' requested') : '+ ' + label, async () => {
      request.disabled = true;
      try {
        await api('titles', 'POST', { ...item, format });
        await refresh();
        status.textContent = item.title + ' added to Requests.';
      } catch (problem) {
        request.disabled = false;
        report(problem);
      }
    }, 'outline');
    request.disabled = Boolean(existing);
    actions.append(request);
  }
  return card;
}

function rowFor(item) {
  const row = make('article', null, 'row');
  const info = make('div');
  info.append(make('h3', item.title), make('p', [item.author, formats[item.format]].filter(Boolean).join(' · ')));
  if (item.files.length && item.format === 'audio') {
    const progress = listeningProgress(item);
    const label = progress.finished ? 'Listen again' : progress.position || progress.completed.length ? 'Resume' : 'Listen';
    const listen = make('a', label, 'listen-link');
    listen.href = '#listen/' + item.id;
    info.prepend(coverFor(item));
    info.append(listen);
    info.className = 'book-summary';
  } else if (item.files.length) {
    const tracks = make('ol');
    item.files.forEach((file, index) => {
      const entry = make('li');
      const url = '/api/titles/' + item.id + '/files/' + index;
      const link = make('a', file.split('/').pop());
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener';
      entry.append(link);
      tracks.append(entry);
    });
    info.append(tracks);
  }
  const actions = make('div', null, 'actions');
  const approved = item.request_status === 'approved';
  if (!approved) info.append(make('p', item.request_status === 'denied' ? 'Denied' : 'Awaiting approval'));
  if (approved && item.acquisition && (!item.files.length || item.acquisition.state === 'cleanup' || item.acquisition.detail)) {
    const job = item.acquisition;
    info.append(make('p', [job.state, job.detail].filter(Boolean).join(' · ')));
    if (item.canManage && (job.state === 'cleanup' ||
        (item.automationEnabled && ['wanted', 'review', 'downloading', 'submitting'].includes(job.state)))) {
      actions.append(button('Retry automation', () => showEditor(item.title, [], 'Retry automation',
        () => api('titles/' + item.id + '/retry', 'POST', {})), 'outline'));
      if (job.canRearm) actions.append(button('Resubmit missing NZB', () => showEditor(item.title,
        [make('p', 'Confirm that the assigned client has no matching job in its queue or history.')],
        'Confirm and resubmit', () => api('titles/' + item.id + '/retry', 'POST', { confirmNotQueued: true })), 'outline'));
    }
  }
  if (item.canManage && item.request_status === 'pending') {
    for (const [action, label] of [['approved', 'Approve'], ['denied', 'Deny']]) {
      actions.append(button(label, () => {
        const reason = inputField('Reason (optional)', 'text', '');
        reason.input.maxLength = 500;
        showEditor(item.title, [reason.label], label, () => api('titles/' + item.id + '/decision', 'POST',
          { action, reason: reason.input.value }));
      }, 'outline'));
    }
  }
  if (item.canManage && approved) actions.append(
    button(item.files.length ? 'Edit linked files' : 'Link files', async () => {
      try { await attach(item); } catch (problem) { report(problem); }
    }, 'outline'));
  if (item.canCancel) actions.append(button(item.files.length ? 'Remove' : 'Cancel request', () => {
      const note = make('p', item.files.length ? 'Remove this entry from your library. Your media files stay on disk.' : 'Remove this title from your request queue.');
      showEditor(item.title, [note], item.files.length ? 'Remove title' : 'Cancel request',
        () => api('titles/' + item.id, 'DELETE', {}));
    }, 'outline')
  );
  if (item.canManage && approved && !item.files.length && (item.magnetEnabled || item.hasDownload)) {
    actions.prepend(button(item.hasDownload ? 'Download status' : 'Download from magnet', async () => {
      try {
        if (item.hasDownload) await inspectDownload(item);
        else submitMagnet(item);
      } catch (problem) { report(problem); }
    }, 'outline'));
  }
  if (item.canManage && approved && !item.files.length && item.sourcesAvailable && !item.hasDownload) {
    actions.prepend(button('Search sources', () => searchSources(item), 'outline'));
  }
  row.append(info, actions);
  return row;
}

function closePlayer() {
  playerView?.dispose?.();
  playerView = null;
}

function renderAudiobook(item) {
  if (playerView?.item === item) return;
  closePlayer();
  const back = make('a', '‹ Back to library', 'player-back');
  back.href = '#library';
  const detail = make('article', null, 'audiobook');
  const header = make('header', null, 'audiobook-header');
  const info = make('div');
  const heading = make('h2', item.title);
  heading.id = 'audiobook-heading';
  info.append(heading, make('p', item.author), make('span', 'Audiobook', 'format-label'));
  header.append(coverFor(item), info);
  const content = make('div');
  detail.append(back, header, content);
  select('#items').replaceChildren(detail);
  const view = { item };
  playerView = view;
  async function load() {
    const loading = make('p', 'Loading chapters…');
    loading.setAttribute('role', 'status');
    content.replaceChildren(loading);
    try {
      const chapters = await api('titles/' + item.id + '/chapters');
      if (playerView !== view) return;
      content.replaceChildren();
      view.dispose = mountPlayer(content, item, chapters, { make, button });
    } catch (problem) {
      if (playerView === view) content.replaceChildren(make('p', problem.message), button('Retry', load, 'outline'));
    }
  }
  load();
}

function openVolume(book, series) {
  const { title, work, position } = book;
  const author = series.author ?? '';
  const key = workKey({ title, author, work });
  const format = make('select');
  const existingFormats = [];
  for (const [value, label] of Object.entries(formats)) {
    const existing = titles.find(item => item.work === key && item.format === value);
    if (existing) {
      existingFormats.push(label + (existing.files.length ? ' available' : ' requested'));
    } else {
      format.add(new Option(label, value));
    }
  }
  const label = make('label', 'Format', 'stack');
  label.append(format);
  const content = [make('p', [author, series.name, position == null ? '' : 'Book ' + position].filter(Boolean).join(' · '))];
  if (existingFormats.length) content.push(make('p', existingFormats.join(' · ')));
  if (format.options.length) content.push(label);
  showEditor(title, content, 'Request title', format.options.length
    ? async () => {
      await api('titles', 'POST', { title, author, work, format: format.value });
      status.textContent = title + ' added to Requests.';
    }
    : null);
}

function volumeButton(book, series, showPosition = true) {
  const label = showPosition && book.position != null ? book.position + ' · ' + book.title : book.title;
  return button(label, () => openVolume(book, series), 'series-volume');
}

const wanderingInn = { name: 'The Wandering Inn', author: 'pirateaba' };
seriesResult.querySelectorAll('li').forEach((entry, index) => {
  const title = entry.textContent;
  entry.replaceChildren(volumeButton({ title: title.replace(/ \(upcoming\)$/, ''), position: index + 1 }, wanderingInn, false));
  if (title.endsWith(' (upcoming)')) entry.append(' (upcoming)');
});

function seriesCard(series) {
  const details = make('details', null, 'series-result');
  const info = make('p', [series.author, 'Hardcover series order'].filter(Boolean).join(' · '));
  const volumes = make('div');
  const message = make('p');
  message.setAttribute('role', 'status');
  volumes.append(message);
  details.append(make('summary', 'Series · ' + series.name), info,
    button('Follow series', () => editFollow(series), 'outline'), volumes);
  if (series.slug) {
    const link = make('a', 'View on Hardcover');
    link.href = 'https://hardcover.app/series/' + encodeURIComponent(series.slug);
    const source = make('p');
    source.append(link);
    details.append(source);
  }
  let loading = false;
  let loaded = false;
  details.addEventListener('toggle', async () => {
    if (!details.open || loading || loaded) return;
    loading = true;
    message.textContent = 'Loading volumes…';
    try {
      const books = await api('series/' + series.id);
      const list = make('ul', null, 'series-volumes');
      for (const book of books) {
        const entry = make('li');
        entry.append(volumeButton(book, series));
        list.append(entry);
      }
      volumes.replaceChildren(books.length ? list : make('p', 'No volumes are listed for this series.'));
      loaded = true;
    } catch (problem) {
      message.textContent = problem.message;
    } finally {
      loading = false;
    }
  });
  return details;
}

function render() {
  if (!authenticated) return;
  const pages = ['library', 'requests', 'follows'];
  if (storageAdmin || sourcesAdmin) pages.push('admin');
  const destination = location.hash === '#sources' ? 'admin' : location.hash.slice(1);
  const listenId = /^listen\/(\d+)$/.exec(destination)?.[1];
  const audiobook = listenId && titles.find(item => String(item.id) === listenId && item.format === 'audio' && item.files.length);
  const page = listenId ? 'library' : pages.includes(destination) ? destination : 'discover';
  const discover = page === 'discover';
  const hasQuery = discover && Boolean(query);
  const searching = hasQuery && externalSearch;
  seriesResults.hidden = !searching || !seriesResults.childElementCount;
  const wanderingInnFound = [...seriesResults.children].some(card => card.dataset.slug === 'the-wandering-inn');
  seriesResult.hidden = !(searching && !wanderingInnFound && /^(?:the )?wandering inn$/i.test(query.replace(/\s+/g, ' ')));
  const adminPage = page === 'admin';
  const showAdmin = adminPage && select('#admin').hidden;
  select('#hero').hidden = !discover;
  select('#admin').hidden = !adminPage;
  const followsPage = page === 'follows';
  const showFollows = followsPage && select('#follows').hidden;
  select('#follows').hidden = !followsPage;
  select('#catalog').hidden = adminPage || followsPage;
  select('#catalog').setAttribute('aria-labelledby', audiobook ? 'audiobook-heading' : 'heading');
  document.querySelectorAll('nav a').forEach(link => {
    if (link.hash === '#' + page) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  select('#count').textContent = titles.filter(title => !title.files.length).length || '';
  select('#heading').parentElement.hidden = Boolean(audiobook);
  if (audiobook) {
    select('#items').className = '';
    renderAudiobook(audiobook);
    return;
  }
  closePlayer();
  if (followsPage) {
    if (showFollows) loadFollows();
    return;
  }
  if (adminPage) {
    if (showAdmin && sourcesAdmin) { loadSources(); loadAcquisitionSettings(); }
    if (showAdmin && storageAdmin) loadStorage();
    return;
  }
  const discoverHeading = searching ? 'Catalog results' : hasQuery ? 'Library results' : 'Browse titles';
  select('#heading').textContent = discover ? discoverHeading : page === 'library' ? 'Your library' : 'Requested titles';
  const filters = select('#filters');
  filters.replaceChildren();
  if (!discover) {
    if (page === 'requests') filters.append(button('Refresh', () => refresh().catch(report), 'outline'));
    for (const [value, label] of Object.entries({ all: 'All formats', ebook: 'Ebooks', audio: 'Audiobooks' })) {
      const chip = button(label, () => { filter = value; render(); }, 'outline');
      chip.setAttribute('aria-pressed', String(value === filter));
      filters.append(chip);
    }
  }
  const searchTerms = discover && query ? query.toLowerCase().split(/\s+/) : [];
  const items = searching ? results ?? [] : titles.filter(title =>
    Boolean(title.files.length) === (page !== 'requests') &&
    (discover || filter === 'all' || title.format === filter) &&
    searchTerms.every(term => (title.title + ' ' + title.author).toLowerCase().includes(term)));
  const view = select('#items');
  view.className = searching && items.length ? 'grid' : '';
  const empty = searching ? 'No matches in the catalogs.' : hasQuery ? 'No matches in your library.' : page === 'requests'
    ? 'Request an ebook or audiobook from Discover, or add a title manually.'
    : 'Link media files to a request to add it to your library.';
  const showEmpty = !searching || (results !== null && seriesResult.hidden && seriesResults.hidden);
  view.replaceChildren(...(items.length ? items.map(searching ? cardFor : rowFor) : showEmpty ? [make('p', empty, 'empty')] : []));
}


function inputField(text, type, value) {
  const label = make('label', text, type === 'checkbox' ? 'source-checkbox' : 'stack');
  const input = make('input');
  input.type = type;
  if (type === 'checkbox') input.checked = Boolean(value);
  else input.value = value ?? '';
  label.append(input);
  return { label, input };
}

function choiceField(text, choices, value) {
  const label = make('label', text, 'stack');
  const input = make('select');
  for (const [key, label] of choices) input.add(new Option(label, key));
  if (value !== undefined) input.value = value;
  label.append(input);
  return { label, input };
}

async function editSettings(path, title, definitions, status) {
  try {
    const settings = await api(path);
    const controls = definitions.map(([key, label, type]) => ({
      key, type, ...inputField(label, type === 'list' ? 'text' : type,
        type === 'list' ? settings[key].join(', ') : settings[key])
    }));
    showEditor(title, controls.map(field => field.label), 'Save settings', async () => {
      const value = Object.fromEntries(controls.map(({ key, type, input }) => [key, type === 'checkbox' ? input.checked :
        type === 'number' ? Number(input.value) : type === 'list' ? input.value.split(',').map(term => term.trim()).filter(Boolean) : input.value.trim()]));
      await api(path, 'PUT', value);
      await loadAcquisitionSettings();
    });
  } catch (problem) { status.textContent = problem.message; }
}

async function testConnection(path, control, status) {
  control.disabled = true;
  status.textContent = 'Checking connection…';
  try {
    await api(path, 'POST', {});
    status.textContent = 'Connection succeeded.';
  } catch (problem) { status.textContent = problem.message; }
  finally { control.disabled = false; }
}

async function loadAcquisitionSettings() {
  const panel = select('#acquisition-settings');
  const status = make('p');
  status.setAttribute('role', 'status');
  const actions = make('div', null, 'actions');
  actions.append(button('Automation settings', () => editSettings('admin/automation', 'Automation', [
    ['enabled', 'Enable automatic acquisition', 'checkbox'], ['retryMinutes', 'Retry interval in minutes', 'number'],
    ['ebookRoot', 'Ebook import root relative to media', 'text'], ['audioRoot', 'Audiobook import root (use audiobooks for the shared m920 folder)', 'text'],
    ['stopSeedingAudio', 'Remove completed qBittorrent audiobook downloads after import', 'checkbox']
  ], status), 'outline'));
  for (const [format, label] of Object.entries(formats)) {
    actions.append(button(label + ' profile', () => editSettings('admin/profiles/' + format, label + ' profile', [
      ['language', 'Language code', 'text'], ['formats', 'Allowed extensions, separated by commas', 'list'],
      ['minBytes', 'Minimum bytes', 'number'], ['maxBytes', 'Maximum bytes (0 for unlimited)', 'number'],
      ['preferred', 'Preferred terms, separated by commas', 'list']
    ], status), 'outline'));
  }
  actions.append(button('Request history', () => openRequestHistory(status), 'outline'));
  panel.replaceChildren(make('h3', 'Acquisition'), actions, status);
  try {
    const [settings, clients, notices] = await Promise.all([
      api('admin/automation'), api('admin/clients'), api('admin/notifications')
    ]);
    if (!status.isConnected) return;
    panel.append(make('p', settings.enabled ? 'Automatic acquisition enabled' : 'Automatic acquisition disabled'));
    for (const client of clients) {
      if (!client.enabled) continue;
      const row = make('div', null, 'actions');
      row.append(make('span', [client.id, client.protocol, ...client.formats.map(format => formats[format])].join(' · ')),
        button('Test connection', event => testConnection('admin/clients/' + client.id + '/test', event.currentTarget, status), 'outline'));
      panel.append(row);
    }
    for (const notice of notices) {
      panel.append(make('p', notice.target + ' · ' + notice.pending + ' pending deliveries · ' + notice.failed + ' exhausted retries'));
    }
  } catch (problem) { status.textContent = problem.message; }
}

async function openRequestHistory(status, before) {
  try {
    const history = await api('admin/request-history' + (before ? '?before=' + before : ''));
    const rows = make('ul');
    for (const entry of history) {
      rows.append(make('li', [new Date(entry.at).toLocaleString(), entry.title, formats[entry.format],
        entry.action, entry.reason].filter(Boolean).join(' · ')));
    }
    const controls = history.length ? [rows] : [make('p', 'No request history.')];
    if (history.length === 100) controls.push(button('Older entries', () => openRequestHistory(status, history.at(-1).id), 'outline'));
    if (dialog.open) dialog.close();
    showEditor('Request history', controls, 'Close', null);
  } catch (problem) { status.textContent = problem.message; }
}

async function loadFollows() {
  const status = select('#follows-status');
  const version = accountVersion;
  try {
    const [follows, books] = await Promise.all([api('follows'), api('follow-books')]);
    if (version !== accountVersion) return;
    status.textContent = follows.length ? '' : 'Follow an author or series to discover new books.';
    select('#follows-list').replaceChildren(...follows.map(follow => {
      const row = make('div', null, 'actions');
      row.append(make('span', [follow.name, formats[follow.format], follow.auto_request ? 'Request missing titles' : '',
        follow.detail].filter(Boolean).join(' · ')),
      button('Unfollow', () => showEditor(follow.name, [], 'Unfollow', async () => {
        await api('follows/' + follow.id, 'DELETE', {});
        await loadFollows();
      }), 'outline'));
      return row;
    }));
    const today = new Date().toISOString().slice(0, 10);
    const renderBook = book => {
      const row = make('li', [book.title, book.author, formats[book.format], book.release_date].filter(Boolean).join(' · '));
      row.append(' ', button('Request', () => showEditor(book.title, [], 'Request', () => api('titles', 'POST', book)), 'outline'));
      return row;
    };
    select('#upcoming-list').replaceChildren(...books.filter(book => book.release_date > today).map(renderBook));
    select('#follow-books-list').replaceChildren(...books.filter(book => !book.release_date || book.release_date <= today).map(renderBook));
  } catch (problem) {
    if (version === accountVersion) status.textContent = problem.message;
  }
}

function editFollow(series) {
  const kind = choiceField('Follow', [['author', 'Author'], ['series', 'Hardcover series']], series ? 'series' : 'author');
  const name = inputField('Name', 'text', series?.name);
  name.input.required = true;
  name.input.maxLength = 150;
  const target = inputField('Hardcover series ID', 'text', series?.id);
  const format = choiceField('Format', Object.entries(formats));
  const autoRequest = inputField('Request missing titles', 'checkbox', false);
  const showSeries = () => { target.label.hidden = kind.input.value !== 'series'; };
  showSeries();
  kind.input.addEventListener('change', showSeries);
  showEditor('Follow author or series', [kind.label, name.label, target.label, format.label, autoRequest.label], 'Follow', async () => {
    await api('follows', 'POST', { kind: kind.input.value, name: name.input.value, target: target.input.value,
      format: format.input.value, autoRequest: autoRequest.input.checked });
    location.hash = '#follows';
    await loadFollows();
  });
}
select('#add-follow').addEventListener('click', () => editFollow());
select('#refresh-follows').addEventListener('click', loadFollows);

const storageForm = select('#storage-form');
const sourcesStatus = select('#sources-status');
const sourceList = select('#source-list');

async function loadSources() {
  sourcesStatus.textContent = 'Loading sources…';
  try {
    const sources = await api('sources');
    if (!sourcesAdmin) return;
    sourcesStatus.textContent = sources.length ? '' : 'No sources configured.';
    sourceList.replaceChildren(...sources.map(source => {
      const item = make('li');
      const formats = [source.ebook && 'Ebooks', source.audio && 'Audiobooks'].filter(Boolean).join(', ');
      const actions = make('div', null, 'actions');
      actions.append(button('Edit', () => editSource(source), 'outline'),
        button('Test connection', event => testConnection('sources/' + source.id + '/test', event.currentTarget, sourcesStatus), 'outline'),
        button('Remove', () => {
          showEditor('Remove ' + source.name, [make('p', 'Booksnatch will stop searching this feed.')], 'Remove source', async () => {
            await api('sources/' + source.id, 'DELETE', {});
            await loadSources();
          });
        }, 'outline'));
      item.append(make('strong', source.name), make('p', formats + (source.enabled ? '' : ' · Disabled')), actions);
      return item;
    }));
  } catch (problem) {
    sourcesStatus.textContent = problem.message;
  }
}

function editSource(source) {
  const controls = [];
  function field(text, type, value, maxLength) {
    const input = make('input');
    input.type = type;
    const label = make('label', text, type === 'checkbox' ? 'source-checkbox' : 'stack');
    label.append(input);
    controls.push(label);
    if (type === 'checkbox') input.checked = Boolean(value);
    else {
      input.value = value ?? '';
      input.maxLength = maxLength;
      input.required = type !== 'password';
    }
    return input;
  }
  const name = field('Name', 'text', source?.name, 80);
  const url = field('Torznab or Newznab API URL', 'url', source?.url, 2048);
  const protocol = choiceField('Protocol', [['torrent', 'Torznab'], ['nzb', 'Newznab']], source?.protocol);
  controls.push(protocol.label);
  const apiKey = field('API key', 'password', '', 512);
  apiKey.autocomplete = 'new-password';
  if (source?.hasKey) apiKey.placeholder = 'Saved key';
  const clearKey = source?.hasKey ? field('Clear saved API key', 'checkbox', false) : null;
  const ebook = field('Search for ebooks', 'checkbox', source?.ebook ?? true);
  const audio = field('Search for audiobooks', 'checkbox', source?.audio ?? true);
  const enabled = field('Enabled', 'checkbox', source?.enabled ?? true);
  showEditor(source ? 'Edit source' : 'Add source', controls, 'Save source', async () => {
    await api(source ? 'sources/' + source.id : 'sources', source ? 'PUT' : 'POST', {
      protocol: protocol.input.value, name: name.value, url: url.value, apiKey: clearKey?.checked ? '' : apiKey.value || undefined,
      ebook: ebook.checked, audio: audio.checked, enabled: enabled.checked
    });
    await loadSources();
  });
}

select('#add-source').addEventListener('click', () => editSource());
select('#import-prowlarr').addEventListener('click', () => {
  const url = inputField('Prowlarr server URL', 'url', '');
  const key = inputField('Prowlarr API key', 'password', '');
  const apply = inputField('Import eligible feeds', 'checkbox', false);
  url.input.required = key.input.required = true;
  showEditor('Import Prowlarr sources', [url.label, key.label, apply.label], 'Continue', async () => {
    const result = await api('sources/prowlarr', 'POST', {
      url: url.input.value, apiKey: key.input.value, apply: apply.input.checked
    });
    if (apply.input.checked) {
      await loadSources();
      sourcesStatus.textContent = result.imported + ' sources imported.';
    } else {
      sourcesStatus.textContent = result.candidates.length
        ? 'Eligible feeds · ' + result.candidates.map(source => source.name).join(', ')
        : 'No new eligible feeds found.';
    }
  });
});

const storageStatus = select('#admin-status');

function showStorage({ running, defaults, saved }) {
  select('#admin-running').textContent = running.enabled
    ? 'Current mount: ' + running.source
    : 'Current mount is disabled.';
  const edit = saved ?? defaults;
  storageForm.elements.enabled.checked = edit.enabled;
  storageForm.elements.source.value = edit.source;
  storageForm.elements.reimport.checked = edit.reimport;
  select('#storage-reset').disabled = !saved;
  storageForm.hidden = false;
}

async function loadStorage() {
  storageForm.hidden = true;
  storageStatus.textContent = 'Loading storage settings…';
  try {
    showStorage(await api('admin/storage'));
    storageStatus.textContent = '';
  } catch (problem) {
    storageStatus.textContent = problem.message;
  }
}

async function updateStorage(method, value) {
  const submit = storageForm.querySelector('button[type=submit], button:not([type])');
  const reset = select('#storage-reset');
  submit.disabled = true;
  const resetWasDisabled = reset.disabled;
  reset.disabled = true;
  try {
    showStorage(await api('admin/storage', method, value));
    storageStatus.textContent = method === 'PUT'
      ? 'Saved for the next m920 deployment.'
      : 'GitHub defaults will apply on the next m920 deployment.';
  } catch (problem) {
    reset.disabled = resetWasDisabled;
    storageStatus.textContent = problem.message;
  } finally {
    submit.disabled = false;
  }
}

storageForm.addEventListener('submit', event => {
  event.preventDefault();
  const { enabled, source, reimport } = storageForm.elements;
  updateStorage('PUT', { enabled: enabled.checked, source: source.value, reimport: reimport.checked });
});
select('#storage-reset').addEventListener('click', () => updateStorage('DELETE', {}));

select('#search [name=q]').addEventListener('input', event => {
  if (event.target.value.trim()) return;
  searchVersion++;
  query = '';
  externalSearch = false;
  results = [];
  seriesResults.replaceChildren();
  status.textContent = '';
  render();
});

select('#search').addEventListener('submit', async event => {
  event.preventDefault();
  const entered = new FormData(event.currentTarget).get('q').trim();
  const version = ++searchVersion;
  if (!entered) return;
  query = entered;
  externalSearch = event.submitter?.value === 'open-library';
  status.textContent = '';
  seriesResults.replaceChildren();
  if (!externalSearch) {
    render();
    return;
  }
  results = null;
  seriesResult.open = false;
  status.textContent = 'Searching catalogs…';
  render();
  const params = '?q=' + encodeURIComponent(entered);
  const [books, series] = await Promise.allSettled([api('search' + params), api('series' + params)]);
  if (version !== searchVersion) return;
  if (series.status === 'fulfilled') {
    seriesResults.replaceChildren(...series.value.map(item => {
      const card = seriesCard(item);
      card.dataset.slug = item.slug ?? '';
      return card;
    }));
  }
  if (books.status === 'fulfilled') results = books.value;
  render();
  const problems = [books, series].filter(reply => reply.status === 'rejected');
  status.textContent = problems.map(reply => reply.reason.message).join(' ');
});
addEventListener('hashchange', () => {
  filter = 'all';
  searchVersion++;
  status.textContent = '';
  render();
});
try {
  const state = await api('auth');
  authentikEnabled = state.authentik;
  const url = new URL(location.href);
  const ssoResult = url.searchParams.get('sso') || history.state?.folioSsoResult;
  if (url.searchParams.has('sso')) {
    url.searchParams.delete('sso');
    history.replaceState({ ...history.state, folioSsoResult: ssoResult }, '', url);
  }
  if (state.authenticated) await enterWorkspace(state);
  else if (authentikEnabled && state.authentikOrigin === location.origin &&
           !ssoResult && !history.state?.folioSignedOut) {
    select('#account-status').textContent = 'Connecting to authentik…';
    location.replace(select('#authentik-link').href);
  } else {
    showAccount(state.setup);
    if (authentikEnabled && ssoResult) {
      const messages = {
        busy: 'Too many sign-in attempts are in progress. Try again shortly.',
        unavailable: 'Could not connect to authentik. Try again or check the provider settings.',
        denied: 'This authentik account is unauthorized for Booksnatch.'
      };
      select('#account-status').textContent = Object.hasOwn(messages, ssoResult)
        ? messages[ssoResult] : 'Authentik sign-in did not complete. Start sign-in again.';
    }
  }
} catch (problem) {
  showAccount(false);
  select('#account-status').textContent = problem.message;
}
