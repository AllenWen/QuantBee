// Views of the published JSON documents (engine.publish output, schema 3.0).
// Nullable measurements stay nullable. 初筛（SCREEN）与研究结论（RESEARCH）分开建模，
// 两者不合成任何综合分。
export type Trend = 'IMPROVING' | 'STABLE' | 'DETERIORATING' | 'INSUFFICIENT_DATA' | 'NOT_EVALUATED';
export type Track = 'GIANT' | 'STONE' | 'OTHER';
export type Market = 'A_SHARE' | 'HK_CONNECT';
export type Research = 'UNRESEARCHED' | 'RESEARCHED' | 'DISPUTED';
export type Excellence =
  | 'CANDIDATE' | 'EVIDENCE_SUPPORTED' | 'DISPUTED' | 'FALSIFIED'
  | 'OUTDATED' | 'INSUFFICIENT_DATA' | 'NOT_APPLICABLE' | 'NOT_TRACKED';
export type ValuationStatus = 'OK' | 'INSUFFICIENT_DATA' | 'VALUATION_NOT_APPLICABLE' | 'SKIPPED_QUALITY_GATE';
export type Metric = number | null;

export interface QualityGate {
  method: 'qb-quality-gate-v1' | 'qb-quality-gate-v2' | 'qb-quality-gate-v3';
  status: 'PASS' | 'FAIL' | 'INSUFFICIENT_DATA';
  passed: boolean;
  skipped: boolean;
  flags?: string[];
  window_years: number;
  periods: string[];
  metrics: Record<string, number | string | boolean | null>;
  reasons: { code: string; category: string; detail: string; value?: Metric; threshold?: Metric }[];
  gaps: string[];
  summary: string;
}

/** 索引里的证券行：价格与初筛估值按证券分别计算，不同币种不合并。 */
export interface Quote {
  ticker: string;
  exchange: string;
  market: Market;
  currency: string;
  price: Metric;
  price_date: string | null;
  market_cap: Metric;
  valuation_status: ValuationStatus;
  valuation_reason: string | null;
  conservative_dcf: Metric;
  base_dcf: Metric;
  margin_of_safety: Metric;
  discount_rate: Metric;
  /** SCREEN = 数学初筛（qb-dcf-v1），不是研究结论。 */
  valuation_basis: 'SCREEN';
  /** 已通过独立复核的研究估值相对当前价格的折价；无已复核研究时为 null。 */
  research_margin_of_safety: Metric;
  screen_bucket: 'DEEP_VALUE' | 'MODEST' | 'NOT_CHEAP' | 'NOT_APPLICABLE' | 'INSUFFICIENT_DATA' | 'SKIPPED_QUALITY_GATE';
  screening_reason: string;
  quality_reason: string | null;
}

export interface CuratedTier {
  discount_rate: number | null;
  conservative_dcf: number | null;
  intrinsic_value_per_share: number | null;
  margin_of_safety: number | null;
  pv_cash_flows?: number | null;
  pv_terminal_value?: number | null;
  net_cash?: number | null;
  equity_value?: number | null;
}

export interface CuratedSecuritySummary {
  ticker: string;
  currency: string;
  price: Metric;
  cgb_1_5pct: CuratedTier;
  stress_5pct: CuratedTier;
  stress_8pct: CuratedTier;
}

export interface CuratedIndexSummary {
  disclaimer: string;
  formula: 'qb-build-v1';
  category: string;
  short_category: string;
  is_cautionary: boolean;
  terminal_pe: number;
  true_net_cash_cny: Metric;
  reported_cash_only_cny: Metric;
  net_cash_note: string;
  fy2025_summary: string;
  business_thesis: string;
  risk_factors: string;
  securities: CuratedSecuritySummary[];
}

export interface CuratedSecurityValuation extends CuratedSecuritySummary {
  market: string;
  total_shares: Metric;
  fx_rate: Metric;
}

export interface CuratedCase extends Omit<CuratedIndexSummary, 'securities'> {
  segments: { name: string; mode: string; fcf_conversion: number | number[] | Record<string, number> | null }[];
  valuations: CuratedSecurityValuation[];
}

export type MoatStatus = 'CREDIBLE' | 'CONTESTED' | 'WEAK' | 'INSUFFICIENT_EVIDENCE' | 'UNRESEARCHED';
export type MoatTrend = 'WIDENING' | 'STABLE' | 'NARROWING' | 'UNCERTAIN';
export type ValuationVerdict =
  | 'ATTRACTIVE_MARGIN' | 'FAIR_TIGHT' | 'WATCH_EXPENSIVE'
  | 'UNRELIABLE' | 'MOAT_UNCLEAR' | 'UNRESEARCHED';

export interface MoatJudgement {
  status: MoatStatus;
  moat_trend: MoatTrend | null;
  research_id: string | null;
  decision_as_of: string | null;
  summary: string;
  why_customers_pay?: string | null;
  mechanism_framework?: string | null;
  competing_explanation?: string | null;
  buffett_cash_test?: string | null;
  counter_evidence: string;
}

export interface ScenarioBand {
  equity_value_low: Metric;
  equity_value_high: Metric;
  owner_earnings: Metric;
  conditions: string;
}

export interface ValuationSecurityJudgement {
  ticker: string;
  exchange: string;
  market: string;
  currency: string;
  price: Metric;
  price_date: string | null;
  total_shares?: Metric;
  valuation_market_cap?: Metric;
  fx_rate?: Metric;
  fx_date?: string | null;
  weak_per_share?: [number, number] | null;
  normal_per_share?: [number, number] | null;
  strong_per_share?: [number, number] | null;
  implied_owner_earnings_yield?: Metric;
  verdict: ValuationVerdict;
  implied_expectation_note: string;
}

export interface ValuationJudgement {
  status: 'RELIABLE' | 'WIDE_RANGE' | 'UNRELIABLE' | 'INSUFFICIENT_EVIDENCE' | 'UNRESEARCHED';
  research_id: string | null;
  decision_as_of: string | null;
  period?: string | null;
  financial_currency?: string | null;
  summary: string;
  error_tolerance_note?: string | null;
  key_drivers?: { name: string; link_to_moat: string; sensitivity: string }[];
  weak_case?: ScenarioBand | null;
  normal_case?: ScenarioBand | null;
  strong_case?: ScenarioBand | null;
  securities: ValuationSecurityJudgement[];
}

/** 索引里的发行主体条目：同一公司多个上市地点只出现一次。 */
export interface IssuerEntry {
  issuer_id: string;
  name: string;
  name_en: string | null;
  sector: string;
  track: Track;
  is_financial_or_reit: boolean;
  quality_gate: QualityGate;
  marginal_trend: Trend;
  trend_score: Metric;
  research_status: Research;
  excellence_status: Excellence;
  /** 存在未解决实质分歧的公司为 false，已从主要推荐列表移除。 */
  recommendable: boolean;
  kill_switch: string;
  one_sentence_thesis: string;
  excellence_support: string | null;
  excellence_counter: string | null;
  excellence_research_id: string | null;
  scan_status?: ScanStatus | null;
  latest_gross_margin?: Metric;
  moat_status?: MoatStatus | null;
  valuation_verdict?: ValuationVerdict | null;
  curated?: CuratedIndexSummary | null;
  securities: Quote[];
}

export interface MarketIndex {
  schema_version: string;
  generated_at: string | null;
  as_of: string | null;
  coverage: string;
  research_deadline: string | null;
  thresholds: { deep_value: number };
  counts: {
    issuers: number;
    securities: number;
    recommended?: number;
    deep_value_securities?: number;
    curated_cases?: number;
    curated_cautionary?: number;
    open_tasks?: number;
    completed_tasks?: number;
    by_market?: Partial<Record<Market, number>>;
    by_trend?: Partial<Record<Trend, number>>;
    by_research_status?: Partial<Record<Research, number>>;
    by_excellence_status?: Partial<Record<Excellence, number>>;
    quality_pass?: number;
    quality_failed?: number;
    quality_insufficient_data?: number;
    quality_skip_reasons?: Record<string, number>;
    quality_primary_skip_reasons?: Record<string, number>;
    good_business_deep_value_securities?: number;
    improving_deep_value_securities?: number;
    stable_deep_value_securities?: number;
  };
  companies: IssuerEntry[];
  rejected: { path: string; reason: string }[];
}

/** 拍平后的列表行：发行主体字段 + 该证券的行情与初筛估值。 */
export type Entry = Quote & Omit<IssuerEntry, 'securities'>;

export interface FiscalYear {
  year: number;
  period_end: string;
  available_on: string;
  revenue?: Metric;
  net_income?: Metric;
  deduct_net_income?: Metric;
  ocf?: Metric;
  capex?: Metric;
  ebit?: Metric;
  da?: Metric;
  net_cash?: Metric;
  buyback?: Metric;
  dividends_paid?: Metric;
  gross_margin?: Metric;
  net_margin?: Metric;
  roic?: Metric;
  roe?: Metric;
  [key: string]: Metric | string | number | undefined;
}

type Comparison = { current?: Metric; previous?: Metric; delta?: Metric };
export interface Signals {
  method: string;
  current_period: string | null;
  previous_period: string | null;
  ocf_capex_gap?: (Comparison & { delta_pct_of_revenue?: Metric }) | null;
  working_capital_to_revenue?: Comparison | null;
  incremental_roic?: Metric;
  flags: Record<string, boolean>;
  summary: string;
  [key: string]: unknown;
}

export interface Fx {
  from_currency: string;
  fx_rate: number;
  fx_date: string;
  fx_source: string;
}

/** 数学初筛（程序计算，无研究介入）。 */
export interface ScreenValuation {
  basis: 'SCREEN';
  formula?: string;
  status: ValuationStatus;
  reason: string | null;
  method: string;
  period: string | null;
  owner_earnings: Metric;
  raw_owner_earnings?: Metric;
  normalized_owner_earnings?: Metric;
  profit_capped_owner_earnings?: Metric;
  profit_anchor?: Metric;
  profit_cap_applied?: boolean;
  wc_delta?: Metric;
  normalization_basis?: string;
  wc_distortion?: {
    distorted: boolean;
    reason: string | null;
    ocf_to_net_income: Metric;
    wc_delta_to_ocf: Metric;
  };
  net_cash: Metric;
  discount_rate: Metric;
  base_growth_rate: Metric;
  conservative_dcf: Metric;
  base_dcf: Metric;
  margin_of_safety: Metric;
  total_shares?: Metric;
  intrinsic_value_per_share?: Metric;
  valuation_market_cap?: Metric;
  quality_gate_status?: QualityGate['status'];
  quality_summary?: string;
}

export interface BuildYearRow {
  year_index: number;
  year: number | null;
  revenue: number;
  net_profit: number;
  fcf: number;
  pv_fcf: number;
  segments?: Record<string, { revenue: number; net_profit: number; fcf: number }>;
}

/** 已复核研究估值：数字冻结自研究文件，折价按当前价格重算。 */
export interface ResearchValuation {
  research_id: string;
  decision_as_of: string;
  formula?: string;
  method: string | null;
  period: string | null;
  currency: string;
  financial_currency: string;
  fx: Fx | null;
  owner_earnings: Metric;
  conservative_dcf: Metric;
  base_dcf: Metric;
  margin_of_safety: Metric;
  total_shares?: Metric;
  intrinsic_value_per_share?: Metric;
  valuation_market_cap?: Metric;
  terminal_value?: Metric;
  pv_cash_flows?: Metric;
  pv_terminal_value?: Metric;
  net_cash?: Metric;
  yearly_schedule?: BuildYearRow[];
  status: ValuationStatus;
  reason: string | null;
  net_cash_policy: string | null;
}

export interface SecurityValuation {
  ticker: string;
  exchange: string;
  market: Market;
  currency: string;
  price: Metric;
  price_date: string | null;
  price_source: string | null;
  shares_outstanding: Metric;
  market_cap: Metric;
  fx: Fx | null;
  screen: ScreenValuation | null;
  research: ResearchValuation | null;
}

export type ClaimTopic =
  | 'OPERATING_QUALITY' | 'PER_SHARE_VALUE' | 'ADAPTATION' | 'CAPITAL_GOVERNANCE' | 'GENERAL';
export type ClaimKind = 'HISTORICAL_FACT' | 'CURRENT_JUDGEMENT' | 'FUTURE_ASSUMPTION';
export type ClaimStance = 'SUPPORT' | 'OPPOSE';

export interface Claim {
  claim_id: string;
  topic?: ClaimTopic;
  kind: ClaimKind;
  stance?: ClaimStance;
  statement: string;
  evidence_ids: string[];
  period?: string | null;
}

export type ConclusionStatus =
  | 'SUPPORTED' | 'NOT_SUPPORTED' | 'INSUFFICIENT_EVIDENCE' | 'NOT_APPLICABLE' | 'SUPERSEDED';
export interface Conclusion {
  status: ConclusionStatus;
  text: string;
}

export type Verdict = 'APPROVE' | 'NEEDS_WORK' | 'DISPUTED';

export interface ReviewSummary {
  review_id: string;
  reviewer_agent: string;
  reviewed_on: string;
  verdict: Verdict;
  judgement: string;
  unresolved: { topic: string; note: string }[];
}

export type Lens = 'DURABILITY' | 'VALUATION' | 'BOTH';

export interface EvidenceItem {
  id: string;
  doc_type: string;
  title: string;
  publisher: string;
  url: string;
  sha256: string;
  disclosed_on: string;
  period?: string | null;
  locator: string;
  note: string;
  currency: string;
  unit: string;
  values: Record<string, number>;
}

export interface KnowledgeScope {
  saw_price: boolean | null;
  saw_prior_research: boolean | null;
  saw_other_agents: boolean | null;
  statement: string;
}

/** 公开档案里的一份研究（完整内容 + 它的全部有效复核）。 */
export interface Assessment {
  research_id: string;
  task_id: string;
  parent_research_id: string | null;
  author_agent: string;
  created_on: string;
  decision_as_of: string;
  research_lens: Lens;
  question: string;
  conclusions: { DURABILITY: Conclusion | null; VALUATION: Conclusion | null };
  claims: Claim[];
  counter_evidence: { statement: string; evidence_ids: string[] } | null;
  falsification_conditions: { condition: string; next_check: string }[];
  knowledge_scope: KnowledgeScope;
  calculation: {
    formula: string; currency: string; unit: string;
    owner_earnings: Metric; conservative_dcf: Metric; base_dcf: Metric;
    yearly_schedule?: BuildYearRow[];
    terminal_value?: Metric;
    pv_cash_flows?: Metric;
    pv_terminal_value?: Metric;
    net_cash?: Metric;
    total_shares?: Metric;
    per_share_value?: Metric;
  } | null;
  evidence: EvidenceItem[];
  reviews: ReviewSummary[];
  review_state: 'UNREVIEWED' | 'NEEDS_WORK' | 'APPROVED' | 'DISPUTED';
}

/** data/public/companies/{issuer_id}.json：发行主体完整公开档案。 */
export interface PublicIssuer {
  dossier: import('./desk').Dossier;
  schema_version: string;
  generated_at: string | null;
  issuer_id: string;
  name: string;
  name_en: string | null;
  sector: string;
  is_financial_or_reit: boolean;
  quality_gate: QualityGate;
  financial_currency: string | null;
  marginal_trend: Trend;
  trend_signals: Signals;
  financials: FiscalYear[];
  data_quality: { sources: string[]; warnings?: string[]; gaps?: string[]; synced_at: string | null };
  research_status: Research;
  disputed: { active: boolean; reason: string | null };
  excellence: { status: Excellence; research_id: string | null; as_of: string | null; reason?: string | null };
  excellence_support: { research_id: string | null; statement: string | null } | null;
  excellence_counter: { research_id: string | null; statement: string | null } | null;
  assessments: Assessment[];
  valuations: SecurityValuation[];
  securities: { ticker: string; exchange: string; market: Market; currency: string; track: Track }[];
  kill_switch: string;
  one_sentence_thesis: string;
  curated?: CuratedCase | null;
  latest_scan?: LatestScan | null;
  moat_judgement?: MoatJudgement | null;
  valuation_judgement?: ValuationJudgement | null;
}

export type ScanStatus = 'SKIP' | 'INSUFFICIENT_DATA' | 'TO_DEEP_DIVE' | 'PENDING_REVIEW' | 'REVIEWED';

export interface ScanEvidenceRef {
  title: string;
  url?: string | null;
  locator: string;
  disclosed_on: string;
  note?: string;
}

export interface LatestScan {
  round_id: string;
  agent: string;
  scanned_on: string;
  status: ScanStatus;
  summary: string;
  why_overlooked?: string | null;
  how_it_makes_money?: string | null;
  biggest_risk?: string | null;
  linked_task_id?: string | null;
  linked_research_id?: string | null;
  evidence_refs: ScanEvidenceRef[];
}

export interface PublishedScanRecord extends LatestScan {
  issuer_id: string;
  name: string;
  primary_ticker: string | null;
  sector: string;
  research_status: Research;
}

export interface ScanRoundSummary {
  round_id: string;
  agent: string;
  scanned_on: string;
  range_start: string;
  range_end: string;
  next_issuer_id: string | null;
  count: number;
  discoveries_count: number;
  notes: string;
}

export interface PublicScans {
  schema_version: string;
  generated_at: string | null;
  order: 'issuer_id_asc';
  total_issuers: number;
  scanned_count: number;
  counts_by_status: Record<string, number>;
  checkpoint: {
    last_round_id: string | null;
    last_scanned_on: string | null;
    last_issuer_id: string | null;
    next_issuer_id: string | null;
    progress_pct: number;
  };
  rounds: ScanRoundSummary[];
  discoveries: PublishedScanRecord[];
  records: PublishedScanRecord[];
}

/** data/companies/{ticker}.json：兼容的按证券轻量指针。 */
export interface SecurityPointer {
  schema_version: string;
  generated_at: string | null;
  issuer_id: string;
  issuer_name: string;
  ticker: string;
  exchange: string;
  market: Market;
  currency: string;
  track: Track;
  is_financial_or_reit: boolean;
  quality_gate: QualityGate;
  marginal_trend: Trend;
  price: Metric;
  price_date: string | null;
  price_source: string | null;
  shares_outstanding: Metric;
  market_cap: Metric;
  valuation_status: ValuationStatus;
  valuation_reason: string | null;
  conservative_dcf: Metric;
  base_dcf: Metric;
  margin_of_safety: Metric;
  valuation_basis: 'SCREEN';
  research_margin_of_safety: Metric;
  research_status: Research;
  excellence_status: Excellence;
  public_profile: string;
}

export interface CompanyData {
  pointer: SecurityPointer;
  issuer: PublicIssuer;
}

export interface PublicTask {
  task_id: string;
  issuer_id: string;
  issuer_name: string;
  question: string;
  research_lens: Lens;
  decision_as_of: string;
  status: 'OPEN' | 'COMPLETED';
  created_on: string;
  reports_submitted: number;
  reports_approved: number;
}

export interface TasksFile {
  schema_version: string;
  generated_at: string | null;
  tasks: PublicTask[];
}
