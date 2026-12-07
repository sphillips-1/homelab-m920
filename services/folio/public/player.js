const storageKey = item => 'folio.playback.' + JSON.stringify([item.id, item.work, item.files]);

export function listeningProgress(item) {
  try {
    const value = JSON.parse(localStorage.getItem(storageKey(item)));
    if (value && Array.isArray(value.completed)) return value;
  } catch {
    // Playback still works when browser storage is unavailable.
  }
  return { index: 0, position: 0, completed: [] };
}

const clock = seconds => {
  seconds = Math.floor(seconds);
  const minutes = Math.floor(seconds / 60);
  const remainder = String(seconds % 60).padStart(2, '0');
  return minutes < 60 ? minutes + ':' + remainder
    : Math.floor(minutes / 60) + ':' + String(minutes % 60).padStart(2, '0') + ':' + remainder;
};

export function mountPlayer(container, item, chapters, { make, button }) {
  if (!chapters.length) {
    container.append(make('p', 'There are no linked chapters.'));
    return () => {};
  }
  const progress = listeningProgress(item);
  const completed = new Set(progress.completed);
  const audio = make('audio');
  audio.hidden = true;
  audio.preload = 'metadata';
  const panel = make('section', null, 'player');
  const title = make('h3');
  const seek = make('input', null, 'player-seek');
  seek.type = 'range';
  seek.min = '0';
  seek.step = '0.1';
  seek.setAttribute('aria-label', 'Chapter position');
  const elapsed = make('span', '0:00');
  const total = make('span', '—');
  const times = make('div', null, 'player-times');
  times.append(elapsed, total);
  const message = make('p', null, 'player-message');
  message.setAttribute('role', 'status');
  const controls = make('div', null, 'player-controls');
  const backward = button('↶ 15', () => jump(audio.currentTime - 15), 'outline');
  backward.setAttribute('aria-label', 'Back 15 seconds');
  const toggle = button('▶', () => audio.paused ? play() : audio.pause(), 'player-toggle');
  const forward = button('30 ↷', () => jump(audio.currentTime + 30), 'outline');
  forward.setAttribute('aria-label', 'Forward 30 seconds');
  const speed = make('select', null, 'player-speed');
  speed.setAttribute('aria-label', 'Playback speed');
  for (const rate of [0.75, 1, 1.25, 1.5, 1.75, 2]) {
    const option = make('option', rate + '×');
    option.value = rate;
    speed.append(option);
  }
  speed.value = '1';
  speed.addEventListener('change', () => { audio.playbackRate = Number(speed.value); });
  controls.append(backward, toggle, forward, speed);
  panel.append(title, audio, seek, times, controls, message);

  const list = make('ol', null, 'chapters');
  const rows = chapters.map((chapter, index) => {
    const row = make('li');
    const control = button(null, () => selectChapter(index, 0, true), 'chapter');
    const icon = make('span', null, 'chapter-icon');
    icon.setAttribute('aria-hidden', 'true');
    const duration = make('span', chapter.end === null ? '' : clock(chapter.end - chapter.start), 'chapter-duration');
    control.append(icon, make('span', chapter.title), duration);
    row.append(control);
    list.append(row);
    return { control, icon, duration };
  });
  container.append(panel, make('h3', 'Chapters', 'chapters-heading'), list);

  let active;
  let pending = null;
  let file;
  let lastSaved = -1;
  let bookFinished = Boolean(progress.finished);
  let disposed = false;
  const chapter = () => chapters[active];
  const end = () => chapter().end ?? (Number.isFinite(audio.duration) ? audio.duration : null);
  const position = () => Math.max(0, (pending ?? audio.currentTime) - chapter().start);

  function update() {
    const duration = end() === null ? null : Math.max(0, end() - chapter().start);
    const current = duration === null ? position() : Math.min(duration, position());
    seek.disabled = duration === null || pending !== null;
    seek.max = duration ?? 0;
    seek.value = current;
    seek.setAttribute('aria-valuetext', clock(current));
    elapsed.textContent = clock(current);
    total.textContent = duration === null ? '—' : clock(duration);
    if (duration !== null) rows[active].duration.textContent = clock(duration);
    backward.disabled = forward.disabled = pending !== null;
  }

  function updateControls() {
    toggle.textContent = audio.paused ? '▶' : 'Ⅱ';
    toggle.setAttribute('aria-label', audio.paused ? 'Play' : 'Pause');
    rows.forEach(({ control, icon }, index) => {
      if (index === active) control.setAttribute('aria-current', 'true');
      else control.removeAttribute('aria-current');
      icon.textContent = index === active && !audio.paused ? 'Ⅱ' : completed.has(index) ? '✓' : '▷';
      control.setAttribute('aria-label', [chapters[index].title,
        index === active && !audio.paused ? 'playing' : completed.has(index) ? 'completed' : '',
        rows[index].duration.textContent].filter(Boolean).join(', '));
    });
  }

  function saveProgress() {
    try {
      localStorage.setItem(storageKey(item), JSON.stringify({
        index: active, position: position(), completed: [...completed], finished: bookFinished
      }));
    } catch {
      // Browser storage can be disabled or full.
    }
  }

  function jump(target) {
    audio.currentTime = Math.max(chapter().start, Math.min(target, end() ?? Infinity));
    update();
    saveProgress();
  }

  function applyPending() {
    if (pending === null || audio.readyState < 1) return;
    const limit = Math.min(end() ?? Infinity, Number.isFinite(audio.duration) ? audio.duration : Infinity);
    audio.currentTime = Math.min(pending, limit);
    pending = null;
  }

  function play() {
    if (bookFinished) {
      selectChapter(0, 0, true);
      return;
    }
    message.textContent = '';
    const selected = active;
    audio.play().catch(problem => {
      if (!disposed && selected === active && problem.name !== 'AbortError') {
        message.textContent = audio.error ? 'This chapter could not be played.' : 'Press Play to start this chapter.';
      }
    });
  }

  function selectChapter(index, resumeAt, autoplay, persist = true) {
    active = index;
    lastSaved = -1;
    if (persist) bookFinished = false;
    title.textContent = chapter().title;
    message.textContent = '';
    pending = chapter().start + resumeAt;
    if (file !== chapter().file || audio.error) {
      file = chapter().file;
      audio.src = '/api/titles/' + item.id + '/files/' + file;
      audio.playbackRate = Number(speed.value);
    }
    applyPending();
    update();
    updateControls();
    if (persist) saveProgress();
    if (autoplay) play();
  }

  function advance() {
    completed.add(active);
    if (active + 1 < chapters.length) {
      selectChapter(active + 1, 0, true);
      return;
    }
    bookFinished = true;
    audio.pause();
    saveProgress();
    updateControls();
  }

  seek.addEventListener('input', () => jump(chapter().start + Number(seek.value)));
  audio.addEventListener('loadedmetadata', () => { applyPending(); update(); updateControls(); });
  audio.addEventListener('play', updateControls);
  audio.addEventListener('pause', () => {
    if (!disposed) { saveProgress(); updateControls(); }
  });
  audio.addEventListener('error', () => { message.textContent = 'This chapter could not be played.'; });
  audio.addEventListener('timeupdate', () => {
    if (disposed || pending !== null || audio.seeking) return;
    update();
    if (!audio.paused && !audio.ended && end() !== null && audio.currentTime >= end()) {
      advance();
      return;
    }
    const second = Math.floor(position());
    if (second !== lastSaved) {
      lastSaved = second;
      saveProgress();
    }
  });
  audio.addEventListener('ended', () => { if (!disposed && pending === null && !bookFinished) advance(); });
  addEventListener('pagehide', saveProgress);
  const index = !progress.finished && chapters[progress.index] ? progress.index : 0;
  const resumeAt = index === progress.index && !progress.finished && Number.isFinite(progress.position)
    ? Math.max(0, progress.position) : 0;
  selectChapter(index, resumeAt, false, false);
  return () => {
    if (!bookFinished) saveProgress();
    disposed = true;
    removeEventListener('pagehide', saveProgress);
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
  };
}
