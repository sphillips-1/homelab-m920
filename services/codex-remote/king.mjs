import { spawn } from 'node:child_process';
import { createHmac, randomBytes, timingSafeEqual } from 'node:crypto';
import { createSocket } from 'node:dgram';
import { readFileSync, writeFileSync } from 'node:fs';
import { createInterface } from 'node:readline';
import { setTimeout as sleep } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';

export function remaining(window, minutes, now) {
  if (window?.windowDurationMins !== minutes || !(window.resetsAt > now) ||
      !Number.isFinite(window.usedPercent) || window.usedPercent < 0 || window.usedPercent > 100) return -1;
  return Math.floor(100 - window.usedPercent);
}

export function readLimits() {
  return new Promise((resolve, reject) => {
    const app = spawn('codex', ['app-server'], { stdio: ['pipe', 'pipe', 'ignore'] });
    const timeout = setTimeout(() => finish(), 15000);
    function finish(limits) {
      clearTimeout(timeout);
      app.kill();
      if (limits) resolve(limits);
      else reject(new Error('Codex limits unavailable'));
    }
    const send = request => app.stdin.write(JSON.stringify(request) + '\n');
    app.once('error', () => finish());
    app.stdin.on('error', () => finish());
    app.once('exit', () => {
      clearTimeout(timeout);
      reject(new Error('Codex stopped'));
    });
    createInterface({ input: app.stdout }).on('line', line => {
      let message;
      try { message = JSON.parse(line); } catch { return; }
      if (message.id === 1) {
        send({ method: 'initialized' });
        send({ id: 2, method: 'account/rateLimits/read', params: {} });
      } else if (message.id === 2) {
        const result = message.result;
        finish(result?.rateLimitsByLimitId?.codex ?? result?.rateLimits);
      }
    });
    send({ id: 1, method: 'initialize', params: { clientInfo: { name: 'rowanvale', version: '1.0.0' } } });
  });
}

export function deliver(host, port, key, values, magic = 'KCU2') {
  const sign = body => Buffer.concat([body, createHmac('sha256', key).update(body).digest()]);
  const hello = Buffer.concat([Buffer.from(magic), randomBytes(16)]);
  return new Promise((resolve, reject) => {
    const socket = createSocket('udp4');
    const timer = setTimeout(() => done(false), 4000);
    let ack;
    function done(ok) {
      clearTimeout(timer);
      socket.close();
      if (ok) resolve();
      else reject(new Error('King did not acknowledge'));
    }
    socket.once('error', () => done(false));
    socket.on('message', packet => {
      if (ack) {
        if (packet.length === ack.length && timingSafeEqual(packet, ack)) done(true);
        return;
      }
      if (packet.length !== 68 || !packet.subarray(0, 20).equals(hello) ||
          !timingSafeEqual(packet, sign(packet.subarray(0, 36)))) return;
      const body = Buffer.concat([hello.subarray(0, 4), packet.subarray(20, 36),
                                  magic === 'KCA1' ? values : Buffer.from(values.map(value => value + 1))]);
      socket.send(sign(body));
      body[0] = 65;
      ack = sign(body);
    });
    socket.connect(port, host, () => socket.send(hello));
  });
}

async function report() {
  const hex = readFileSync('/home/node/.king-usage-key', 'utf8').trim();
  if (!/^[a-f0-9]{64}$/i.test(hex)) throw new Error('Invalid usage key');
  const key = Buffer.from(hex, 'hex');
  // King supports one outstanding challenge. Serialize allowance and alert exchanges.
  let tail = Promise.resolve();
  const send = (values, magic) => {
    const next = tail.then(() => deliver(process.env.KING_HOST, 42146, key, values, magic));
    tail = next.catch(() => {});
    return next;
  };
  if (!process.argv.includes('--once')) void watch(send);
  let lastStatus;
  while (true) {
    const start = Date.now();
    let status = 'limits unavailable';
    try {
      const limits = await readLimits();
      const now = Date.now() / 1000;
      const values = [remaining(limits.primary, 300, now), remaining(limits.secondary, 10080, now)];
      if (values.some(value => value >= 0)) {
        status = 'waiting for King';
        await send(values);
        writeFileSync('/tmp/king-last-ack', new Date().toISOString());
        status = values.includes(-1) ? 'partial acknowledgement' : 'both limits acknowledged';
      }
    } catch { /* Keep account details and raw server errors out of logs. */ }
    if (status !== lastStatus || process.argv.includes('--once')) console.log('Rowanvale:', status);
    lastStatus = status;
    if (process.argv.includes('--once')) {
      process.exitCode = status === 'both limits acknowledged' ? 0 : 1;
      return;
    }
    await sleep(Math.max(5000, 45000 - (Date.now() - start)));
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await report();

export function approvalTracker(send) {
  const active = new Map();
  return async (waiting, now) => {
    for (const id of waiting) {
      if (!active.has(id)) active.set(id, { token: randomBytes(16), refresh: 0 });
    }
    for (const [id, entry] of active) {
      const open = waiting.has(id);
      if (open && now < entry.refresh) continue;
      try {
        await send(Buffer.concat([entry.token, Buffer.from([Number(open)])]), 'KCA1');
        if (open) entry.refresh = now + 20000;
        else active.delete(id);
      } catch { /* Retry with the same token on the next successful poll. */ }
    }
  };
}

async function watch(send) {
  const update = approvalTracker(send);
  for (;;) {
    let socket;
    try {
      const { default: WebSocket } = await import('ws');
      socket = new WebSocket('ws+unix:///home/node/.codex/app-server-control/app-server-control.sock:/',
                             { handshakeTimeout: 5000 });
      let seq = 0;
      let pending;
      socket.on('error', () => socket.terminate());
      socket.on('close', () => pending?.reject(new Error('closed')));
      socket.on('message', raw => {
        let msg;
        try { msg = JSON.parse(raw); } catch { return; }
        if (!pending || msg.method || msg.id !== seq) return;
        if (msg.error) pending.reject(new Error('rpc'));
        else pending.resolve(msg.result);
      });
      await new Promise((resolve, reject) => {
        socket.once('open', resolve);
        socket.once('close', reject);
      });
      async function read(method, params) {
        const timer = setTimeout(() => socket.terminate(), 8000);
        try {
          return await new Promise((resolve, reject) => {
            if (socket.readyState !== WebSocket.OPEN) return reject(new Error('offline'));
            pending = { resolve, reject };
            socket.send(JSON.stringify({ id: ++seq, method, params }));
          });
        } finally { clearTimeout(timer); pending = undefined; }
      }
      await read('initialize', { clientInfo: { name: 'rowanvale_status', version: '1.0.0' } });
      socket.send(JSON.stringify({ method: 'initialized' }));
      for (;;) {
        const waiting = new Set();
        let cursor;
        do {
          const page = await read('thread/loaded/list', { limit: 100, cursor });
          for (const threadId of page.data) {
            const { thread } = await read('thread/read', { threadId, includeTurns: false });
            if (thread.status?.activeFlags?.includes('waitingOnApproval')) waiting.add(threadId);
          }
          cursor = page.nextCursor;
        } while (cursor);
        await update(waiting, Date.now());
        writeFileSync('/tmp/king-approval-watch', new Date().toISOString());
        await sleep(2000);
      }
    } catch {
      socket?.terminate();
      await sleep(5000);
    }
  }
}
