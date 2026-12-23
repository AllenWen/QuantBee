import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { test, expect, type Page } from '@playwright/test';
import type { ResearchView, Ledger, FactorView, PublicationStatus } from '../src/lib/desk';

// Exactly the same Python writer as production; its cwd is a TemporaryDirectory
// for all publication paths. The response bodies never enter the exported site.
const sample = JSON.parse(execFileSync('python3',['-m','tests.desk_fixture'], {cwd:'..',encoding:'utf8'}));
const live = (name: string) => JSON.parse(readFileSync(`../data/public/${name}.json`, 'utf8'));
let errors: string[];
test.beforeEach(async ({ page }) => {
  errors=[];
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => { if (m.type()==='error') errors.push(m.text()); });
  page.on('response', r => { if (r.status() >= 400) errors.push(r.url()); });
});
async function fits(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
}
test.afterEach(async ({ page }) => {
  await fits(page);
  expect(errors).toEqual([]);
});
async function example(page: Page) {
  await page.clock.setFixedTime(new Date('2026-12-23T11:00:00Z'));
  await page.route('**/data/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (!(path in sample)) throw new Error(`unexpected fixture lookup ${path}`);
    return route.fulfill({json:sample[path]});
  });
}

test('真实首页如实展示发布计数，因子页按发布顺序展示、明细可搜，可返回研究页', async ({ page }) => {
  const r: ResearchView = live('research');
  await page.clock.setFixedTime(new Date(`${r.as_of}T12:00:00Z`));
  await page.goto('/');
  for (const key of ['safety','watch'] as const) {
    const section = page.locator(`.${key}`);
    await expect(section.locator('header')).toContainText(`${r[key].length} 只`);
    await expect(section.locator('article')).toHaveCount(r[key].length);
    if (!r[key].length) await expect(section.getByRole('status')).toBeVisible();
  }
  await expect(page.locator('main')).not.toContainText('耐酸阀');
  await fits(page);
  for (const name of ['graham','buffett']) {
    const data: FactorView = live(name);
    const label = name === 'graham' ? '格雷厄姆因子榜' : '巴菲特因子榜';
    await page.getByRole('navigation',{name:'主导航'}).getByRole('link',{name:label}).click();
    await expect(page.getByRole('heading',{name:label})).toBeVisible();
    await page.getByText('完整公式、门槛与数据要求').click();
    await expect(page.getByLabel('计算方法')).toContainText(data.policy.formula);
    await expect(page.getByLabel('计算方法')).toContainText(data.policy.requirements);
    if (!data.rows.length) await expect(page.getByText('本期没有符合全部条件的证券')).toBeVisible();
    else {
      const first=page.locator('.ranked').first();
      await expect(first).toContainText(data.rows[0].ticker);
      await first.getByText('入榜原因与计算原值').click();
      await expect(first).toContainText(data.rows[0].reason);
      await expect(first).toContainText(data.rows[0].available_on);
      await expect(first).toContainText(data.rows[0].price_date);
      await fits(page);
    }
    const excluded = data.excluded[0];
    await page.getByLabel('搜索未入榜证券').fill(excluded.ticker);
    await expect(page.locator('.excluded-row')).toHaveCount(1);
    await expect(page.locator('.excluded-row')).toContainText(excluded.reasons[0]);
    await page.getByRole('button',{name:/口径异常/}).click();
    await page.getByLabel('搜索未入榜证券').fill('');
    await fits(page);
  }
});

test('真实台账能沿固定包读到第一家、查略过理由、打开两地同一发行人和重列原文', async ({ page }) => {
  const book:Ledger=live('ledger');
  await page.goto('/scans/');
  await expect(page.getByRole('heading',{ name:'研究台账' })).toBeVisible();
  const progress = page.getByLabel('名册与续读断点');
  if (book.next_issuer_id) await expect(progress).toContainText(book.next_issuer_id);
  await progress.locator('summary').click();
  await expect(progress).toContainText(book.roster_version);
  await page.getByRole('button',{name:/略过理由/}).click();
  const input=page.getByLabel('搜索阅读记录');
  const first=book.entries.find(e => e.status==='SKIP')!;
  await input.fill(first.issuer_id);
  await expect(page.locator('.reading-note')).toContainText(first.reason);
  await page.locator('.reading-note summary').click();
  await expect(page.locator('.reading-note .citation')).toContainText(first.source!.sha256);
  await fits(page);
  await page.getByRole('button',{name:/逐家阅读/}).click();
  await input.fill('02202.HK');
  await page.getByRole('link',{name:'02202.HK'}).click();
  await expect(page.locator('.business')).toContainText('预售');
  await expect(page.locator('.price-view')).toContainText('HKD');
  await page.getByText('查看总股本与报价口径').click();
  await expect(page.locator('.price-view')).toContainText('整司分母');
  await page.getByRole('link',{name:/000002.SZ · CNY/}).click();
  await expect(page.locator('.price-view')).toContainText('CNY');
  await expect(page.locator('.business')).toContainText('预售');
  await fits(page);
  await page.goto('/company/?id=000019.SZ');
  await page.getByText(/因子线索与合并财报摘录/).click();
  const filings = page.locator('.filing').filter({hasText:'合并财报 2023-12-31'});
  await expect(filings).toHaveCount(2);
  await filings.last().locator('summary').click();
  await expect(filings.last()).toContainText('2025-04-29');
  await expect(filings.last()).toContainText('重列');
});

test('临时发布：一家公司两条路线并列、两只证券分列、估值及复核可回查', async ({ page }) => {
  await example(page);
  await page.goto('/');
  const safe=page.getByRole('region',{name:'安全边际够'});
  const watch=page.getByRole('region',{name:'值得跟踪'});
  await expect(safe).toContainText('000001.SZ');
  await expect(safe).not.toContainText('00001.HK');
  await expect(safe).toContainText('30.0%');
  await expect(watch).toContainText('00001.HK');
  await expect(watch).toContainText('8.75');
  await expect(watch).toContainText('停止跟踪');
  await expect(watch).toContainText('为什么等');
  await expect(safe.locator('.interval')).toHaveCount(2);
  await expect(watch.locator('.interval')).toHaveCount(2);
  await fits(page);
  await watch.getByRole('link',{name:/展开公司研究/}).click();
  await expect(page.locator('.story').first()).toContainText('耐酸阀');
  await expect(page.locator('.reasoning').first()).toContainText('出保后');
  await expect(page.locator('.price-view')).toContainText('现价要求');
  await page.getByText(/格雷厄姆 · 复核通过 · 估值/).click();
  await page.getByText(/程序复算 · qb-realization/).click();
  await expect(page.getByText('最大折损项').first()).toBeVisible();
  await page.locator('.check:visible').getByText('独立重录与复算明细').click();
  await expect(page.locator('.check:visible')).toContainText('checker');
  await expect(page.locator('.check:visible')).toContainText('普通股现值');
});

test('临时发布：正 NCAV 两级标识、三年 FCFF 和 EV 分解均来自后端', async ({page}) => {
  await example(page);
  await page.goto('/graham/');
  const first=page.locator('.ranked').first();
  await expect(first).toContainText('低于 2/3');
  await expect(first).toContainText('低于 1');
  await fits(page);
  await page.goto('/buffett/');
  await expect(first).toContainText('15.00%');
  await first.locator('summary').click();
  await expect(first.locator('.series > div')).toHaveCount(3);
  await expect(first.locator('.series')).toContainText('经营营运资金增量');
  await expect(first.locator('.raw-data')).toContainText('合并 EV800');
});

test('只有错误诊断而无可用快照时不显示上一次的名单，也不伪装成双空榜', async ({page}) => {
  const status:PublicationStatus=sample['/data/status.json'];
  const requests: string[]=[];
  await page.route('**/data/**',route => {
    requests.push(new URL(route.request().url()).pathname);
    const failure = requests.length === 1;
    return route.fulfill({json:{...status, status:failure?'FAILED':'STALE',error:failure?'缺少原件':'需要重新发布',
      missing:failure?[{title:'合并年报原文',sha256:'e'.repeat(64),input_id:'rd-01',issuer_id:'alpha'}]:[]}});
  });
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'发布失败'})).toBeVisible();
  await page.getByText(/需补齐的原件/).click();
  await expect(page.locator('main')).toContainText('e'.repeat(64));
  await page.getByRole('button',{name:'重新读取状态'}).click();
  await expect(page.getByRole('heading',{name:'数据过期'})).toBeVisible();
  await expect(page.locator('.research-list')).toHaveCount(0);
  expect(requests).toEqual(['/data/status.json','/data/status.json']);
});

test('跨 UTC 日自动切换到回看模式，旧名单需主动展开，因子与公司页不再给出现时结论', async ({ page }) => {
  await example(page);
  await page.goto('/');
  await expect(page.locator('.safety')).toContainText('000001.SZ');
  await page.clock.setFixedTime(new Date('2026-12-24T00:01:00Z'));
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.locator('main').getByRole('alert')).toContainText('历史快照');
  await expect(page.locator('main').getByRole('alert')).toContainText('2026-12-23');
  await expect(page.locator('.desk-asof .ready')).toHaveCount(0);
  await expect(page.locator('.research-list .pick:visible')).toHaveCount(0);
  await page.locator('.safety').getByText(/回看当时的名单/).click();
  await expect(page.locator('.safety .pick')).toContainText('当时达到折价线');
  await page.locator('.safety').getByRole('link', { name: /展开公司研究/ }).click();
  await expect(page.locator('.price-view')).toContainText('历史报价');
  await expect(page.locator('.price-view')).toContainText('当时达到折价线');
  await page.goto('/graham/');
  await expect(page.getByRole('heading', { name: /历史排序/ })).toBeVisible();
  await expect(page.locator('.ranked').first()).toBeVisible();
  await page.goto('/ledger/');
  await expect(page.locator('.reading-note').first()).toBeVisible();
  await expect(page.getByRole('button', { name: '搜索公司或代码' })).toBeEnabled();
});

test('发布时行情就已过期：台账可查，定价与因子排名保持暂停', async ({ page }) => {
  await example(page);
  const meta = { status: 'STALE', market_date: '2026-12-10' };
  const research = sample['/data/public/research.json'];
  const empty = { complete_issuers: 1, rows: [] };
  await page.route('**/status.json', route => route.fulfill({ json: { ...sample['/data/status.json'], ...meta } }));
  await page.route('**/research.json', route => route.fulfill({ json: {
    ...research, ...meta, safety: [], watch: [], coverage: { ...research.coverage, graham: 0, buffett: 0 },
    preview: { leads: research.preview.leads, graham: empty, buffett: empty },
  } }));
  await page.goto('/');
  await expect(page.locator('main').getByRole('alert')).toContainText('定价已暂停');
  await expect(page.locator('.safety')).toContainText('暂停');
  await expect(page.locator('.factor-preview')).toContainText('暂停');
  await expect(page.locator('.lead-row').first()).toBeVisible();
  await expect(page.locator('.pick')).toHaveCount(0);
});

test('指针报价不一致、因子榜缺行或首页节选不完整时拒绝拼接展示', async ({page}) => {
  await example(page);
  const pointer = '/data/companies/000001.SZ.json';
  await page.route('**' + pointer, route => route.fulfill({json:{...sample[pointer], price:0.01}}));
  await page.goto('/company/?id=000001.SZ');
  await expect(page.getByText('无法读取 000001.SZ 档案', {exact:false})).toBeVisible();
  await expect(page.locator('.price-view')).toHaveCount(0);
  const data = sample['/data/public/graham.json'];
  await page.route('**/graham.json', route => route.fulfill({json:{...data,rows:[]}}));
  await page.goto('/graham/');
  await expect(page.getByText('发布文件读取失败')).toBeVisible();
  await expect(page.locator('.no-rows')).toHaveCount(0);
  const research = sample['/data/public/research.json'];
  await page.route('**/research.json', route => route.fulfill({ json: {
    ...research, preview: { ...research.preview, leads: [] },
  } }));
  await page.goto('/');
  await expect(page.getByText('发布文件读取失败')).toBeVisible();
  await expect(page.locator('.research-list')).toHaveCount(0);
});
