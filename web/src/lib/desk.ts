/** Read-only projections of engine.publish. No pricing, thresholds, votes or sort keys here. */
import type { Fx } from './types';

export type Method = 'GRAHAM' | 'BUFFETT';
export const methodNames = { GRAHAM: '格雷厄姆', BUFFETT: '巴菲特' };
export const factorUrls = { GRAHAM: '/graham/', BUFFETT: '/buffett/' };
export type QuoteBasis = {
  currency: string; price: number; price_date: string; financial_currency: string;
  total_shares: number; fx: Fx | null;
};
type Identity = { ticker: string; issuer_id: string; name: string };
type Policy = {
  version: string; max_quote_days: number; max_fx_days: number; max_annual_days: number; market_basis: string;
};
type Admission = Policy & {
  rule: string; scope: string; duration: string; min_margin: number; max_price_fraction: number; max_band_multiple: number;
};
type MethodPolicy = { version: string; formula: string; requirements: string; order: string };
type View = { as_of: string; market_date: string | null; status: 'READY' | 'STALE' };
export type PublicationStatus = {
  status: 'READY' | 'STALE' | 'FAILED'; error: string | null; as_of: string; market_date: string | null;
  issuers: number | null; securities: number | null;
  policy: Admission; methods: Record<Method, MethodPolicy>;
  missing: { sha256: string; title: string; issuer_id: string; task_id: string | null; input_id: string }[];
  checkpoint?: { read_count: number; next_issuer_id: string | null; name: string | null; package: Packet | null };
};
export type RoutePrice = {
  route: Method; research_id: string; low: number; high: number; revisit: number; margin: number;
  meets_policy: boolean; offering: string; rationale: string; why_wait: string; counter: string;
  withdraw: string; price_test: string; decision_as_of: string; expires_on: string;
};
export type Pause = { ticker: string; route: Method; research_id: string; reasons: string[] };
export type ResearchRow = Identity & QuoteBasis & { routes: RoutePrice[] };
export type ResearchView = View & {
  policy: Admission; safety: ResearchRow[]; watch: ResearchRow[]; paused: Pause[];
  preview: {
    leads: Ledger['leads'];
    graham: { complete_issuers: number; rows: Graham[] };
    buffett: { complete_issuers: number; rows: Buffett[] };
  };
  coverage: {
    issuers: number; securities: number; readings: number; leads: number; reports: number;
    statements: number; issuers_with_statements: number; graham: number; buffett: number;
    next_issuer_id: string | null; next_name: string | null; next_package: string | null;
  };
};
type Included = Identity & QuoteBasis & {
  rank: number; research_state: string; reason: string; basis: string; period_end: string; available_on: string; risks: string[];
};
export type Graham = Included & {
  current_assets: number; total_liabilities: number; senior_claims_ex_liabilities: number;
  ncav: number; ncav_per_share: number; multiple: number; below_two_thirds: boolean;
  below_one: boolean; ocf: number; consolidated_net_income: number;
};
export type Buffett = Included & {
  median_roic: number; cash_conversion: number; leverage: number; normalized_fcff: number; ev: number;
  fcff_yield: number; interest_debt: number; equity: number; preferred_equity: number; minority_interest: number;
  excess_cash: number; series: {
    period_end: string; available_on: string; tax_rate: number; operating_ebit: number; da: number; capex: number;
    operating_wc_change: number; average_invested_capital: number; ocf: number; consolidated_net_income: number;
    roic: number; fcff: number; normalized: number;
  }[];
};
export const categories = {
  MISSING: '缺数据', INAPPLICABLE: '不适用', INCONSISTENT: '口径异常', THRESHOLD: '未达门槛', PAUSED: '已暂停',
};
export type Exclusion = Identity & {
  research_state: string; reasons: string[]; category: keyof typeof categories; price_date: string | null; available_on: string | null;
};
export type FactorView = View & {
  coverage: { issuers: number; securities: number; complete_issuers: number; market_ready_securities: number };
  policy: Policy & MethodPolicy; route: Method; rows: (Graham | Buffett)[]; excluded: Exclusion[];
};
export type Source = {
  id: string; sha256: string; issuer_id: string; title: string; publisher: string; currency: string; unit: string;
  period_end: string; disclosed_on: string; locator: string; url: string;
  attribution: 'COMPANY_CLAIM' | 'DISCLOSURE' | 'COUNTERPARTY';
};
export type Reading = {
  reading_id: string; parent_reading_id: string | null; package_id: string; roster_version: string; issuer_id: string;
  decision_as_of: string; read_on: string; agent: string; status: 'DEEP_DIVE' | 'SKIP' | 'NEEDS_SOURCE';
  reason: string; fact: string | null; source: Source | null; business?: string; pitfall?: string;
};
export type Packet = {
  package_id: string; decision_as_of: string; range_start: string; range_end: string;
  count: number; read_count: number; next_issuer_id: string | null;
};
type Issuer = { issuer_id: string; name: string; tickers: string[] };
export type Ledger = {
  decision_as_of: string; roster_version: string; register_sha256: string | null; frozen: boolean; total: number;
  read_count: number; package_size: number; next_issuer_id: string | null; next_name: string | null; next_tickers: string[];
  packages: Packet[]; entries: (Reading & Issuer)[]; follow_up: (Issuer & {reason: string})[];
  leads: (Identity & { fact: string; reason: string; state: string })[];
};
export type Statement = {
  statement_id: string; agent: string; source: Source; available_on: string; risk_notes?: string[];
  locators: Record<string, string>; values: Record<string, number>; cycle_peak: boolean | null;
};
export type Assertion = { text: string; evidence_ids: string[] };
export type Calculation = {
  formula: string; currency: string; low: string; high: string; statement_sha256: Record<string, string>;
  bridge: Record<string, Record<string, string | string[] | number | Record<string, string> | null>>;
};
export type Thesis = {
  route: Method; research_id: string; parent_research_id: string | null; revision_note: string | null;
  author_agent: string; created_on: string; decision_as_of: string; expires_on: string;
  conclusion: 'SUPPORTED' | 'NOT_SUPPORTED' | 'INSUFFICIENT_EVIDENCE' | 'SUPERSEDED';
  moat_trend: 'WIDENING' | 'STABLE' | 'NARROWING' | 'UNCERTAIN' | 'WEAK'; reliability: 'ESTIMABLE' | 'SENSITIVE';
  argument: Record<string, Assertion>; business: Record<string, Assertion>; evidence: Source[]; statement_ids: string[];
  to_verify: string[]; knowledge_scope: string; calculation: Calculation | null;
  assumptions: Record<string, Record<string, number>> | null;
};
export type Revision = {
  report: Thesis; current: boolean; state: 'APPROVED' | 'DISPUTED' | 'NEEDS_WORK' | 'UNREVIEWED';
  reviews: {
    review_id: string; reviewer_agent: string; reviewed_on: string; verdict: 'APPROVE' | 'DISPUTED' | 'NEEDS_WORK';
    content_sha256: string; judgement: string; unresolved: string[]; checks: Record<string, {passed: boolean; note: string}>;
    recalculation: Calculation | null; checked_sources: Source[]; checked_amounts: Record<string, Record<string, number>>;
  }[];
};
export type Dossier = {
  as_of: string; reading: Reading | null; history: Revision[]; statements: Statement[];
  events: {event_id: string; ticker: string | null; detail: string; total_shares?: number; source: Source}[];
  securities: {
    ticker: string; total_shares: number | null; listing_shares: number | null; trading_status: 'TRADING' | 'SUSPENDED' | 'UNKNOWN';
    research_state: string; market_issues: string[]; routes: RoutePrice[]; paused: Pause[];
    factors: Record<Method, Graham | Buffett | Exclusion>;
  }[];
};
