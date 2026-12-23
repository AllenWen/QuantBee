import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';
import type { FactorView, Ledger, ResearchView } from '../src/lib/desk';

// No Python fixture. Exercise the actual exported site with an older release.
const live = (name: string) => JSON.parse(readFileSync(`../data/public/${name}.json`, 'utf8'));
const research: ResearchView = live('research');
const ledger: Ledger = live('ledger');

test('无须重新发布也能回看带日期的真实首页、台账、公司与全市场目录', async ({ page }) => {
  const errors: string[] = [], files: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('response', res => { if (res.status() >= 400) errors.push(res.url()); });
  page.on('request', req => {
    const path = new URL(req.url()).pathname;
    if (path.startsWith('/data/')) files.push(path);
  });
  await page.clock.setFixedTime(new Date(Date.parse(research.as_of) + 7 * 86400000));
  await page.goto('/');
  await expect(page.locator('main').getByRole('alert')).toContainText(`历史快照 · ${research.as_of}`);
  const overview = page.getByRole('region', { name: '研究概览' });
  await expect(overview).toContainText(research.coverage.issuers.toLocaleString('en-US'));
  await expect(overview).toContainText(research.coverage.securities.toLocaleString('en-US'));
  await expect(overview).toContainText(`${ledger.read_count} 家`);
  const leads = page.getByRole('region', { name: '深挖线索' });
  await expect(leads).toContainText(`${ledger.leads.length} 家`);
  await expect(leads.locator('.lead-row')).toHaveCount(Math.min(ledger.leads.length, 3));
  const factors = page.locator('.factor-preview');
  for (const method of ['graham', 'buffett']) {
    const board: FactorView = live(method);
    const label = method === 'graham' ? '格雷厄姆' : '巴菲特';
    await factors.getByRole('button', { name: new RegExp(label) }).click();
    await expect(factors.getByRole('link', { name: /完整榜单/ })).toHaveAttribute('href', `/${method}/`);
    await expect(factors.locator('tbody tr')).toHaveCount(Math.min(4, board.rows.length));
    if (board.rows.length) {
      const first = board.rows[0];
      const row = factors.locator('tbody tr').first();
      await expect(row).toContainText(first.ticker);
      await expect(row).toContainText('multiple' in first ? `${first.multiple.toFixed(3)}×` : `${(first.fcff_yield * 100).toFixed(2)}%`);
    } else if (board.status === 'READY' && !board.coverage.complete_issuers) {
      await expect(factors).toContainText('财务字段');
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  expect(files).toEqual(['/data/status.json', '/data/public/research.json']);
  if (ledger.leads.length) {
    const first = ledger.leads[0];
    await expect(leads.locator('.lead-row').first()).toContainText(first.name);
    await leads.getByRole('link', { name: '全部线索' }).click();
    await expect(page.getByRole('button', { name: /深挖线索/ })).toHaveAttribute('aria-pressed', 'true');
    await expect(page.locator('.reading-note').first()).toContainText(first.reason);
    await page.getByRole('link', { name: first.ticker }).first().click();
    await page.getByText(/初读原文与定位/).click();
    await expect(page.locator('.dossier-fold[open]')).toContainText(first.fact);
    await expect(page.locator('main').getByRole('alert')).toContainText('历史快照');
  }
  await page.goto('/universe/');
  await expect(page.locator('tbody tr').first()).toBeVisible();
  expect(errors).toEqual([]);
});
