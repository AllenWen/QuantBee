// Only publish validated artifacts. Never expose the upstream cache or failure logs.
import { copyFileSync, mkdirSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const source = fileURLToPath(new URL('../../data/', import.meta.url));
const target = fileURLToPath(new URL('../public/data/', import.meta.url));
const index = JSON.parse(readFileSync(join(source, 'index.json'), 'utf8'));
const files = new Set(readdirSync(join(source, 'companies')).filter(name => name.endsWith('.json')));
if (files.size !== index.companies.length || index.companies.some(c => !files.has(`${c.ticker}.json`))) {
  throw new Error('索引与公司档案不一致。请在仓库根目录运行 python3 -m engine.build_index。');
}

// Remove delisted/renamed files from a previous build as well.
rmSync(target, { recursive: true, force: true });
mkdirSync(join(target, 'companies'), { recursive: true });
copyFileSync(join(source, 'index.json'), join(target, 'index.json'));
for (const name of files) {
  copyFileSync(join(source, 'companies', name), join(target, 'companies', name));
}
console.log(`已同步全市场索引和 ${files.size} 份公司档案（行情日期：${index.as_of ?? '未知'}）。`);
