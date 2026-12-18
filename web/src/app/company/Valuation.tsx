import { ChartNoAxesCombined, CircleAlert, SlidersHorizontal } from 'lucide-react';
import { Money } from '@/components/Common';
import { amount, margin, notApplicable, percent, tone, valuationIssue } from '@/lib/format';
import type { Company } from '@/lib/types';

export function Valuation({ company: c }: { company: Company }) {
  const discount = margin(c);
  const issue = valuationIssue(c);
  const excluded = notApplicable(c);
  const convert = c.financial_currency !== c.currency;
  const equity = (formula: string) => convert ? `(${formula}) × 汇率` : formula;
  const rows = [
    { label: '当前市值', value: c.market_cap, fill: 'bg-[#8996aa]' },
    { label: '保守估值', value: c.conservative_dcf, fill: 'bg-gold' },
    { label: '基准估值', value: c.base_dcf, fill: 'bg-[#33435c]' },
  ];
  // Normalize bar lengths only. Displayed amounts and margin come from math_dcf.
  const max = Math.max(0, ...rows.map(row => row.value ?? 0));
  return (
    <>
      <section className={`sheet-panel panel ${excluded ? 'col-span-full' : ''}`}>
        <div className="sheet-heading">
          <h2><ChartNoAxesCombined />估值桥接</h2>
          {excluded ? <b className="text-sm text-secondary">估值不适用</b> : (
            <span className="flex items-center gap-2 text-[13px] text-muted">
              安全边际 <strong className={`text-xl ${tone(discount)}`}>{percent(discount, true)}</strong>
            </span>
          )}
        </div>
        {issue && (
          <p className="flex items-center gap-2 rounded-lg bg-canvas p-3 text-sm text-secondary">
            <CircleAlert size={16} />{issue}
          </p>
        )}
        {!excluded && (
          <>
            <dl className="value-bars">
              {rows.map(row => (
                <div key={row.label}>
                  <dt>{row.label}</dt>
                  <dd className="bar-track" aria-hidden="true">
                    {row.value != null && row.value > 0 && <span className={row.fill} style={{ width: `${row.value / max * 100}%` }} />}
                  </dd>
                  <dd className="text-right font-semibold"><Money value={row.value} currency={c.currency} /></dd>
                </div>
              ))}
            </dl>
            <div className="bridge-note">
              <p>保守估值（零增长）= {equity('所有者收益 ÷ r + 净现金调整')}</p>
              <p>基准估值 = {equity('所有者收益 × (1 + g) ÷ (r − g) + 净现金调整')}</p>
              <p>安全边际 = 1 − 当前市值 ÷ 保守估值</p>
            </div>
          </>
        )}
      </section>
      {!excluded && <Assumptions company={c} />}
    </>
  );
}

function Assumptions({ company: c }: { company: Company }) {
  const a = c.valuation_inputs;
  const amounts = (value?: number | null) => amount(value, c.financial_currency);
  const ebit = a.method === 'epv_ebit';
  const sources = ebit ? [
    ['正常化 EBIT', amounts(a.ebit)], ['税率', percent(a.tax_rate)],
    ['折旧与摊销', amounts(a.da)], ['维持性资本开支', amounts(a.maintenance_capex)],
  ] : [
    ['经营现金流', amounts(a.ocf)], ['全部资本开支', amounts(a.capex)],
  ];
  const fields = [
    ...sources, ['所有者收益', amounts(a.owner_earnings)], ['净现金调整', amounts(a.net_cash)],
    ['折现率 r', percent(c.discount_rate)], ['基准增长率 g', percent(a.base_growth_rate)],
  ];
  return (
    <section className="sheet-panel panel">
      <div className="sheet-heading">
        <h2><SlidersHorizontal />估值假设</h2>
        <span className="text-xs text-muted">{[a.period, a.formula].filter(Boolean).join(' · ')}</span>
      </div>
      <p className="assumption-method">所有者收益 = {ebit ? 'EBIT × (1 − 税率) + 折旧摊销 − 维持性资本开支' : '经营现金流 − 全部资本开支'}</p>
      <dl className="assumption-grid">
        {fields.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
      </dl>
      <p className="mt-3 text-xs leading-relaxed text-muted">
        {c.financial_currency !== c.currency ? (
          a.fx_rate != null && a.fx_rate > 0 ? (
            <>折算汇率：1 {c.financial_currency} = {a.fx_rate} {c.currency}
              {[a.fx_date, a.fx_source].filter(Boolean).map((info, i) => <span key={i}> · {info}</span>)}
            </>
          ) : <>缺少 {c.financial_currency} → {c.currency} 可用汇率，不能比较异币种金额。</>
        ) : <>财报与交易币种一致，均为 {c.currency}。</>}
      </p>
    </section>
  );
}
