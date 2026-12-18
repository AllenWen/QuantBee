import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';
import type { Company, MarketIndex } from '../src/lib/types';

const index: MarketIndex = JSON.parse(readFileSync('../data/index.json', 'utf8'));
const sample = index.companies[0];
let errors: string[];

test.beforeEach(({ page }) => {
  errors = [];
  page.on('pageerror', err => errors.push(err.message));
  page.on('console', msg => { if (msg.type() === 'error') errors.push(msg.text()); });
  page.on('response', res => { if (res.status() >= 400) errors.push(`${res.status()} ${res.url()}`); });
});

test.afterEach(async ({ page }) => {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(errors).toEqual([]);
});

test('雷达按索引降序展示，并支持赛道、趋势与列表切换', async ({ page }) => {
  await page.goto('/');
  const cards = page.locator('main article');
  await expect(cards).toHaveCount(Math.min(10, index.companies.length));
  await expect(cards.first()).toContainText(sample.ticker);
  await page.getByRole('button', { name: '阳光巨头' }).click();
  await page.getByLabel('经营趋势', { exact: true }).selectOption('IMPROVING');
  const matches = index.companies.filter(c => c.track === 'GIANT' && c.marginal_trend === 'IMPROVING');
  await expect(cards).toHaveCount(Math.min(10, matches.length));
  await page.getByRole('button', { name: '全部赛道' }).click();
  await page.getByLabel('经营趋势', { exact: true }).selectOption('');
  await page.getByRole('button', { name: '列表视图' }).click();
  await expect(page.locator('tbody tr').first()).toContainText(sample.ticker);
  await page.getByRole('button', { name: '指标说明' }).click();
  await expect(page.getByRole('dialog')).toContainText('保守股权价值');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).not.toBeVisible();
});

test('目录翻页与组合筛选；变更条件回到第一页', async ({ page }) => {
  // In-memory rows keep paging testable even when the checkout has only two profiles.
  const companies = Array.from({ length: 21 }, (_, i) => ({
    ...sample, name: `分页样本${i}`, ticker: `${String(i + 1).padStart(6, '0')}.SZ`,
    market: 'A_SHARE', sector: '测试行业', screen_bucket: 'MODEST',
    screening_reason: 'shallow_discount', research_status: i === 20 ? 'OUTDATED' : 'UNRESEARCHED',
  }));
  await page.route('**/data/index.json', route => route.fulfill({ json: {
    ...index, companies, counts: { ...index.counts, total: 21, by_market: { A_SHARE: 21 } },
  } }));
  await page.goto('/universe/');
  const rows = page.locator('tbody tr');
  await expect(rows).toHaveCount(20);
  await page.getByRole('button', { name: '下一页' }).click();
  await expect(rows).toHaveCount(1);
  await page.getByLabel('研究状态', { exact: true }).selectOption('OUTDATED');
  await page.getByLabel('市场', { exact: true }).selectOption('A_SHARE');
  await page.getByLabel('行业', { exact: true }).selectOption('测试行业');
  await page.getByLabel('未入选原因', { exact: true }).selectOption('shallow_discount');
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText('000021.SZ');
  await expect(page.getByRole('button', { name: '上一页' })).toBeDisabled();
  await page.getByRole('button', { name: '重置' }).click();
  const input = page.getByLabel('搜索代码或名称');
  await input.fill('000010.sz');
  await expect(rows.first()).toContainText('分页样本9');
  await input.fill('分页样本20');
  await expect(rows.first()).toContainText('000021.SZ');
  await input.fill('无此公司');
  await expect(page.getByText('未找到符合条件的公司')).toBeVisible();
});

test('经营边际分栏与全局搜索打开同一个详情路由', async ({ page }) => {
  await page.goto('/trends/');
  for (const [name, trend] of [['正在变好', 'IMPROVING'], ['开始变差', 'DETERIORATING']]) {
    const column = page.getByRole('region', { name });
    const expected = index.companies.find(c => c.marginal_trend === trend);
    if (!expected) {
      await expect(column).toContainText(`暂无${name}的公司`);
      continue;
    }
    await expect(column).toContainText(expected.ticker);
    for (const metric of ['自由现金流剪刀差', '营运资本占用率', '增量 ROIC']) {
      await expect(column).toContainText(metric);
    }
  }
  await page.getByRole('button', { name: '搜索公司或代码' }).click();
  await page.getByRole('textbox').fill(sample.ticker);
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(`/company/?id=${sample.ticker}`);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(sample.name);
  await expect(page.getByText('估值桥接')).toBeVisible();
  await expect(page.getByText('唯一死穴（核心反证）')).toBeVisible();
});

test('详情页只请求目标档案，估值不适用时不画估值条，证据链接可打开', async ({ page, context }) => {
  const profile: Company = JSON.parse(readFileSync(`../data/companies/${sample.ticker}.json`, 'utf8'));
  const url = 'https://www.sse.com.cn/';
  // Intercept both the local fixture and the new tab. Never publish this test as research.
  await context.route(url, route => route.fulfill({ body: 'mock disclosure' }));
  const requests: string[] = [];
  const file = `/data/companies/${sample.ticker}.json`;
  await page.route('**/data/**', route => {
    requests.push(new URL(route.request().url()).pathname);
    return route.fulfill({ json: {
      ...profile, is_financial_or_reit: true, valuation_status: 'VALUATION_NOT_APPLICABLE',
      valuation_reason: 'financial_or_reit', discount_rate: null, margin_of_safety: null,
      conservative_dcf: null, base_dcf: null, valuation_inputs: { method: 'n_a', formula: 'qb-dcf-v1' },
      citations: [{ title: '测试链接', doc_type: 'announcement', url }],
    } });
  });
  await page.goto(`/company/?id=${sample.ticker}`);
  await expect(page.getByText('估值不适用', { exact: true })).toBeVisible();
  await expect(page.getByText(/行业不适用现金流折现估值/)).toBeVisible();
  await expect(page.locator('.value-bars')).toHaveCount(0);
  expect(requests).toEqual([file]);
  const popup = page.waitForEvent('popup');
  await page.getByRole('link', { name: '测试链接' }).click();
  const disclosure = await popup;
  await expect(disclosure.locator('body')).toContainText('mock disclosure');
  await disclosure.close();
});
