import { CalendarDays } from 'lucide-react';
import type { Company } from '@/lib/types';
import { amount, percent } from '@/lib/format';

// These labels reflect the engine's flags. Do not infer trend from rounded numbers.
const signals: Record<string, string> = {
  gap_improving: '剪刀差扩大', gap_worsening: '剪刀差收窄', fcf_turned_negative: '自由现金流转负',
  wc_improving: '营运资本占用下降', wc_deteriorating: '营运资本占用上升',
  roic_strong: '增量回报不低于折现率', roic_weak: '增量回报低于折现率',
};

export function TrendMetrics({ company: c }: { company: Company }) {
  const t = c.trend_signals;
  const gap = t.ocf_capex_gap;
  const wc = t.working_capital_to_revenue;
  const flags = Object.keys(signals).filter(key => t.flags[key]);
  if (c.marginal_trend === 'INSUFFICIENT_DATA') {
    return <p className="py-5 text-sm leading-relaxed text-muted">{t.summary || '缺少可比财年数据。'}</p>;
  }
  const rows = [
    { label: '自由现金流剪刀差', hint: 'OCF − CapEx',
      value: amount(gap?.current, c.financial_currency), previous: `上期 ${amount(gap?.previous, c.financial_currency)}`,
      reference: percent(gap?.delta_pct_of_revenue, true), context: '变化额 / 当期收入',
      good: t.flags.gap_improving, bad: t.flags.gap_worsening || t.flags.fcf_turned_negative },
    { label: '营运资本占用率', hint: '占营业收入比重',
      value: percent(wc?.current), previous: `上期 ${percent(wc?.previous)}`,
      reference: percent(wc?.delta, true, ' pp'), context: '占用率变化',
      good: t.flags.wc_improving, bad: t.flags.wc_deteriorating },
    { label: '增量 ROIC', hint: '新增投入资本回报率',
      value: percent(t.incremental_roic), previous: t.incremental_roic == null ? '暂无可比数据' : '当期增量回报',
      reference: percent(c.discount_rate), context: '折现率' },
  ];
  return (
    <div className="trend-metrics">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-canvas px-3 py-2 text-xs text-muted">
        <span className="inline-flex items-center gap-2"><CalendarDays size={14} />{t.previous_period ?? '—'} → {t.current_period ?? '—'}</span>
        <span>财报币种 {c.financial_currency}</span>
      </div>
      <dl className="divide-y divide-line">
        {rows.map(row => (
          <div key={row.label} className="grid grid-cols-[1.1fr_1.1fr_1fr] items-center gap-1 py-4 text-[13px] font-medium sm:text-sm">
            <dt>{row.label}<span className="metric-note">{row.hint}</span></dt>
            <dd className="text-right font-semibold">{row.value}<span className="metric-note">{row.previous}</span></dd>
            <dd className={`text-right font-semibold ${row.bad ? 'text-loss' : row.good ? 'text-gain' : ''}`}>
              {row.reference}<span className="metric-note">{row.context}</span>
            </dd>
          </div>
        ))}
      </dl>
      {flags.length > 0 && (
        <div className="flex flex-wrap gap-2 border-t border-line pt-4">
          {flags.map(key => <span key={key} className="rounded-md bg-canvas px-2 py-1 text-xs text-secondary">{signals[key]}</span>)}
        </div>
      )}
    </div>
  );
}
