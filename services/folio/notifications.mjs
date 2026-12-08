const types = ['approval', 'grab', 'import', 'failure'];

function configuration() {
  try {
    const targets = JSON.parse(process.env.FOLIO_NOTIFICATIONS ?? '[]');
    if (!Array.isArray(targets) || targets.length > 20) throw new Error();
    const abs = process.env.FOLIO_ABS_SCAN_URL;
    if (abs) {
      if (!process.env.FOLIO_ABS_SCAN_TOKEN) throw new Error();
      targets.push({ id: 'audiobookshelf', url: abs, kind: 'audiobookshelf',
        token: process.env.FOLIO_ABS_SCAN_TOKEN, events: ['import'] });
    }
    const seen = new Set();
    for (const target of targets) {
      const url = new URL(target.url);
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.hash ||
          !/^[a-z0-9_-]{1,50}$/.test(target.id) || seen.has(target.id) ||
          !['webhook', 'discord', 'slack', 'audiobookshelf'].includes(target.kind) ||
          !Array.isArray(target.events) || !target.events.every(type => types.includes(type))) throw new Error();
      seen.add(target.id);
    }
    return targets;
  } catch { throw new Error('Invalid Booksnatch notification configuration.'); }
}

export function notifications(db, fetchRequest = fetch) {
  const targets = configuration();
  db.exec(`
    CREATE TABLE IF NOT EXISTS notification_outbox (
      id INTEGER PRIMARY KEY AUTOINCREMENT, target TEXT NOT NULL, payload TEXT NOT NULL,
      attempts INTEGER NOT NULL DEFAULT 0, next_at INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT ''
    )
  `);
  const insert = db.prepare('INSERT INTO notification_outbox(target,payload) VALUES (?,?)');
  let running = false;

  function emit(type, title, detail) {
    const payload = JSON.stringify({ event: type, titleId: title.id, title: title.title,
      author: title.author, format: title.format, detail, at: new Date().toISOString() });
    for (const target of targets) {
      if (target.events.includes(type) && (target.kind !== 'audiobookshelf' || title.format === 'audio')) {
        insert.run(target.id, payload);
      }
    }
  }

  async function deliver() {
    if (running) return;
    running = true;
    try {
      const jobs = db.prepare('SELECT * FROM notification_outbox WHERE attempts<8 AND next_at<=? ORDER BY id LIMIT 20').all(Date.now());
      for (const job of jobs) {
        const target = targets.find(item => item.id === job.target);
        try {
          if (!target) throw new Error();
          const payload = JSON.parse(job.payload);
          const message = 'Booksnatch · ' + payload.event + ' · ' + payload.title + ' (' + payload.format + ')';
          const channel = target.kind === 'discord' ? { content: message, allowed_mentions: { parse: [] } } :
            target.kind === 'slack' ? { text: message.replace(/[&<>]/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[char]), mrkdwn: false } : payload;
          const response = await fetchRequest(target.url, { method: 'POST', redirect: 'error',
            headers: { 'Content-Type': 'application/json', 'X-Folio-Event-Id': String(job.id),
              ...(target.token ? { Authorization: 'Bearer ' + target.token } : {}) },
            body: target.kind === 'audiobookshelf' ? undefined : JSON.stringify(channel), signal: AbortSignal.timeout(8000) });
          await response.body?.cancel();
          if (!response.ok) throw new Error();
          db.prepare('DELETE FROM notification_outbox WHERE id=?').run(job.id);
        } catch {
          db.prepare('UPDATE notification_outbox SET attempts=attempts+1,next_at=?,detail=? WHERE id=?')
            .run(Date.now() + Math.min(3600000, 30000 * 2 ** job.attempts), 'Delivery failed. Check the configured destination.', job.id);
        }
      }
    } finally { running = false; }
  }

  return { emit, deliver, status: () => db.prepare(`SELECT target,count(*) AS pending,
    sum(CASE WHEN attempts>=8 THEN 1 ELSE 0 END) AS failed FROM notification_outbox GROUP BY target`).all() };
}
