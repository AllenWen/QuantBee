'use client';

import { useMemo } from 'react';
import Link from 'next/link';
import {
  Activity, AlertTriangle, ArrowRight, BookMarked, CalendarClock, CalendarDays,
  ChevronDown, ClipboardList, Compass, FileCheck2, Gem, Layers3, ScanSearch, ShieldAlert,
} from 'lucide-react';
import { useIndex, useScans, useTasks } from '@/lib/data';
import { amount, companyUrl, lenses, number, percent, tone } from '@/lib/format';
import { AsOf, Empty, LoadError, Loading, Mark, ResearchStatus } from '@/components/Common';
import type { IssuerEntry, MarketIndex, PublicScans, PublicTask, PublishedScanRecord } from '@/lib/types';

export default function QualitativeHomePage() {
  const indexState = useIndex();
  const tasksState = useTasks();
  const scansState = useScans();
  if (indexState.error) return <LoadError retry={indexState.retry} />;
  if (!indexState.data) return <Loading />;
  return (
    <Home
      index={indexState.data}
      tasks={tasksState.data?.tasks ?? []}
      scans={scansState.data}
    />
  );
}

function Home({ index, tasks, scans }: { index: MarketIndex; tasks: PublicTask[]; scans?: PublicScans }) {
  const { counts, as_of, research_deadline: deadline, coverage } = index;
  const researchedCount = counts.by_research_status?.RESEARCHED ?? 0;
  const disputedCount = counts.by_research_status?.DISPUTED ?? 0;
  const candidateCount = counts.by_excellence_status?.CANDIDATE ?? 0;
  const openTasks = useMemo(() => tasks.filter(t => t.status === 'OPEN'), [tasks]);

  const discoveries = useMemo(
    () => (scans?.discoveries ?? []).filter(d => d.status !== 'REVIEWED'),
    [scans],
  );
  const curatedIssuers = useMemo(
    () => index.companies.filter(c => c.curated != null).sort((a, b) => a.issuer_id.localeCompare(b.issuer_id)),
    [index],
  );
  const cautionaryCases = curatedIssuers.filter(c => c.curated?.is_cautionary);
  const benchmarkCases = curatedIssuers.filter(c => !c.curated?.is_cautionary);
  const reviewedCompanies = useMemo(
    () => index.companies.filter(c => c.research_status === 'RESEARCHED'),
    [index],
  );

  return (
    <div className="space-y-8">
      {/* 顶栏：定性商业研究优先定位 */}
      <section className="rounded-2xl bg-[#152032] px-6 py-7 text-white sm:px-9 sm:py-8" aria-label="研究总览">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-medium tracking-wide text-[#ffcb44]">QUANTBEE · 私人商业研究台账</p>
            <h1 className="page-title mt-1 text-white">先看懂好生意，再谈估值与价格</h1>
          </div>
          <div className="text-[#c5ccd5]"><AsOf date={as_of} /></div>
        </div>
        <p className="mt-3 max-w-3xl text-sm leading-relaxed text-[#d2d8e2]">
          从 A 到 Z 逐家翻查发行主体名册，寻找被忽略的好商业模式。首页优先展示值得点开的商业发现：
          <strong className="text-white">已复核发现</strong>与<strong className="text-white">待核实线索</strong>严格分开；
          略过理由与逐家翻查进度收拢在<Link href="/scans/" prefetch={false} className="underline text-[#ffcb44] mx-1">翻查记录</Link>，不占首页。
        </p>

        <dl className="mt-6 grid gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-white/15 bg-white/5 px-4 py-3.5">
            <dt className="flex items-center gap-1.5 text-xs text-[#52d7b3]">
              <FileCheck2 size={15} />层 C · 已复核发现（主结论）
            </dt>
            <dd className="mt-1.5 text-2xl font-bold">{number(researchedCount, 0)} 家</dd>
            <p className="mt-1 text-xs text-[#bac4d1]">
              开放任务 {number(counts.open_tasks ?? openTasks.length, 0)} 个 · 长期卓越候选 {number(candidateCount, 0)} 家
            </p>
          </div>
          <div className="rounded-xl border border-white/15 bg-white/5 px-4 py-3.5">
            <dt className="flex items-center gap-1.5 text-xs text-[#ffcb44]">
              <Compass size={15} />待核实线索（A→Z 翻查发现）
            </dt>
            <dd className="mt-1.5 text-2xl font-bold">{number(discoveries.length, 0)} 家</dd>
            <p className="mt-1 text-xs text-[#bac4d1]">
              未独立复核 · 另有 {number(counts.curated_cases ?? curatedIssuers.length, 0)} 家人工毛估估案例
            </p>
          </div>
          <div className="rounded-xl border border-white/15 bg-white/5 px-4 py-3.5">
            <dt className="flex items-center gap-1.5 text-xs text-[#9fb1c9]">
              <ScanSearch size={15} />层 A · 数学初筛（二级入口）
            </dt>
            <dd className="mt-1.5 text-2xl font-bold">{number(counts.deep_value_securities ?? 0, 0)} 只</dd>
            <p className="mt-1 text-xs text-[#bac4d1]">
              仅供候选发现，非研究结论、非推荐
            </p>
          </div>
        </dl>

        <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-xs text-[#bac4d1]">
          <span className="inline-flex items-center gap-1.5"><CalendarDays size={13} />最近价格日 {as_of ?? '—'}</span>
          <span className="inline-flex items-center gap-1.5"><CalendarClock size={13} />最近研究截止 {deadline ?? '—'}</span>
          <span>{coverage}</span>
        </div>
      </section>

      {/* 待核实新发现：A->Z 翻查线索（最值得点开） */}
      <section className="space-y-4" aria-label="A 到 Z 翻查新发现">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <span className="badge bg-[#e6f7f2] text-[#0b6b53]">待核实线索 · 尚未独立复核 · 不构成已确认好生意</span>
            <h2 className="mt-1.5 text-xl font-bold text-ink">
              值得点开的商业发现（A→Z 翻查线索 {number(discoveries.length, 0)} 家）
            </h2>
            <p className="mt-0.5 text-[13px] text-muted">
              每一条线索都先回答三件事：为什么容易被忽略、靠什么持续赚钱、最可能看错什么。点进公司页可查原文定位。
            </p>
          </div>
          <Link href="/scans/" prefetch={false} className="text-link text-sm">
            全部翻查记录与略过台账 <ArrowRight size={15} />
          </Link>
        </div>

        {discoveries.length === 0 ? (
          <div className="panel p-5">
            <Empty title="本轮暂未发现值得深挖的线索">
              <Link href="/scans/" prefetch={false} className="btn">查看翻查台账与断点</Link>
            </Empty>
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-3">
            {discoveries.map(item => <DiscoveryCard key={item.issuer_id} item={item} />)}
          </div>
        )}
      </section>

      {/* 层 C：已复核发现与开放任务 */}
      <section className="space-y-4" aria-label="层 C 已复核发现与开放任务">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <span className="badge bg-gain-soft text-gain">层 C · 已复核发现（主结论层）</span>
            <h2 className="mt-1.5 text-xl font-bold text-ink">已复核研究与开放研究任务</h2>
            <p className="mt-0.5 text-[13px] text-muted">
              只有挂接一手披露原文 SHA-256 并经另一名审阅 Agent 独立复核（APPROVE）的报告，才可标为已确认发现。
            </p>
          </div>
          <div className="flex flex-wrap gap-3 text-sm">
            <Link href="/excellence/" prefetch={false} className="text-link">
              <Gem size={15} />长期卓越候选 ({number(candidateCount, 0)})
            </Link>
            <Link href="/tasks/" prefetch={false} className="text-link">
              <ClipboardList size={15} />全部研究任务 ({number(tasks.length || (counts.open_tasks ?? 0), 0)})
            </Link>
          </div>
        </div>

        {reviewedCompanies.length === 0 ? (
          <div className="panel p-5">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="space-y-1.5">
                <p className="flex items-center gap-2 font-semibold text-ink">
                  <ShieldAlert size={17} className="text-[#8b5b00]" />
                  当前已通过独立复核的好生意为 0 家（诚实空榜）
                </p>
                <p className="text-sm leading-relaxed text-secondary">
                  仓库内现有 {number(index.rejected.length, 0)} 份被拒草稿（缺本地归档 SHA-256 原文），
                  {number(disputedCount, 0)} 家存在未解决实质分歧。上方翻查线索在完成独立复核前，绝不标成已确认好生意。
                </p>
              </div>
              <Link href="/tasks/" prefetch={false} className="btn shrink-0">
                查看开放任务 <ArrowRight size={15} />
              </Link>
            </div>
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {reviewedCompanies.map(c => (
              <article key={c.issuer_id} className="panel p-5">
                <div className="flex items-center gap-3">
                  <Mark company={{ name: c.name, ticker: c.securities[0].ticker }} />
                  <div className="min-w-0">
                    <h3 className="font-bold"><Link href={companyUrl(c.securities[0].ticker)} className="hover:underline">{c.name}</Link></h3>
                    <ResearchStatus status={c.research_status} />
                  </div>
                </div>
                <p className="mt-3 text-sm text-secondary">{c.one_sentence_thesis}</p>
              </article>
            ))}
          </div>
        )}

        {openTasks.length > 0 && (
          <div className="grid gap-4 md:grid-cols-2">
            {openTasks.slice(0, 4).map(t => (
              <article key={t.task_id} className="panel p-4" aria-label={`开放任务 ${t.task_id}`}>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <strong className="text-ink">{t.task_id}</strong>
                  <span className="badge bg-canvas text-secondary">{lenses[t.research_lens]}</span>
                  <span className="badge bg-gain-soft text-gain">开放认领</span>
                  <span className="ml-auto text-muted">基准日 {t.decision_as_of}</span>
                </div>
                <p className="mt-2 font-semibold text-ink">{t.issuer_name}</p>
                <p className="mt-1 line-clamp-2 text-[13px] leading-relaxed text-secondary">{t.question}</p>
              </article>
            ))}
          </div>
        )}
      </section>

      {/* 层 B：人工定性深度案例 */}
      <section className="space-y-4" aria-label="层 B 人工假设深度案例">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <span className="badge bg-[#fdf3dc] text-[#8b5b00]">层 B · 人工假设案例 · 未独立复核 · 非投资建议</span>
            <h2 className="mt-1.5 text-xl font-bold text-ink">
              人工定性「毛估估」研究案例（{number(curatedIssuers.length, 0)} 家）
            </h2>
            <p className="mt-0.5 text-[13px] text-muted">
              涵盖标杆商业模式、真实净现金还原与反面警示对照；按研究类别展示，不做公式榜单。
            </p>
          </div>
          <Link href="/cases/" prefetch={false} className="text-link text-sm">
            浏览全部 16 家案例 <ArrowRight size={15} />
          </Link>
        </div>

        {curatedIssuers.length === 0 ? (
          <div className="panel"><Empty title="暂无人工深度案例" /></div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {[...cautionaryCases, ...benchmarkCases.slice(0, 3)].map(c => (
              <CuratedPreviewCard key={c.issuer_id} issuer={c} />
            ))}
          </div>
        )}
      </section>

      {/* 层 A：数学初筛（二级 / 折叠区） */}
      <section className="panel p-5" aria-label="层 A 数学初筛二级入口">
        <details>
          <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-3 list-none">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="badge bg-canvas text-secondary">层 A · 数学初筛 · 仅供候选发现 · 非研究结论 · 非推荐</span>
              <h2 className="text-base font-bold text-ink">自动化定量过滤与全市场工具（二级入口）</h2>
            </div>
            <span className="inline-flex items-center gap-1 text-xs text-muted">
              展开工具与说明 <ChevronDown size={15} />
            </span>
          </summary>
          <div className="mt-4 space-y-4 border-t border-line pt-4 text-[13px] leading-relaxed text-secondary">
            <p>
              数学初筛采用 <code className="rounded bg-canvas px-1">qb-quality-gate-v3</code> 与 <code className="rounded bg-canvas px-1">qb-dcf-v2</code>，
              仅作口径校验与辅助工具；我们已从 A→Z 翻查发现如 <strong className="text-ink">盐田港</strong> 等被自动化质量闸门错杀的权益法优质资产，切勿将初筛当作研究结论。
            </p>
            <div className="flex flex-wrap gap-3">
              <Link href="/screen/" prefetch={false} className="btn">
                <ScanSearch size={15} />打开数学初筛候选 ({number(counts.deep_value_securities ?? 0, 0)} 只深折)
              </Link>
              <Link href="/universe/" prefetch={false} className="btn">
                <Layers3 size={15} />全市场目录 ({number(counts.issuers, 0)} 家)
              </Link>
              <Link href="/trends/" prefetch={false} className="btn">
                <Activity size={15} />经营边际变化
              </Link>
            </div>
          </div>
        </details>
      </section>
    </div>
  );
}

function DiscoveryCard({ item }: { item: PublishedScanRecord }) {
  const href = item.primary_ticker ? companyUrl(item.primary_ticker) : '/scans/';
  return (
    <article className="panel flex flex-col justify-between p-5" aria-label={`待核实发现 ${item.name}`}>
      <div>
        <div className="flex items-start gap-3">
          {item.primary_ticker && <Mark company={{ name: item.name, ticker: item.primary_ticker }} size={42} />}
          <div className="min-w-0 grow">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-bold text-ink">
                <Link href={href} prefetch={false} className="hover:underline">{item.name}</Link>
              </h3>
              <span className="text-xs font-mono text-muted">{item.primary_ticker ?? item.issuer_id}</span>
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <span className="badge bg-[#e6f7f2] text-[#0b6b53]">待深挖 · 未独立复核</span>
              <span className="text-xs text-muted">{item.sector}</span>
            </div>
          </div>
        </div>

        <dl className="mt-4 space-y-2.5 text-[13px] leading-relaxed">
          <div>
            <dt className="font-semibold text-ink">为什么容易被忽略</dt>
            <dd className="mt-0.5 text-secondary">{item.why_overlooked}</dd>
          </div>
          <div>
            <dt className="font-semibold text-ink">它靠什么持续赚钱</dt>
            <dd className="mt-0.5 text-secondary">{item.how_it_makes_money}</dd>
          </div>
          <div>
            <dt className="font-semibold text-loss">最可能看错什么 / 最强反证</dt>
            <dd className="mt-0.5 text-secondary">{item.biggest_risk}</dd>
          </div>
        </dl>
      </div>

      <div className="mt-4 flex items-center justify-between border-t border-line pt-3 text-xs text-muted">
        <span>发现日 {item.scanned_on} · {item.round_id}</span>
        <Link href={href} prefetch={false} className="text-link">
          查看原文定位与详情 <ArrowRight size={13} />
        </Link>
      </div>
    </article>
  );
}

function CuratedPreviewCard({ issuer }: { issuer: IssuerEntry }) {
  const curated = issuer.curated!;
  const primary = issuer.securities[0];
  return (
    <article className="panel flex flex-col justify-between p-5" aria-label={`深度案例 ${issuer.name}`}>
      <div>
        <div className="flex flex-wrap items-start gap-3">
          <Mark company={{ name: issuer.name, ticker: primary.ticker }} size={40} />
          <div className="min-w-0 grow">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-bold text-ink">
                <Link href={companyUrl(primary.ticker)} prefetch={false} className="hover:underline">{issuer.name}</Link>
              </h3>
              <span className={`badge ${curated.is_cautionary ? 'bg-[#fde8e9] text-loss' : 'bg-[#fdf3dc] text-[#8b5b00]'}`}>
                {curated.is_cautionary ? (
                  <><AlertTriangle size={12} />反面警示 · 未复核</>
                ) : (
                  <><BookMarked size={12} />人工假设 · 未复核</>
                )}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-muted">{curated.category}</p>
          </div>
        </div>
        <p className="mt-3 line-clamp-3 whitespace-pre-line text-[13px] leading-relaxed text-secondary">
          {curated.business_thesis}
        </p>
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
          <span>真实净现金 {amount(curated.true_net_cash_cny, 'CNY')}</span>
          {curated.securities.map(s => {
            const ccy = s.currency === 'CNY' ? '元' : s.currency === 'HKD' ? '港元' : s.currency;
            return (
              <span key={s.ticker}>
                {s.ticker}: {number(s.cgb_1_5pct.intrinsic_value_per_share)} {ccy}{' '}
                <strong className={tone(s.cgb_1_5pct.margin_of_safety)}>({percent(s.cgb_1_5pct.margin_of_safety, true)})</strong>
              </span>
            );
          })}
        </div>
      </div>
      <div className="mt-3 flex items-center justify-between border-t border-line pt-3 text-xs">
        <span className="line-clamp-1 text-muted">反证要点：{curated.risk_factors}</span>
        <Link href={companyUrl(primary.ticker)} prefetch={false} className="text-link shrink-0">
          详情 <ArrowRight size={13} />
        </Link>
      </div>
    </article>
  );
}
