import { ChartNoAxesCombined, CircleAlert, FileCheck2, SlidersHorizontal } from 'lucide-react';
import { Money } from '@/components/Common';
import { amount, percent, reasonText, tone } from '@/lib/format';
import type { PublicIssuer, ResearchValuation, ScreenValuation, SecurityValuation } from '@/lib/types';

// 初筛与研究估值分开展示：屏幕估值是程序计算，研究估值冻结自已复核的研究文件。
export function ValuationSections({ security, issuer }: {
  security: SecurityValuation | undefined;
  issuer: PublicIssuer;
}) {
  const screen = security?.screen ?? null;
  const research = security?.research ?? null;
  return (
    <>
      {screen && <ScreenValuationPanel screen={screen} security={security!} issuer={issuer} />}
      <ResearchValuationPanel research={research} security={security} />
    </>
  );
}

function ScreenValuationPanel({ screen, security, issuer }: {
  screen: ScreenValuation; security: SecurityValuation; issuer: PublicIssuer;
}) {
  const discount = screen.margin_of_safety;
  const convert = !!security.fx && security.fx.from_currency === issuer.financial_currency;
  const equity = (formula: string) => convert ? `(${formula}) × 汇率` : formula;
  const valMarketCap = screen.valuation_market_cap ?? security.market_cap;
  const rows = [
    { label: screen.total_shares ? '总股本对应市值' : '当前市值', value: valMarketCap, fill: 'bg-[#8996aa]' },
    { label: '保守估值', value: screen.conservative_dcf, fill: 'bg-gold' },
    { label: '基准估值', value: screen.base_dcf, fill: 'bg-[#33435c]' },
  ];
  const max = Math.max(0, ...rows.map(row => row.value ?? 0));
  return (
    <section className="sheet-panel panel">
      <div className="sheet-heading">
        <h2><ChartNoAxesCombined />层 A · 估值桥接（数学初筛）</h2>
        {screen.status !== 'OK' ? (
          <b className="text-sm text-secondary">{screen.reason ? reasonText(screen.reason, 0) : '估值不适用'}</b>
        ) : (
          <span className="flex items-center gap-2 text-[13px] text-muted">
            初筛折价率 <strong className={`text-xl ${tone(discount)}`}>{percent(discount, true)}</strong>
          </span>
        )}
      </div>
      {screen.status !== 'OK' && !screen.reason && (
        <p className="flex items-center gap-2 rounded-lg bg-canvas p-3 text-sm text-secondary">
          <CircleAlert size={16} />缺少必要数据，不作估值。
        </p>
      )}
      {(screen.reason === 'WORKING_CAPITAL_DISTORTED' || screen.reason === 'CASHFLOW_PROFIT_DIVERGENCE') && (
        <div className="space-y-2 rounded-lg bg-canvas p-3 text-sm text-secondary">
          <p className="flex items-center gap-2 font-medium text-ink">
            <CircleAlert size={16} />
            {screen.reason === 'CASHFLOW_PROFIT_DIVERGENCE'
              ? '现金流与扣非利润严重背离防护触发，未输出初筛估值与安全边际。'
              : '营运资金变动/占款畸变防护触发，未输出初筛估值与安全边际。'}
          </p>
          <p className="text-xs text-muted">
            原始 OCF−CapEx：{amount(screen.raw_owner_earnings, issuer.financial_currency ?? security.currency)} ·
            营运资金变动 ΔWC：{amount(screen.wc_delta, issuer.financial_currency ?? security.currency)} ·
            归一化所有者收益：{amount(screen.normalized_owner_earnings, issuer.financial_currency ?? security.currency)}
          </p>
        </div>
      )}
      {screen.status === 'OK' && (
        <>
          <dl className="value-bars">
            {rows.map(row => (
              <div key={row.label}>
                <dt>{row.label}</dt>
                <dd className="bar-track" aria-hidden="true">
                  {row.value != null && row.value > 0 && <span className={row.fill} style={{ width: `${row.value / max * 100}%` }} />}
                </dd>
                <dd className="text-right font-semibold"><Money value={row.value} currency={security.currency} /></dd>
              </div>
            ))}
          </dl>
          <div className="bridge-note">
            <p>保守估值（零增长）= {equity('所有者收益 ÷ r + 净现金调整')}</p>
            <p>基准估值 = {equity('所有者收益 × (1 + g) ÷ (r − g) + 净现金调整')}</p>
            <p>初筛折价率 = 1 − (现价 × 发行主体总股本) ÷ 保守估值</p>
            {screen.intrinsic_value_per_share != null && (
              <p>保守每股内在价值：{amount(screen.intrinsic_value_per_share, security.currency)}</p>
            )}
          </div>
          <Assumptions screen={screen} security={security} issuer={issuer} />
        </>
      )}
    </section>
  );
}

function Assumptions({ screen, security, issuer }: {
  screen: ScreenValuation; security: SecurityValuation; issuer: PublicIssuer;
}) {
  const methods: Record<string, string> = {
    ocf_minus_capex: '所有者收益 = 经营现金流 − 全部资本开支',
    epv_ebit: '所有者收益 = 正常化 EBIT × (1 − 税率) + 折旧摊销 − 维持性资本开支',
  };
  const fx = security.fx;
  return (
    <div className="mt-5 border-t border-line pt-4">
      <div className="sheet-heading">
        <h2><SlidersHorizontal />初筛假设</h2>
        <span className="text-xs text-muted">{[screen.period, screen.method, screen.formula ?? 'qb-dcf-v1'].filter(Boolean).join(' · ')}</span>
      </div>
      {screen.method && <p className="assumption-method">{methods[screen.method] || screen.method}</p>}
      <dl className="assumption-grid">
        <div><dt>所有者收益</dt><dd>{amount(screen.owner_earnings, issuer.financial_currency ?? security.currency)}</dd></div>
        <div><dt>净现金调整</dt><dd>{amount(screen.net_cash, issuer.financial_currency ?? security.currency)}</dd></div>
        <div><dt>折现率 r</dt><dd>{percent(screen.discount_rate)}</dd></div>
        <div><dt>基准增长率 g</dt><dd>{percent(screen.base_growth_rate)}</dd></div>
      </dl>
      <p className="mt-3 text-xs leading-relaxed text-muted">
        {issuer.financial_currency && issuer.financial_currency !== security.currency ? (
          fx && fx.fx_rate > 0 ? (
            <>折算汇率：1 {fx.from_currency} = {fx.fx_rate} {security.currency}
              {[' ', fx.fx_date, fx.fx_source].filter(Boolean).join(' · ') && ` · ${[fx.fx_date, fx.fx_source].filter(Boolean).join(' · ')}`}
            </>
          ) : <>缺少 {issuer.financial_currency} → {security.currency} 可用汇率，不能比较异币种金额。</>
        ) : <>财报与交易币种一致，均为 {security.currency}。估值数字来自初筛，不是研究结论。</>}
      </p>
    </div>
  );
}

function ResearchValuationPanel({ research, security }: {
  research: ResearchValuation | null; security: SecurityValuation | undefined;
}) {
  return (
    <section className="sheet-panel panel">
      <div className="sheet-heading">
        <h2><FileCheck2 />层 C · 已复核研究估值</h2>
        {research && <span className="text-xs text-muted">冻结自研究文件 {research.research_id}</span>}
      </div>
      {!research ? (
        <p className="text-sm leading-relaxed text-muted">
          尚无通过独立复核的估值研究。上方的估值桥接是数学初筛，不代表任何研究者对该公司价值的判断。
        </p>
      ) : research.status !== 'OK' ? (
        <p className="flex items-center gap-2 rounded-lg bg-canvas p-3 text-sm text-secondary">
          <CircleAlert size={16} />
          <span>{research.reason || '该研究的估值结论不适用于当前证券价格比较。'}</span>
        </p>
      ) : (
        <>
          <dl className="value-bars">
            <div>
              <dt>研究折价率（按当前价格重算）</dt>
              <dd className="bar-track" aria-hidden="true" />
              <dd className={`text-right text-lg font-semibold ${tone(research.margin_of_safety)}`}>
                {percent(research.margin_of_safety, true)}
              </dd>
            </div>
          </dl>
          <dl className="assumption-grid mt-4">
            <div><dt>判断基准日</dt><dd>{research.decision_as_of}</dd></div>
            {research.formula === 'qb-build-v1' ? (
              <>
                <div><dt>估值公式</dt><dd>qb-build-v1（分部/存量预测）</dd></div>
                <div><dt>预测期 FCF 现值</dt><dd>{amount(research.pv_cash_flows, research.currency)}</dd></div>
                <div><dt>终局价值现值</dt><dd>{amount(research.pv_terminal_value, research.currency)}</dd></div>
                <div><dt>净现金调整</dt><dd>{amount(research.net_cash, research.currency)}</dd></div>
              </>
            ) : (
              <div><dt>所有者收益</dt><dd>{amount(research.owner_earnings, research.financial_currency)}</dd></div>
            )}
            <div><dt>保守估值（财报币种）</dt><dd>{amount(research.conservative_dcf, research.financial_currency)}</dd></div>
            <div><dt>基准估值（财报币种）</dt><dd>{amount(research.base_dcf, research.financial_currency)}</dd></div>
            {research.intrinsic_value_per_share != null && (
              <div><dt>保守每股内在价值</dt><dd>{amount(research.intrinsic_value_per_share, research.currency)}</dd></div>
            )}
          </dl>
          {research.fx && research.fx.fx_rate > 0 && (
            <p className="mt-3 text-xs leading-relaxed text-muted">
              折算汇率：1 {research.fx.from_currency} = {research.fx.fx_rate} {research.currency} · {research.fx.fx_date} · {research.fx.fx_source}
            </p>
          )}
          <p className="mt-3 text-xs leading-relaxed text-muted">
            研究文件中的估值数字一经复核即冻结；本页仅按最新价格重新计算折价率。此数字不构成投资建议。
          </p>
        </>
      )}
    </section>
  );
}
