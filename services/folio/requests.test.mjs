import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { requests } from './requests.mjs';

test('legacy titles stay approved while new requests follow their role and retain history', () => {
  const db = new DatabaseSync(':memory:');
  db.exec("CREATE TABLE titles(id INTEGER PRIMARY KEY,work TEXT,title TEXT,author TEXT,cover TEXT,format TEXT,files TEXT DEFAULT '[]',UNIQUE(work,format)); INSERT INTO titles(work,title,author,cover,format) VALUES('old','Old','','','audio')");
  const queue = requests(db, (status, message) => Object.assign(new Error(message), { status }));
  assert.equal(db.prepare('SELECT request_status FROM titles').get().request_status, 'approved');
  const book = { title: 'A Novel', author: 'An Author', work: 'OL1W', format: 'ebook' };
  const pending = queue.create(book, 'requester', 'one');
  assert.equal(pending.request_status, 'pending');
  assert.equal(queue.create({ ...book, work: 'hardcover:12' }, 'trusted', 'two').id, pending.id);
  const audio = queue.create({ ...book, format: 'audio' }, 'trusted', 'two');
  assert.equal(audio.request_status, 'approved');
  assert.equal(queue.decide(pending.id, 'approved', '', 'admin').request_status, 'approved');
  assert.throws(() => queue.decide(pending.id, 'denied', '', 'admin'), { status: 409 });
  const denied = queue.create({ title: 'Other', format: 'ebook' }, 'requester', 'one');
  queue.decide(denied.id, 'denied', 'Already owned', 'admin');
  queue.remove(denied, 'admin');
  assert.deepEqual(queue.history(100).slice(0, 3).map(row => row.action), ['removed', 'denied', 'requested']);
  db.close();
});
