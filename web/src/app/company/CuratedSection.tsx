import { AlertTriangle, BookMarked, Layers, ShieldAlert } from 'lucide-react';
import { amount, number, percent, tone } from '@/lib/format';
import type { CuratedCase } from '@/lib/types';

export function CuratedSection({ curated, activeTicker }: { curated: CuratedCase; activeTicker: string }) {
  return (
    <section className="sheet-panel panel col-span-full" aria-label="定性深度研究（人工假设）">
      <div className="sheet-heading">
        <h2>
          {curated.is_cautionary ? <AlertTriangle className="text-loss" /> : <BookMarked />}
          定性深度研究（人工假设 · {curated.formula}）
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <span className={`badge ${curated.is_cautionary ? 'bg-[#fde8e9] text-loss' : 'bg-[#fdf3dc] text-[#8b5b00]'}`}>
            {curated.is_cautionary ? '反面警示 · 未复核' : curated.short_category}
          </span>
          <span className="badge bg-canvas text-secondary">{curated.disclaimer}</span>
        </div>
      </div>

      <p className="mb-4 rounded-lg bg-canvas px-3.5 py-2.5 text-[13px] leading-relaxed text-secondary">
        <strong className="text-ink">分层提示（层 B · 人工假设案例）：</strong>
        本区块来自仓库内 10 年「毛估估」商业研究（{curated.category}），<strong>未经独立审阅 Agent 复核</strong>，
        与左侧的「数学初筛（层 A）」及下方的「已复核研究（层 C）」严格分离，不构成投资建议或目标价。
      </p>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-line p-4 text-sm leading-relaxed">
          <div>
            <p className="font-semibold text-ink">核心商业论点</p>
            <p className="mt-1 whitespace-pre-line text-secondary">{curated.business_thesis}</p>
          </div>
          {curated.fy2025_summary && (
            <div className="border-t border-line pt-3">
              <p className="font-semibold text-ink">最近财年事实摘要</p>
              <p className="mt-1 text-secondary">{curated.fy2025_summary}</p>
            </div>
          )}
          <div className="border-t border-line pt-3">
            <p className="flex items-center gap-1.5 font-semibold text-loss">
              <ShieldAlert size={15} />风险与反证要点
            </p>
            <p className="mt-1 text-secondary">{curated.risk_factors}</p>
          </div>
        </div>

        <div className="space-y-4">
          <div className="rounded-xl border border-line p-4 text-sm">
            <p className="mb-2 flex items-center gap-1.5 font-semibold text-ink">
              <Layers size={15} />关键假设与净现金口径核对
            </p>
            <dl className="assumption-grid mt-0">
              <div><dt>终局倍数（第 10 年）</dt><dd>{number(curated.terminal_pe, 1)}x PE</dd></div>
              <div><dt>账面货币资金</dt><dd>{amount(curated.reported_cash_only_cny, 'CNY')}</dd></div>
              <div><dt>核定真实净现金</dt><dd>{amount(curated.true_net_cash_cny, 'CNY')}</dd></div>
              <div><dt>预测分部数量</dt><dd>{curated.segments.length} 个分部</dd></div>
            </dl>
            <p className="mt-2.5 text-xs leading-relaxed text-muted">{curated.net_cash_note}</p>
            {curated.segments.length > 0 && (
              <ul className="mt-2.5 list-disc space-y-1 pl-4 text-xs text-secondary">
                {curated.segments.map((seg, idx) => (
                  <li key={idx}>{seg.name}（模式：{seg.mode}）</li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded-xl border border-line p-4 text-sm">
            <p className="mb-2 font-semibold text-ink">逐证券三档折现结果（按交易币种分列，严禁跨币种直接相加）</p>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[13px]">
                <thead>
                  <tr className="border-b border-line text-xs text-muted">
                    <th className="py-2 pr-3">证券</th>
                    <th className="py-2 pr-3">现价</th>
                    <th className="py-2 pr-3">1.50% 国债</th>
                    <th className="py-2 pr-3">5% 压力</th>
                    <th className="py-2">8% 压力</th>
                  </tr>
                </thead>
                <tbody>
                  {curated.valuations.map(v => {
                    const ccy = v.currency === 'CNY' ? '元' : v.currency === 'HKD' ? '港元' : v.currency;
                    const active = v.ticker === activeTicker;
                    return (
                      <tr key={v.ticker} className={`border-b border-line last:border-0 ${active ? 'bg-canvas/70 font-medium' : ''}`}>
                        <td className="py-2.5 pr-3 whitespace-nowrap">
                          {v.ticker}
                          <span className="ml-1 text-xs text-muted">{v.currency}</span>
                        </td>
                        <td className="py-2.5 pr-3 whitespace-nowrap">{number(v.price)} {ccy}</td>
                        <td className="py-2.5 pr-3 whitespace-nowrap">
                          <div>{number(v.cgb_1_5pct.intrinsic_value_per_share)} {ccy}</div>
                          <div className={`text-xs ${tone(v.cgb_1_5pct.margin_of_safety)}`}>
                            {percent(v.cgb_1_5pct.margin_of_safety, true)}
                          </div>
                        </td>
                        <td className="py-2.5 pr-3 whitespace-nowrap">
                          <div>{number(v.stress_5pct.intrinsic_value_per_share)} {ccy}</div>
                          <div className={`text-xs ${tone(v.stress_5pct.margin_of_safety)}`}>
                            {percent(v.stress_5pct.margin_of_safety, true)}
                          </div>
                        </td>
                        <td className="py-2.5 whitespace-nowrap">
                          <div>{number(v.stress_8pct.intrinsic_value_per_share)} {ccy}</div>
                          <div className={`text-xs ${tone(v.stress_8pct.margin_of_safety)}`}>
                            {percent(v.stress_8pct.margin_of_safety, true)}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
