import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';
import type { Assessment, MarketIndex, PublicIssuer, SecurityPointer } from '../src/lib/types';

const url = 'https://www.sse.com.cn/';
const mockAssessment: Assessment = {
  research_id: 'test-research-01', task_id: 'task-test', parent_research_id: null,
  author_agent: 'agent-a', created_on: '2026-01-10', decision_as_of: '2026-01-10',
  research_lens: 'BOTH', question: '测试问题',
  conclusions: {
    DURABILITY: { status: 'INSUFFICIENT_EVIDENCE', text: '证据不足' },
    VALUATION: { status: 'NOT_SUPPORTED', text: '当前不支持' },
  },
  claims: [], counter_evidence: null, falsification_conditions: [],
  knowledge_scope: { saw_price: null, saw_prior_research: null, saw_other_agents: null, statement: '' },
  calculation: null,
  evidence: [{ id: 'e1', doc_type: 'announcement', title: '测试链接', publisher: '测试方', url,
               sha256: '0'.repeat(64), disclosed_on: '2026-01-01', period: null,
               locator: 'p1', note: '', currency: 'CNY', unit: '元', values: {} }],
  reviews: [], review_state: 'UNREVIEWED',
};

const index: MarketIndex = JSON.parse(readFileSync('../data/index.json', 'utf8'));
const issuer = index.companies[0];
const quote = issuer.securities[0];
// 与页面相同的拍平规则：每只证券一行，字段取发行主体 + 该证券行情。
const rows = index.companies.flatMap(i => i.securities.map(q => ({ ...i, ...q })));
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

test('首页把两张研究名单与线索分开，旧扫描与案例不挪作新进度', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: '公司研究台' })).toBeVisible();
  await expect(page.getByRole('region', {name:'安全边际够'})).toBeVisible();
  await expect(page.getByRole('region', {name:'值得跟踪'})).toBeVisible();
  await expect(page.getByText(/待核实线索|反面警示|数学初筛/)).toHaveCount(0);
  await page.getByRole('link', {name:'查看准入规则'}).click();
  await expect(page.getByText(/30% 是准入政策，不是收益承诺/)).toBeVisible();
  await page.getByRole('button', {name:'资料库'}).click();
  await page.getByRole('link', {name:'历史翻查记录'}).click();
  await expect(page.getByRole('heading', { name: '历史翻查记录（不计本轮进度）' })).toBeVisible();
  await expect(page.getByText('00012-hk').first()).toBeVisible();

  await page.goto('/company/?id=000088.SZ');
  await page.locator('.legacy-dossier > summary').click();
  await expect(page.getByRole('heading', { name: '商业翻查与初研记录' })).toBeVisible();
  await expect(page.getByText(/未经独立复核，不标成已确认的好生意/)).toBeVisible();

  await page.goto('/cases/');
  await expect(page.getByRole('heading', { name: /人工定性「毛估估」研究案例/ })).toBeVisible();
  // 假设是历史的，折价随本次快照重新定价。按代码逐行核对，不能串用 A / H 报价。
  const card = page.getByRole('article', { name: '长城汽车 深度案例' });
  const car = index.companies.find(c => c.issuer_id === '601633-sh')!;
  await expect(card.getByRole('row')).toHaveCount(3);
  for (const [ticker, currency, unit] of [['601633.SH', 'CNY', '元'], ['02333.HK', 'HKD', '港元']]) {
    const quote = car.securities.find(s => s.ticker === ticker)!;
    const scenario = car.curated!.securities.find(s => s.ticker === ticker)!;
    expect(quote.currency).toBe(currency);
    expect(quote.price).toBeGreaterThan(0);
    expect(scenario.price).toBe(quote.price);
    const tier = scenario.cgb_1_5pct;
    expect(tier.intrinsic_value_per_share).toBeGreaterThan(0);
    const margin = 1 - quote.price! / tier.intrinsic_value_per_share!;
    expect(tier.margin_of_safety).toBeCloseTo(margin, 5);
    const format = (n: number) => n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    const cells = card.getByRole('row').filter({ hasText: ticker }).getByRole('cell');
    await expect(cells.nth(1)).toHaveText(`${format(quote.price!)} ${unit}`);
    const pct = `${tier.margin_of_safety! > 0 ? '+' : ''}${format(tier.margin_of_safety! * 100)}%`;
    await expect(cells.nth(2)).toHaveText(`${format(tier.intrinsic_value_per_share!)} ${unit} (${pct})`);
  }
});

test('数学初筛页(/screen/)按索引降序展示，并支持赛道、趋势与列表切换', async ({ page }) => {
  await page.goto('/screen/');
  const passRows = rows.filter(r => r.quality_gate.status === 'PASS')
    .sort((a, b) => ((b.margin_of_safety ?? -999) - (a.margin_of_safety ?? -999)) || a.ticker.localeCompare(b.ticker));
  const cards = page.locator('main article');
  await expect(cards).toHaveCount(Math.min(10, passRows.length));
  if (passRows.length > 0) {
    await expect(cards.first()).toContainText(passRows[0].ticker);
  }
  await expect(page.getByText('数学初筛 · 仅供候选发现 · 非研究结论 · 非推荐').first()).toBeVisible();
  await expect(page.getByText('最近价格日')).toBeVisible();
  await expect(page.getByText(/最近研究截止/)).toBeVisible();
  await page.getByRole('button', { name: '阳光巨头' }).click();
  await page.getByLabel('经营趋势', { exact: true }).selectOption('IMPROVING');
  const matches = passRows.filter(c => c.track === 'GIANT' && c.marginal_trend === 'IMPROVING');
  await expect(cards).toHaveCount(Math.min(10, matches.length));
  await page.getByRole('button', { name: '全部赛道' }).click();
  await page.getByLabel('经营趋势', { exact: true }).selectOption('');
  await page.getByRole('button', { name: '列表视图' }).click();
  if (passRows.length > 0) {
    await expect(page.locator('tbody tr').first()).toContainText(passRows[0].ticker);
  }
  await page.getByRole('button', { name: '指标说明' }).click();
  await expect(page.getByRole('dialog')).toContainText('保守股权价值');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).not.toBeVisible();
});

test('目录翻页与组合筛选；变更条件回到第一页', async ({ page }) => {
  // In-memory rows keep paging testable even when the checkout has only two profiles.
  const companies = Array.from({ length: 21 }, (_, i) => ({
    ...issuer,
    name: `分页样本${i}`,
    sector: '测试行业',
    research_status: i === 20 ? 'DISPUTED' : 'UNRESEARCHED',
    securities: [{ ...quote, ticker: `${String(i + 1).padStart(6, '0')}.SZ`, market: 'A_SHARE' }],
  }));
  await page.route('**/data/index.json', route => route.fulfill({ json: {
    ...index, companies, counts: { ...index.counts, issuers: 21, securities: 21,
      by_market: { A_SHARE: 21 } },
  } }));
  await page.goto('/universe/');
  const rows = page.locator('tbody tr');
  await expect(rows).toHaveCount(20);
  await page.getByRole('button', { name: '下一页' }).click();
  await expect(rows).toHaveCount(1);
  await page.getByLabel('研究状态', { exact: true }).selectOption('DISPUTED');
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
    const expected = rows.find(c => c.marginal_trend === trend);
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
  await page.getByRole('textbox').fill(quote.ticker);
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(`/company/?id=${quote.ticker}`);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText(issuer.name);
  await expect(page.getByRole('heading', { name: '这家公司怎么赚钱' })).toBeVisible();
  await page.locator('.legacy-dossier > summary').click();
  await expect(page.getByRole('heading', { name: /估值桥接/ })).toBeVisible();
  // 未研究公司如实展示空结论，不伪造研究叙述。
  await expect(page.getByText('尚未形成经复核的一句话结论。')).toBeVisible();
  await expect(page.getByText(/尚无研究报告/)).toBeVisible();
});

test('详情页校验发布状态后只请求证券指针与公开档案，估值不适用时不画估值条，证据链接可打开', async ({ page, context }) => {
  const pointer: SecurityPointer = JSON.parse(readFileSync(`../data/companies/${quote.ticker}.json`, 'utf8'));
  const profile: PublicIssuer = JSON.parse(readFileSync(
    `../data/public/companies/${issuer.issuer_id}.json`, 'utf8'));
  // Intercept both the local fixture and the new tab. Never publish this test as research.
  await context.route(url, route => route.fulfill({ body: 'mock disclosure' }));
  const requests: string[] = [];
  const pointerFile = `/data/companies/${quote.ticker}.json`;
  const issuerFile = `/data/public/companies/${issuer.issuer_id}.json`;
  await page.route('**/data/**', route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/data/status.json') return route.continue();
    requests.push(path);
    if (path === issuerFile) {
      return route.fulfill({ json: {
        ...profile, is_financial_or_reit: true, assessments: [mockAssessment],
        excellence: { ...profile.excellence },
        valuations: profile.valuations.map(v => ({
          ...v, screen: v.screen && { ...v.screen, status: 'VALUATION_NOT_APPLICABLE', reason: 'financial_or_reit' },
        })),
      } });
    }
    return route.fulfill({ json: pointer });
  });
  await page.goto(`/company/?id=${quote.ticker}`);
  await page.locator('.legacy-dossier > summary').click();
  await expect(page.getByText('金融、地产或 REIT 行业不适用现金流折现估值').first()).toBeVisible();
  await expect(page.locator('.value-bars')).toHaveCount(0);
  expect(requests).toEqual([pointerFile, issuerFile]);
  const popup = page.waitForEvent('popup');
  await page.getByRole('link', { name: '测试链接' }).click();
  const disclosure = await popup;
  await expect(disclosure.locator('body')).toContainText('mock disclosure');
  await disclosure.close();
});

test('长期卓越候选页不显示估值与目标价，研究任务页列出开放问题', async ({ page }) => {
  await page.goto('/excellence/');
  await expect(page.getByRole('heading', { name: /长期卓越候选/ }).first()).toBeVisible();
  await expect(page.getByText(issuer.name).first()).toBeVisible();
  await expect(page.getByText('最强反证').first()).toBeVisible();
  // 不出现估值数字或综合评分模块；「目标价」字样只允许出现在免责声明里。
  await expect(page.locator('main').getByText(/安全边际|折价率|保守估值/)).toHaveCount(0);
  await page.goto('/tasks/');
  await expect(page.getByText('判断基准日').first()).toBeVisible();
  const cards = page.locator('main article');
  const count = await cards.count();
  expect(count).toBeGreaterThan(0);
  await page.getByLabel('任务状态', { exact: true }).selectOption('OPEN');
  const openCount = index.counts.open_tasks ?? 0;
  await expect(cards).toHaveCount(Math.min(openCount, 20));
});
