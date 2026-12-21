import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createSocket } from 'node:dgram';
import { createHmac, randomBytes } from 'node:crypto';
import { deliver, remaining } from './king.mjs';

test('remaining percentages distinguish exhaustion from missing data', () => {
  const limit = { windowDurationMins: 300, usedPercent: 100, resetsAt: 1000 };
  assert.equal(remaining(limit, 300, 999), 0);
  assert.equal(remaining(limit, 300, 1000), -1);
  assert.equal(remaining(limit, 10080, 999), -1);
  assert.equal(remaining(undefined, 300, 999), -1);
  assert.equal(remaining({ ...limit, usedPercent: 23 }, 300, 999), 77);
});

test('authenticated King exchange ignores invalid challenges and verifies receipt', async t => {
  const server = createSocket('udp4');
  t.after(() => server.close());
  const key = randomBytes(32);
  const challenge = randomBytes(16);
  const sign = body => Buffer.concat([body, createHmac('sha256', key).update(body).digest()]);
  await new Promise(resolve => server.bind(0, '127.0.0.1', resolve));
  server.on('message', (data, peer) => {
    const reply = packet => server.send(packet, peer.port, peer.address);
    if (data.length === 20) {
      assert.equal(data.toString('ascii', 0, 4), 'KCU2');
      reply(Buffer.concat([data, Buffer.alloc(48)]));
      reply(sign(Buffer.concat([data, challenge])));
    } else {
      assert.deepEqual(data, sign(Buffer.concat([Buffer.from('KCU2'), challenge, Buffer.from([32,74])])));
      const body = data.subarray(0, 22);
      body[0] = 65;
      reply(sign(body));
    }
  });
  await deliver('127.0.0.1', server.address().port, key, [31,73]);
});

import { approvalTracker } from './king.mjs';
test('approval edges, retries, overlapping threads and dismissal', async () => {
  const calls = [];
  const update = approvalTracker(async (packet, magic) => {
    assert.equal(magic, 'KCA1');
    assert.equal(packet.length, 17);
    calls.push(packet);
    if (calls.length === 1) throw Error('lost receipt');
  });
  for (const [ids, time] of [['a',1],['a',2],['a',3],['ab',4],['b',5],['b',21000],['',22000],['a',23000]])
    await update(new Set(ids), time);
  assert.deepEqual(calls.map(p => p[16]), [1,1,1,0,1,0,1]);
  assert.deepEqual(calls[0], calls[1]);
  assert.deepEqual(calls[2], calls[4]);
  assert.deepEqual(calls[0].subarray(0,16), calls[3].subarray(0,16));
  assert.notDeepEqual(calls[0], calls[6]);
});
