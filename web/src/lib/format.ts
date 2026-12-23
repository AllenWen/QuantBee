import type {
  Claim, ClaimKind, ClaimTopic, ConclusionStatus, Entry, Excellence, Lens, Market, Metric,
  Quote, Research, Track, Trend, Verdict,
} from './types';

export const markets: Record<Market, string> = { A_SHARE: '沪深 A 股', HK_CONNECT: '港股通' };
export const tracks: Record<Track, string> = { GIANT: '阳光巨头', STONE: '石头下金子', OTHER: '其他' };
export const trends: Record<Trend, string> = {
  IMPROVING: '经营变好', STABLE: '经营走平', DETERIORATING: '经营变差',
  INSUFFICIENT_DATA: '数据不足', NOT_EVALUATED: '质量闸门未评估',
};
export const research: Record<Research, string> = {
  UNRESEARCHED: '未研究', RESEARCHED: '已复核研究', DISPUTED: '有实质争议',
};
export const excellence: Record<Excellence, string> = {
  CANDIDATE: '候选待研', EVIDENCE_SUPPORTED: '证据支持', DISPUTED: '有争议',
  FALSIFIED: '已证伪', OUTDATED: '待更新', INSUFFICIENT_DATA: '证据不足',
  NOT_APPLICABLE: '不适用', NOT_TRACKED: '未纳入',
};
export const lenses: Record<Lens, string> = {
  DURABILITY: '长期优势', VALUATION: '保守估值', BOTH: '长期 + 估值',
};
export const verdicts: Record<Verdict, string> = {
  APPROVE: '复核通过', NEEDS_WORK: '需修改', DISPUTED: '实质分歧',
};
export const conclusionStatus: Record<ConclusionStatus, string> = {
  SUPPORTED: '支持', NOT_SUPPORTED: '当前不支持', INSUFFICIENT_EVIDENCE: '证据不足',
  NOT_APPLICABLE: '不适用', SUPERSEDED: '原判断已被推翻',
};
export const topics: Record<ClaimTopic, string> = {
  OPERATING_QUALITY: '经营质量', PER_SHARE_VALUE: '每股价值',
  ADAPTATION: '适应变化', CAPITAL_GOVERNANCE: '资本与治理', GENERAL: '综合',
};
export const claimKinds: Record<ClaimKind, string> = {
  HISTORICAL_FACT: '历史事实', CURRENT_JUDGEMENT: '当前判断', FUTURE_ASSUMPTION: '未来假设',
};
export const stances: Record<'SUPPORT' | 'OPPOSE', string> = { SUPPORT: '支持', OPPOSE: '相反' };
const reasons: Record<string, string> = {
  SPECIAL_INDUSTRY: '特殊行业：银行 / 保险 / 券商 / 多元金融 / 房地产开发等',
  ST_RISK: 'ST/*ST 风险警示',
  CUMULATIVE_DEDUCT_LOSS: '近三年扣非净利润累计为负',
  LATEST_DEDUCT_LOSS: '最新年度扣非净利润为负（核心主业转亏）',
  THIN_CORE_MARGIN: '扣非净利率过薄（近三年 < 5% 或最新年度 < 4%）',
  LOW_CASH_CONVERSION: '累计经营现金流低于净利润的 70%',
  NON_POSITIVE_CUMULATIVE_FCF: '累计自由现金流不为正',
  LOW_AVERAGE_RETURNS: '近三年平均 ROIC / ROE 低于 8%',
  LOW_LATEST_RETURNS: '最新年度 ROIC / ROE 低于 6%',
  quality_data_insufficient: '商业质量证据不足，未进入精细估值',
  financial_or_reit: '金融、地产或 REIT 行业不适用现金流折现估值',
  non_positive_owner_earnings: '所有者收益非正',
  non_positive_deduct_net_income: '最新年度扣非净利润非正，初筛不作永续折现',
  non_positive_conservative_dcf: '保守估值非正',
  missing_market_cap: '缺少市值快照',
  missing_total_shares: '缺少可核验的全公司总股本，禁止用单地挂牌股本估算',
  ambiguous_total_shares: '跨市场总股本存在冲突（差异 > 5%），暂不估算安全边际',
  WORKING_CAPITAL_DISTORTED: '经营现金流受营运资金占款或剧烈波动畸变，初筛不输出安全边际',
  CASHFLOW_PROFIT_DIVERGENCE: '经营现金流显著高于扣非利润，初筛不作永续折现',
  missing_financials: '缺少财报数据',
  fx_unavailable: '缺少币种折算率',
  currency_mismatch: '市值与估值币种不一致',
  rich_valuation: '市值不低于保守估值',
  shallow_discount: '折价不足深度初筛线',
};

export const companyUrl = (ticker: string) => `/company/?id=${encodeURIComponent(ticker)}`;
export const matches = (company: Entry, query: string) =>
  `${company.ticker} ${company.name}${company.name_en ? ` ${company.name_en}` : ''}`
    .toLowerCase().includes(query.trim().toLowerCase());

export function number(n: Metric | undefined, digits = 2): string {
  if (n == null || !Number.isFinite(n)) return '—';
  return n.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function percent(n: Metric | undefined, signed = false, suffix = '%', digits = 2) {
  return n == null ? '—' : `${signed && n > 0 ? '+' : ''}${number(n * 100, digits)}${suffix}`;
}

export function amountParts(n: number, currency: string | null | undefined) {
  const [scale, magnitude] = Math.abs(n) >= 1e8 ? [1e8, '亿'] : Math.abs(n) >= 1e4 ? [1e4, '万'] : [1, ''];
  const unit = currency === 'CNY' ? '元' : currency === 'HKD' ? '港元' : currency;
  return { value: number(n / scale), unit: `${magnitude}${unit}` };
}

export function amount(n: Metric | undefined, currency: string | null | undefined) {
  if (n == null) return '—';
  const { value, unit } = amountParts(n, currency);
  return `${value} ${unit}`;
}

export function tone(n: Metric | undefined) {
  return n == null || n === 0 ? 'text-ink' : n > 0 ? 'text-gain' : 'text-loss';
}

type Priceable = Pick<Entry, 'is_financial_or_reit' | 'valuation_status' | 'valuation_reason' | 'margin_of_safety'>;
export const notApplicable = (c: Priceable) => c.is_financial_or_reit || c.valuation_status === 'VALUATION_NOT_APPLICABLE';
export const qualitySkipped = (c: Priceable) => c.valuation_status === 'SKIPPED_QUALITY_GATE';
export const margin = (c: Priceable) => !notApplicable(c) && c.valuation_status === 'OK' ? c.margin_of_safety : null;

export function valuationIssue(c: Priceable) {
  if (notApplicable(c)) return reasons.financial_or_reit;
  if (c.valuation_status === 'OK') return null;
  return (c.valuation_reason && (reasons[c.valuation_reason] || c.valuation_reason)) || '估值数据不足';
}

export function reasonText(key: string, threshold: number) {
  if (key === 'shallow_discount') return `折价不足 ${percent(threshold, false, '%', 0)}`;
  return reasons[key] || key;
}

/** 初筛与研究结论的展示区分：未复核公司不得以研究结论样式展示。 */
export const isScreenOnly = (c: Entry) =>
  c.research_status === 'UNRESEARCHED' || c.research_margin_of_safety == null;
