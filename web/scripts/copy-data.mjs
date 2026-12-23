// Consume a publication, never try to make one. Only engine.publish (with the
// originals) can issue a receipt. Git, Python and the inputs are not needed here.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import {
  existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync,
} from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const web = fileURLToPath(new URL('../', import.meta.url));
const source = join(web, '..', 'data');
const target = join(web, 'public', 'data');

function read(name) {
  const path = join(source, name);
  assert(lstatSync(path).isFile(), `不是常规文件：${name}`);
  return readFileSync(path);
}

function prepare(stage) {
  const receipt = read('public/release.json');
  const release = JSON.parse(receipt);
  const { snapshot, as_of, market_date, status, policy, issuers, securities } = release;
  assert(snapshot?.version === 1 && ['READY', 'STALE'].includes(status) && release.error === null &&
    release.missing.length === 0 && Object.keys(release.rejected).length === 0, '发布回执无效');

  // Only public views and individual profiles. Never copy input directories or PDFs.
  const files = ['index.json', ...['tasks', 'scans', 'research', 'graham', 'buffett', 'ledger']
    .map(view => `public/${view}.json`)];
  for (const [dir, count] of [['companies', securities], ['public/companies', issuers]]) {
    mkdirSync(join(stage, dir), { recursive: true });
    const path = join(source, dir);
    if (count === 0 && !existsSync(path)) continue;
    assert(lstatSync(path).isDirectory(), `不是档案目录：${dir}`);
    const names = readdirSync(path).filter(name => name.endsWith('.json'));
    assert.equal(names.length, count, `${dir} 的档案数量与发布回执不符`);
    for (const name of names) files.push(`${dir}/${name}`);
  }
  assert.equal(files.length, snapshot.file_count, '文件数量与发布回执不符');

  // Same sha256sum lines as engine.publish, POSIX paths even on Windows. Write
  // the exact bytes we checked, not a second read that could race a new release.
  const digest = createHash('sha256');
  for (const name of files.sort()) {
    const bytes = read(name);
    digest.update(`${createHash('sha256').update(bytes).digest('hex')}  ${name}\n`);
    if (name === 'public/research.json') {
      const view = JSON.parse(bytes);
      assert(view.as_of === as_of && view.market_date === market_date && view.status === status &&
        view.coverage.issuers === issuers && view.coverage.securities === securities, '快照与发布回执不一致');
      assert.deepEqual(view.policy, policy, '名单规则与发布回执不符');
    }
    writeFileSync(join(stage, name), bytes);
  }
  assert.equal(digest.digest('hex'), snapshot.sha256, '文件内容或路径与发布回执不符');
  writeFileSync(join(stage, 'status.json'), receipt);
  return release;
}

// A missing or mixed snapshot must fail predev/prebuild, not ship a status-only
// site. Keep the last complete local copy until all files have passed the check.
mkdirSync(join(web, '.next'), { recursive: true });
const work = mkdtempSync(join(web, '.next', 'release-'));
const stage = join(work, 'data');
const backup = join(work, 'previous');
try {
  const release = prepare(stage);
  mkdirSync(join(web, 'public'), { recursive: true });
  if (existsSync(target)) renameSync(target, backup);
  try {
    renameSync(stage, target);
  } catch (error) {
    if (existsSync(backup)) renameSync(backup, target);
    throw error;
  }
  console.log(`已复制公开快照 ${release.as_of} · 发布时 ${release.status} · ${release.issuers} 家 / ${release.securities} 只`);
} catch (error) {
  console.error('公开快照复制失败：', error.message);
  console.error('请取回同一次发布的 data/index.json、data/companies/ 和 data/public/（含 release.json）。');
  process.exitCode = 1;
} finally {
  rmSync(work, { recursive: true, force: true });
}
