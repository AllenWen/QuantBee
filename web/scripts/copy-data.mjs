// Neither prebuild nor predev is a publisher. Only copy an exactly verified release.
import { spawnSync } from 'node:child_process';
import { copyFileSync, cpSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const root = join(process.cwd(), '..');
const from = join(root, 'data');
const to = join(root, 'web', 'public', 'data');
rmSync(to, { recursive: true, force: true });
mkdirSync(to, { recursive: true });
const check = spawnSync('python3', ['-m', 'engine.publish', '--web-status'], {
  cwd: root, encoding: 'utf8', maxBuffer: 32 * 1024 * 1024,
});
// A validation failure is a real screen, not an empty list. If the validator
// itself cannot run, fail the build instead of inventing any JSON.
if (check.error) throw check.error;
if (!check.stdout) throw new Error(check.stderr || '发布程序没有返回诊断');
const diagnostic = JSON.parse(check.stdout);
if ((check.status !== 0 && diagnostic.status !== 'FAILED') ||
    !['READY', 'STALE', 'FAILED'].includes(diagnostic.status)) {
  throw new Error(check.stderr || '无法核验快照');
}
if (diagnostic.status === 'FAILED' || diagnostic.error) {
  console.warn('仅发布诊断，未复制旧快照：', diagnostic.error);
} else {
  mkdirSync(join(to, 'public'), { recursive: true });
  copyFileSync(join(from, 'index.json'), join(to, 'index.json'));
  for (const view of ['tasks', 'scans', 'research', 'graham', 'buffett', 'ledger']) {
    copyFileSync(join(from, 'public', `${view}.json`), join(to, 'public', `${view}.json`));
  }
  for (const path of ['companies', 'public/companies']) {
    cpSync(join(from, path), join(to, path), { recursive: true });
  }
  console.log(`已复制核验快照 ${diagnostic.as_of} · ${diagnostic.status}`);
}
writeFileSync(join(to, 'status.json'), check.stdout);
