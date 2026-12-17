import type { Entry, Market, Metric, Quote, Research, Track, Trend } from './types';

export const markets: Record<Market, string> = { A_SHARE: '沪深 A 股', HK_CONNECT: '港股通' };
export const tracks: Record<Track, string> = { GIANT: '阳光巨头', STONE: '石头下金子', OTHER: '其他' };
export const trends: Record<Trend, string> = {
  IMPROVING: '经营变好', STABLE: '经营走平', DETERIORATING: '经营变差', INSUFFICIENT_DATA: '数据不足',
};
export const research: Record<Research, string> = {
  UNRESEARCHED: '未研究', RESEARCHED: '已研究', OUTDATED: '待更新',
};
const reasons: Record<string, string> = {
  financial_or_reit: '金融、地产或 REIT 行业不适用现金流折现估值',
  non_positive_owner_earnings: '所有者收益非正',
  non_positive_conservative_dcf: '保守估值非正',
  missing_market_cap: '缺少市值快照',
  missing_financials: '缺少财报数据',
  fx_unavailable: '缺少币种折算率',
  currency_mismatch: '市值与估值币种不一致',
  rich_valuation: '市值不低于保守估值',
  unresearched: '尚未深度研究',
  researched: '已深度研究',
};

export const companyUrl = (ticker: string) => `/company/?id=${encodeURIComponent(ticker)}`;
export const matches = (company: Entry, query: string) =>
  `${company.ticker} ${company.name}`.toLowerCase().includes(query.trim().toLowerCase());

export function number(n: Metric | undefined, digits = 2): string {
  if (n == null || !Number.isFinite(n)) return '—';
  return n.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function percent(n: Metric | undefined, signed = false, suffix = '%', digits = 2) {
  return n == null ? '—' : `${signed && n > 0 ? '+' : ''}${number(n * 100, digits)}${suffix}`;
}

export function amountParts(n: number, currency: string) {
  const [scale, magnitude] = Math.abs(n) >= 1e8 ? [1e8, '亿'] : Math.abs(n) >= 1e4 ? [1e4, '万'] : [1, ''];
  const unit = currency === 'CNY' ? '元' : currency === 'HKD' ? '港元' : currency;
  return { value: number(n / scale), unit: `${magnitude}${unit}` };
}

export function amount(n: Metric | undefined, currency: string) {
  if (n == null) return '—';
  const { value, unit } = amountParts(n, currency);
  return `${value} ${unit}`;
}

export function tone(n: Metric | undefined) {
  return n == null || n === 0 ? 'text-ink' : n > 0 ? 'text-gain' : 'text-loss';
}

export const notApplicable = (c: Quote) => c.is_financial_or_reit || c.valuation_status === 'VALUATION_NOT_APPLICABLE';
export const margin = (c: Quote) => !notApplicable(c) && c.valuation_status === 'OK' ? c.margin_of_safety : null;

export function valuationIssue(c: Quote) {
  if (notApplicable(c)) return reasons.financial_or_reit;
  if (c.valuation_status === 'OK') return null;
  return (c.valuation_reason && (reasons[c.valuation_reason] || c.valuation_reason)) || '估值数据不足';
}

export function reasonText(key: string, threshold: number) {
  if (key === 'shallow_discount') return `折价不足 ${percent(threshold, false, '%', 0)}`;
  if (key === 'financial_or_reit') return '金融 / 地产 / REIT，估值不适用';
  return reasons[key] || key;
}
