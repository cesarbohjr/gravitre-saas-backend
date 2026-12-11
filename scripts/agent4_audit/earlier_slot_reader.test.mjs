import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {chmod, lstat, mkdir, mkdtemp, rename, rm, symlink, writeFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
import {createEarlierSlotReader} from './earlier_slot_reader.mjs';

test('status-only replay is opt-in and scoped to an earlier immutable report', async t => {
  const root = await mkdtemp(join(tmpdir(), 'earlier-slot-test-'));
  t.after(() => rm(root, {recursive:true, force:true}));
  const directory = join(root, 'reports');
  await mkdir(directory, {mode:0o700});
  const file = join(directory, 'slot-600000.json');
  const bytes = JSON.stringify({slot:600000, report:{timestamp:'2020-01-01',
    development_sha:'a'.repeat(40), development_tree:'b'.repeat(40)}});
  const id = createHash('sha256').update(bytes).digest('hex');
  const args = ['600000', id];
  const verify = createEarlierSlotReader({directory, enabled:true});
  assert.equal(await verify(...args), false);
  await writeFile(file, bytes, {mode:0o400});
  assert.equal(await createEarlierSlotReader({directory})(...args), false);
  assert.equal(await createEarlierSlotReader({directory, enabled:'true'})(...args), false);
  const before = await lstat(file);
  const url = new URL('./earlier_slot_reader.mjs', import.meta.url).href;
  const worker = 'import {createEarlierSlotReader} from ' + JSON.stringify(url) +
    '; const [directory,slot,id]=process.argv.slice(1);' +
    'process.exitCode=await createEarlierSlotReader({directory,enabled:true})(slot,id)?0:1;';
  const child = spawnSync(process.execPath, ['--input-type=module','-e',worker,directory,...args],
    {encoding:'utf8', env:{}});
  assert.deepEqual([child.status,child.stdout,child.stderr],[0,'','']);
  const after = await lstat(file);
  assert.deepEqual([after.ino,after.mtimeMs,after.size],[before.ino,before.mtimeMs,before.size]);
  for (const slot of ['../600000','0600000','600001',String(Math.floor(Date.now()/600000)*600000)]) {
    assert.equal(await verify(slot,id),false);
  }
  assert.equal(await verify(args[0],'0'.repeat(64)),false);
  const alias = join(root,'alias');
  await symlink(directory,alias);
  assert.equal(await createEarlierSlotReader({directory:alias,enabled:true})(...args),false);
  await chmod(directory,0o755);
  assert.equal(await verify(...args),false);
  await chmod(directory,0o700);
  await chmod(file,0o444);
  assert.equal(await verify(...args),false);
  await chmod(file,0o400);
  await rename(file,join(directory,'original'));
  await symlink(join(directory,'original'),file);
  assert.equal(await verify(...args),false);
});
