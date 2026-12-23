'use client';

import { useMemo, useState } from 'react';
import Link from 'next/link';
import { AlertTriangle, ArrowRight, BookMarked, Layers, ShieldAlert } from 'lucide-react';
import { LoadError, Loading, Mark, PageHeading } from '@/components/Common';
import { useIndex } from '@/lib/data';
import { amount, companyUrl, number, percent, tone } from '@/lib/format';
import type { IssuerEntry, MarketIndex } from '@/lib/types';

type GroupDef = {
  id: string;
  title: string;
  caption: string;
  match: (c: IssuerEntry) => boolean;
};

const GROUPS: GroupDef[] = [
  {
    id: 'benchmarks',
    title: '标杆案例与研究任务重点',
    caption: '已建开放研究任务或细分隐形冠军样本（含单位经济、存量年金与真实净现金核对）。',
    match: c => {
      const cat = c.curated?.category ?? '';
      return !c.curated?.is_cautionary && (
        cat.includes('标杆案例') || cat.includes('研究任务') || c.issuer_id === '605305-sh'
      );
    },
  },
  {
    id: 'moats',
    title: '行业护城河与商业模式对照',
    caption: '消费、制造与资源领域的商业生态对比（A+H 同权折算、理财现金还原、周期与脉冲研发限制）。',
    match: c => {
      const cat = c.curated?.category ?? '';
      return !c.curated?.is_cautionary
        && !(cat.includes('标杆案例') || cat.includes('研究任务') || c.issuer_id === '605305-sh')
        && !cat.includes('有限寿命');
    },
  },
  {
    id: 'cautionary',
    title: '反面警示与口径排雷对照',
    caption: '用来解释为什么机械定量初筛必须被业务常识否决（重资产价格战、扣非塌陷、有限寿命与净负债陷阱）。',
    match: c => Boolean(c.curated?.is_cautionary) || (c.curated?.category ?? '').includes('有限寿命'),
  },
];

export default function CasesPage() {
  const { data, error, retry } = useIndex();
  if (error) return <LoadError retry={retry} />;
  if (!data) return <Loading />;
  return <CasesList index={data} />;
}

function CasesList({ index }: { index: MarketIndex }) {
  const [filter, setFilter] = useState<'all' | 'benchmarks' | 'moats' | 'cautionary'>('all');
  const curatedIssuers = useMemo(
    () => index.companies.filter(c => c.curated != null).sort((a, b) => a.issuer_id.localeCompare(b.issuer_id)),
    [index],
  );
  const grouped = useMemo(
    () => GROUPS.filter(g => filter === 'all' || filter === g.id)
      .map(g => ({ ...g, items: curatedIssuers.filter(g.match) })),
    [curatedIssuers, filter],
  );

  return (
    <>
      <PageHeading
        title="人工定性「毛估估」研究案例（历史假设）"
        date={index.generated_at ? index.generated_at.slice(0, 10) : null}
        caption={
          <span className="flex flex-wrap gap-x-4 gap-y-1">
            <span>历史档案 · 共收录 <strong className="text-ink">{number(curatedIssuers.length, 0)}</strong> 家深度研究案例（qb-build-v1）</span>
            <span>按商业模式与研究类别分组展示，不按安全边际推荐排序</span>
          </span>
        }
      />

      <section className="panel mb-6 px-5 py-4 text-[13px] leading-relaxed text-secondary" aria-label="分层声明">
        <p className="flex items-start gap-2">
          <Layers size={16} className="mt-0.5 shrink-0 text-[#8b5b00]" />
          <span>
            <strong className="text-ink">层 B · 人工假设案例 · 未独立复核 · 不构成研究结论/投资建议：</strong>
            本页内容来自仓库 <code className="rounded bg-canvas px-1">analysis/buffett_maogugu_results.json</code>，
            包含中国 10 年期国债基准（1.5033%）及 5% / 8% 压力测试，尚未经过独立审阅 Agent 逐条原文核对（层 C）。
            A 股与 H 股严格按各自交易币种分别列示，不跨币种比较或推荐排序。
          </span>
        </p>
      </section>

      <div className="mb-6 flex flex-wrap gap-2" role="group" aria-label="案例类别筛选">
        {[
          { id: 'all', label: `全部案例 (${curatedIssuers.length})` },
          { id: 'benchmarks', label: '标杆与重点任务' },
          { id: 'moats', label: '护城河与口径对照' },
          { id: 'cautionary', label: '反面警示对照' },
        ].map(btn => (
          <button
            key={btn.id}
            onClick={() => setFilter(btn.id as typeof filter)}
            className={`btn text-[13px] ${filter === btn.id ? 'border-ink bg-ink text-white' : ''}`}
            aria-pressed={filter === btn.id}
          >
            {btn.label}
          </button>
        ))}
      </div>

      <div className="space-y-8">
        {grouped.map(group => (
          <section key={group.id} aria-label={group.title}>
            <div className="mb-3">
              <h2 className="text-lg font-bold text-ink">{group.title} <span className="text-sm font-medium text-muted">({group.items.length} 家)</span></h2>
              <p className="mt-0.5 text-[13px] text-muted">{group.caption}</p>
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              {group.items.map(item => <CaseCard key={item.issuer_id} issuer={item} />)}
            </div>
          </section>
        ))}
      </div>
    </>
  );
}

function CaseCard({ issuer }: { issuer: IssuerEntry }) {
  const curated = issuer.curated!;
  const primary = issuer.securities[0];
  return (
    <article className="panel flex flex-col justify-between p-5" aria-label={`${issuer.name} 深度案例`}>
      <div>
        <div className="flex flex-wrap items-start gap-3">
          <Mark company={{ name: issuer.name, ticker: primary.ticker }} size={42} />
          <div className="min-w-0 grow">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-bold text-ink">
                <Link href={companyUrl(primary.ticker)} prefetch={false} className="hover:underline">
                  {issuer.name}
                </Link>
              </h3>
              <span className={`badge ${curated.is_cautionary ? 'bg-[#fde8e9] text-loss' : 'bg-[#fdf3dc] text-[#8b5b00]'}`}>
                {curated.is_cautionary ? (
                  <><AlertTriangle size={12} />反面警示 · 未复核</>
                ) : (
                  <><BookMarked size={12} />人工假设 · 未复核</>
                )}
              </span>
            </div>
            <p className="mt-1 text-xs text-muted">{curated.category} · 终局 {number(curated.terminal_pe, 1)}x PE</p>
          </div>
        </div>

        <p className="mt-3 line-clamp-3 whitespace-pre-line text-[13px] leading-relaxed text-secondary">
          {curated.business_thesis}
        </p>

        <div className="mt-3 rounded-lg bg-canvas px-3 py-2 text-xs text-secondary">
          <span className="font-medium text-ink">真实净现金：</span>
          {amount(curated.true_net_cash_cny, 'CNY')}
          <span className="text-muted">（账面货币资金 {amount(curated.reported_cash_only_cny, 'CNY')}）</span>
        </div>

        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-line text-muted">
                <th className="py-1.5 pr-2">证券</th>
                <th className="py-1.5 pr-2">快照价</th>
                <th className="py-1.5 pr-2">1.50% 国债</th>
                <th className="py-1.5 pr-2">5% 压力</th>
                <th className="py-1.5">8% 压力</th>
              </tr>
            </thead>
            <tbody>
              {curated.securities.map(s => {
                const ccy = s.currency === 'CNY' ? '元' : s.currency === 'HKD' ? '港元' : s.currency;
                return (
                  <tr key={s.ticker} className="border-b border-line last:border-0">
                    <td className="py-2 pr-2 font-medium text-ink whitespace-nowrap">
                      <Link href={companyUrl(s.ticker)} prefetch={false} className="hover:underline">{s.ticker}</Link>
                    </td>
                    <td className="py-2 pr-2 whitespace-nowrap">{number(s.price)} {ccy}</td>
                    <td className="py-2 pr-2 whitespace-nowrap">
                      {number(s.cgb_1_5pct.intrinsic_value_per_share)} {ccy}{' '}
                      <span className={tone(s.cgb_1_5pct.margin_of_safety)}>
                        ({percent(s.cgb_1_5pct.margin_of_safety, true)})
                      </span>
                    </td>
                    <td className="py-2 pr-2 whitespace-nowrap">{number(s.stress_5pct.intrinsic_value_per_share)} {ccy}</td>
                    <td className="py-2 whitespace-nowrap">{number(s.stress_8pct.intrinsic_value_per_share)} {ccy}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between gap-2 border-t border-line pt-3 text-xs">
        <span className="line-clamp-1 inline-flex items-center gap-1 text-muted" title={curated.risk_factors}>
          <ShieldAlert size={13} className="shrink-0 text-loss" />
          {curated.risk_factors}
        </span>
        <Link href={companyUrl(primary.ticker)} prefetch={false} className="text-link shrink-0">
          公司详情 <ArrowRight size={13} />
        </Link>
      </div>
    </article>
  );
}
