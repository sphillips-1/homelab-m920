import { DatabaseSync, backup } from 'node:sqlite';
import { constants } from 'node:fs';
import { chmod, copyFile, mkdir, readFile, stat, writeFile } from 'node:fs/promises';
import { resolve, join } from 'node:path';

async function verify(file) {
  const db = new DatabaseSync(file, { readOnly: true });
  try {
    if (db.prepare('PRAGMA quick_check').get().quick_check !== 'ok' ||
        !db.prepare("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='titles'").get()) throw new Error();
  } finally { db.close(); }
}

async function transfer() {
  const [command, source, destination, config] = process.argv.slice(2);
  if (!['backup', 'restore'].includes(command) || !source || !destination || (command === 'restore' && config)) {
    console.error('Usage: node folio-backup.mjs backup DATA NEW_BACKUP_DIR [ENV_FILE]');
    console.error('       node folio-backup.mjs restore BACKUP_DIR NEW_DATA_DIR');
    process.exitCode = 2;
    return;
  }
  const from = join(resolve(source), 'folio.sqlite');
  const to = join(resolve(destination), 'folio.sqlite');
  if (command === 'restore' && (await readFile(join(resolve(source), 'folio-backup-complete'), 'utf8')).trim() !== '1') throw new Error();
  await verify(from);
  const configPath = command === 'backup' ? config : join(resolve(source), 'folio.env');
  const hasConfig = configPath && await stat(configPath).then(value => value.isFile(), problem => {
    if (command === 'restore' && problem.code === 'ENOENT') return false;
    throw problem;
  });
  if (config && !hasConfig) throw new Error();
  await mkdir(resolve(destination), { mode: 0o700 });
  const db = new DatabaseSync(from, { readOnly: true });
  try { await backup(db, to); }
  finally { db.close(); }
  await chmod(to, 0o600);
  await verify(to);
  if (hasConfig) {
    const target = join(resolve(destination), 'folio.env');
    await copyFile(configPath, target, constants.COPYFILE_EXCL);
    await chmod(target, 0o600);
  }
  await writeFile(join(resolve(destination), 'folio-backup-complete'), '1\n', { flag: 'wx', mode: 0o600 });
  console.log(command === 'backup' ? 'Booksnatch backup completed.' : 'Booksnatch database restored to a new directory.');
}

transfer().catch(() => {
  console.error('Booksnatch backup or restore failed. Check the source, destination and access permissions.');
  process.exitCode = 1;
});
