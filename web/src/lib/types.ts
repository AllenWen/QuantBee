// Views of the two published JSON documents. Nullable measurements stay nullable.
export type Trend = 'IMPROVING' | 'STABLE' | 'DETERIORATING' | 'INSUFFICIENT_DATA';
export type Track = 'GIANT' | 'STONE' | 'OTHER';
export type Market = 'A_SHARE' | 'HK_CONNECT';
export type Research = 'UNRESEARCHED' | 'RESEARCHED' | 'OUTDATED';
export type Metric = number | null;

export interface Quote {
  ticker: string;
  name: string;
  market: Market;
  sector: string;
  track: Track;
  currency: string;
  is_financial_or_reit: boolean;
  price: Metric;
  price_date: string | null;
  market_cap: Metric;
  marginal_trend: Trend;
  discount_rate: Metric;
  conservative_dcf: Metric;
  base_dcf: Metric;
  margin_of_safety: Metric;
  valuation_status: 'OK' | 'INSUFFICIENT_DATA' | 'VALUATION_NOT_APPLICABLE';
  valuation_reason: string | null;
  research_status: Research;
  updated_at: string | null;
  filing_period: string | null;
  one_sentence_thesis: string;
  kill_switch: string;
}

export interface Entry extends Quote {
  trend_score: Metric;
  incremental_roic: Metric;
  gap_delta_pct_of_revenue: Metric;
  fy_year: Metric;
  screen_bucket: 'DEEP_VALUE' | 'MODEST' | 'NOT_CHEAP' | 'NOT_APPLICABLE' | 'INSUFFICIENT_DATA';
  screening_reason: string;
}

export interface MarketIndex {
  as_of: string | null;
  generated_at: string;
  thresholds: { deep_value: number };
  counts: {
    total: number;
    deep_value: number;
    by_market: Partial<Record<Market, number>>;
    by_trend: Partial<Record<Trend, number>>;
    by_research_status: Partial<Record<Research, number>>;
  };
  companies: Entry[];
}

export interface FiscalYear {
  year: number;
  revenue?: Metric;
  net_income?: Metric;
  ocf?: Metric;
  capex?: Metric;
  ebit?: Metric;
  working_capital?: Metric;
  invested_capital?: Metric;
}

type Comparison = { current?: Metric; previous?: Metric; delta?: Metric };
export interface Signals {
  current_period: string | null;
  previous_period: string | null;
  ocf_capex_gap?: (Comparison & { delta_pct_of_revenue?: Metric }) | null;
  working_capital_to_revenue?: Comparison | null;
  incremental_roic?: Metric;
  flags: Record<string, boolean>;
  summary: string;
}

interface Assumptions {
  formula: string;
  method: 'ocf_minus_capex' | 'epv_ebit' | 'n_a';
  owner_earnings?: Metric;
  ocf?: Metric;
  capex?: Metric;
  ebit?: Metric;
  tax_rate?: Metric;
  da?: Metric;
  maintenance_capex?: Metric;
  net_cash?: Metric;
  discount_rate?: Metric;
  base_growth_rate?: Metric;
  period?: string | null;
  fx_rate?: Metric;
  fx_date?: string | null;
  fx_source?: string | null;
}

interface Citation {
  title: string;
  url: string;
  doc_type: string;
  publisher?: string | null;
  period?: string | null;
  note?: string | null;
}

export interface Company extends Quote {
  exchange: string;
  financial_currency: string;
  shares_outstanding: Metric;
  financials: FiscalYear[];
  trend_signals: Signals;
  valuation_inputs: Assumptions;
  business_moat: string;
  forensic_check: string;
  citations: Citation[];
  data_quality: {
    sources: string[];
    gaps?: string[];
    warnings?: string[];
    synced_at?: string | null;
  };
}
