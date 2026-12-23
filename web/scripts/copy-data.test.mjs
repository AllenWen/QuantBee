import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';

// Exercise the entry point in a disposable checkout with only the public artifacts.
// No Git, research inputs, installed packages, Python or inherited public/data.
test('从纯公开文件构建，缺件、混版或发布失败不可冒充可用快照', t => {
  const root = mkdtempSync(join(tmpdir(), 'quantbee-web-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const web = join(root, 'web');
  const source = name => join(root, 'data', name);
  const output = name => join(web, 'public', 'data', name);
  mkdirSync(join(web, 'public'), { recursive: true });
  cpSync(new URL('copy-data.mjs', import.meta.url), join(web, 'scripts/copy-data.mjs'));
  for (const name of ['index.json', 'public', 'companies']) {
    cpSync(new URL(`../../data/${name}`, import.meta.url), source(name), { recursive: true });
  }
  const run = () => spawnSync(process.execPath, ['scripts/copy-data.mjs'], {
    cwd: web, env: { ...process.env, PATH: join(root, 'no-tools') }, encoding: 'utf8',
  });
  writeFileSync(source('companies/private.pdf'), 'not part of the publication');
  const first = run();
  assert.equal(first.status, 0, first.stderr);
  const receipt = readFileSync(source('public/release.json'));
  const release = JSON.parse(receipt);
  assert.deepEqual(readFileSync(output('status.json')), receipt);
  assert.equal(readdirSync(output('companies')).length, release.securities);
  assert.equal(readdirSync(output('public/companies')).length, release.issuers);
  assert.ok(!existsSync(output('companies/private.pdf')));
  const pointer = 'companies/' + readdirSync(output('companies'))[0];
  const bytes = readFileSync(source(pointer));
  assert.deepEqual(readFileSync(output(pointer)), bytes);

  // Each failure must stop predev/prebuild, not silently replace the last good copy.
  const fails = () => {
    const result = run();
    assert.equal(result.status, 1, result.stderr);
    assert.match(result.stderr, /公开快照/);
    assert.deepEqual(readFileSync(output('status.json')), receipt);
    assert.deepEqual(readFileSync(output(pointer)), bytes);
  };
  writeFileSync(source(pointer), Buffer.concat([bytes, Buffer.from('\n')]));
  fails();
  rmSync(source(pointer));
  fails();
  writeFileSync(source(pointer), bytes);
  writeFileSync(source('public/release.json'), JSON.stringify({ ...release, status: 'FAILED' }));
  fails();
  writeFileSync(source('public/release.json'), JSON.stringify({ ...release, as_of: '2000-01-01' }));
  fails();
  rmSync(source('public/release.json'));
  fails();
});
