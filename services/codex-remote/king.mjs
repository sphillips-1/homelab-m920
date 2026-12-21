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

export function deliver(host, port, key, values) {
  const sign = body => Buffer.concat([body, createHmac('sha256', key).update(body).digest()]);
  const hello = Buffer.concat([Buffer.from('KCU2'), randomBytes(16)]);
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
                                  Buffer.from(values.map(value => value + 1))]);
      socket.send(sign(body));
      body[0] = 65;
      ack = sign(body);
    });
    socket.connect(port, host, () => socket.send(hello));
  });
}

export function validBeacon(packet, address, key) {
  if (packet.length !== 52 || packet.toString('hex', 0, 4) !== '4b434231' ||
      packet.subarray(4, 8).join('.') !== address) return false;
  const tag = createHmac('sha256', key).update(packet.subarray(0, 20)).digest();
  return timingSafeEqual(tag, packet.subarray(20));
}

async function report() {
  const hex = readFileSync('/home/node/.king-usage-key', 'utf8').trim();
  if (!/^[a-f0-9]{64}$/i.test(hex)) throw new Error('Invalid usage key');
  const key = Buffer.from(hex, 'hex');
  const receiver = createSocket('udp4');
  let host, lastSeen = 0, wake;
  receiver.on('message', (packet, peer) => {
    if (!validBeacon(packet, peer.address, key)) return;
    host = peer.address;
    lastSeen = Date.now();
    wake?.();
  });
  receiver.bind(42146);
  let lastStatus;
  while (true) {
    if (Date.now() - lastSeen > 60000) {
      await new Promise(resolve => { wake = resolve; });
      wake = undefined;
    }
    const start = Date.now();
    let status = 'limits unavailable';
    try {
      const limits = await readLimits();
      const now = Date.now() / 1000;
      const values = [remaining(limits.primary, 300, now), remaining(limits.secondary, 10080, now)];
      if (values.some(value => value >= 0)) {
        status = 'waiting for King';
        await deliver(host, 42146, key, values);
        writeFileSync('/tmp/king-last-ack', new Date().toISOString());
        status = values.includes(-1) ? 'partial acknowledgement' : 'both limits acknowledged';
      }
    } catch { /* Keep account details and raw server errors out of logs. */ }
    if (status !== lastStatus || process.argv.includes('--once')) console.log('Rowanvale:', status);
    lastStatus = status;
    if (process.argv.includes('--once')) {
      receiver.close();
      process.exitCode = status === 'both limits acknowledged' ? 0 : 1;
      return;
    }
    await sleep(Math.max(5000, 45000 - (Date.now() - start)));
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await report();
