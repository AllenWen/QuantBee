import { copyFileSync, cpSync, existsSync, mkdirSync, rmSync } from 'node:fs';
import { join } from 'node:path';

const root = process.cwd();
const from = join(root, '..', 'data');
const to = join(root, 'public', 'data');
rmSync(to, { recursive: true, force: true });
mkdirSync(join(to, 'public', 'companies'), { recursive: true });
mkdirSync(join(to, 'companies'), { recursive: true });

copyFileSync(join(from, 'index.json'), join(to, 'index.json'));
copyFileSync(join(from, 'public', 'tasks.json'), join(to, 'public', 'tasks.json'));
if (existsSync(join(from, 'public', 'scans.json'))) {
  copyFileSync(join(from, 'public', 'scans.json'), join(to, 'public', 'scans.json'));
}

// 主要数据源是发行主体完整档案；兼容的按证券指针也一并复制，供旧链接与详情页入口使用。
cpSync(join(from, 'public', 'companies'), join(to, 'public', 'companies'), { recursive: true });
cpSync(join(from, 'companies'), join(to, 'companies'), { recursive: true });

console.log('data copied');
