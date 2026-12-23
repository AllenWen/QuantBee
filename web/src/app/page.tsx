'use client';

import Link from 'next/link';
import { ArrowRight, ArrowUpRight, BookOpenText, ChevronDown, CircleDollarSign, Eye, Layers3, ShieldCheck } from 'lucide-react';
import { Loading } from '@/components/Common';
import { AdmissionRule, Basis, Broken, DeskHeading, Interval, Pauses, quote, useRelease } from '@/components/Desk';
import { useResearch } from '@/lib/data';
import type { ResearchRow, ResearchView } from '@/lib/desk';
import { companyUrl, number, percent } from '@/lib/format';

export default function Home() {
  const release = useRelease();
  const { data, error, retry } = useResearch();
  if (error || (data && (data.as_of !== release.as_of || data.status !== release.status || !data.coverage ||
      !data.policy || !Array.isArray(data.paused) || !Array.isArray(data.safety) || !Array.isArray(data.watch)))) return <Broken retry={retry} />;
  if (!data) return <Loading label="正在读取研究名单" />;
  const c = data.coverage;
  return <div className="desk">
    <DeskHeading title="公司研究台">沪深 A 股与港股通 · 先弄清一笔生意如何赚钱，再看优势能保持多久、现价留了多少余地。</DeskHeading>
    <div className="policy-bar">
      <span><ShieldCheck size={16} />入选须有至少一条路线通过独立复核</span>
      <span className="policy-divider" />
      <span>相对保守下限至少折价 <b>{percent(data.policy.min_margin, false, '%', 0)}</b></span>
      <a href="#rule" onClick={() => { document.querySelector('#rule details')?.setAttribute('open', ''); }}>查看准入规则 <ChevronDown size={14} /></a>
    </div>
    <div className="shortlists">
      <List kind="safety" data={data} />
      <List kind="watch" data={data} />
    </div>
    {!!data.paused.length && <details className="fold rule-card mt-4"><summary>已暂停的研究路线 · {data.paused.length}<ChevronDown /></summary>
      <Pauses rows={data.paused} link /></details>}
    <div className="desk-links">
      <Link prefetch={false} href="/ledger/" className="read-progress">
        <div className="flex justify-between items-center"><span><BookOpenText />原文阅读进度</span><ArrowUpRight size={18} /></div>
        <p><strong>{number(c.readings,0)}</strong> / {number(c.issuers,0)} 家发行主体</p>
        <progress value={c.readings} max={c.issuers} aria-label="原文阅读进度" />
        <footer>{c.next_issuer_id ? `续读 ${c.next_package} · ${c.next_name} ${c.next_issuer_id}` : '本版名册已读完'}<ArrowRight size={15} /></footer>
      </Link>
      <section className="factor-links panel" aria-label="因子线索">
        <div className="flex flex-wrap items-center justify-between gap-1"><h2>从财报找线索</h2>
          <span className="micro">有合并摘录 {c.issuers_with_statements} 家 · 排名不代表研究结论</span></div>
        <Link href="/graham/" prefetch={false}>
          <i><Layers3 /></i><div><strong>格雷厄姆因子榜</strong><p>股价相当于每股账面净流动资产的几倍？</p></div>
          <b>{data.status === 'READY' ? `${c.graham} 只` : '暂停'}</b><ArrowRight /></Link>
        <Link href="/buffett/" prefetch={false}>
          <i><CircleDollarSign /></i><div><strong>巴菲特因子榜</strong><p>满足三年经营门槛后，企业现金流相对价格有多高？</p></div>
          <b>{data.status === 'READY' ? `${c.buffett} 只` : '暂停'}</b><ArrowRight /></Link>
      </section>
    </div>
    <div id="rule"><AdmissionRule /></div>
  </div>;
}

function List({ kind, data }: { kind: 'safety' | 'watch'; data: ResearchView }) {
  const safe = kind === 'safety', title = safe ? '安全边际够' : '值得跟踪';
  const rows = data[kind];
  return <section className={`panel research-list ${kind}`} aria-label={title}>
    <header>
      <i>{safe ? <ShieldCheck /> : <Eye />}</i>
      <div><h2>{title}</h2><p>{safe ? '现价不高于保守下限的 ' + percent(data.policy.max_price_fraction, false, '%', 0) : '生意与估值经得起复核，价格还需等待'}</p></div>
      <span>{data.status === 'READY' ? `${rows.length} 只` : '暂停'}</span>
    </header>
    {data.status === 'STALE' ? <div className="blank"><b>行情过期，等待重新定价</b></div> : !rows.length ? (
      <div className="blank" role="status">
        <BlankArt safe={safe} />
        <b>{safe ? '暂无符合条件的证券' : '暂无经复核的跟踪对象'}</b>
        <p>{!data.coverage.reports ? safe ? '还没有经独立复核的路线估值，不能判断折价。' : '初读线索留在研究台账，等待进一步核实。'
          : safe ? '当前没有通过复核且达到折价线的有效估值。' : '只收录有复看价和停止跟踪条件的研究。'}</p>
      </div>
    ) : rows.map(row => <Pick row={row} key={row.ticker} />)}
  </section>;
}

function Pick({ row }: { row: ResearchRow }) {
  return <article className="pick">
    <div className="flex items-start justify-between flex-wrap gap-2 mb-3">
      <Link href={companyUrl(row.ticker)} prefetch={false} className="company-link">{row.name} <ArrowUpRight /><span>{row.ticker}</span></Link>
      <div className="text-right"><b>{quote(row.price, row.currency)}</b><p className="micro">报价 {row.price_date}</p></div>
    </div>
    {row.routes.map(v => <div key={v.research_id} className="pick-route">
      <p className="offering">{v.offering}</p><Interval item={v} currency={row.currency} />
      <dl className="questions">
        <div><dt>{v.meets_policy ? '为什么便宜' : '为什么等'}</dt><dd>{v.meets_policy ? v.rationale : v.why_wait}</dd></div>
        <div><dt>最可能看错</dt><dd>{v.counter}</dd></div>
        <div><dt>{v.meets_policy ? '撤回条件' : '停止跟踪'}</dt><dd>{v.withdraw}</dd></div>
      </dl>
      <p className="micro">判断 {v.decision_as_of} · 有效至 {v.expires_on}</p>
    </div>)}
    <Basis row={row} />
    <Link href={companyUrl(row.ticker)} prefetch={false} className="ink-link mt-3">展开公司研究 <ArrowRight size={15} /></Link>
  </article>;
}

/** Small line drawings of an unfilled report and an observation lens. */
function BlankArt({ safe }: { safe: boolean }) {
  return <svg viewBox="0 0 130 76" width="120" height="70" fill="none" aria-hidden="true" strokeLinecap="round" strokeLinejoin="round">
    <ellipse cx="64" cy="67" rx="49" ry="4" fill="currentColor" opacity=".09" />
    <g stroke="currentColor" strokeWidth="1.6">
      <path d="M17 47h6m-3-3v6m80-33h7m-3.5-3.5v7" opacity=".6" />
      <path d="M37 18l35-8 10 46-35 8z" fill="currentColor" opacity=".16" />
      <path d="M47 9h29l10 10v43H47z" fill="white" /><path d="M76 9v11h10M55 26h22M55 33h14M55 40h17M55 47h9" />
      {safe ? <g><path d="M85 34c5 4 11 6 16 6 0 14-5 20-16 25-11-5-16-11-16-25 5 0 11-2 16-6Z" fill="#e0f3ed" />
        <path d="M78 49l5 5 9-10" strokeWidth="2.4" /></g> : <g>
        <path d="M91 53l11 10-4 4-11-10" fill="#f8d281" />
        <circle cx="81" cy="45" r="14" fill="#fff6de" /><path d="M74 45a7 7 0 0 1 7-7" strokeWidth="2.3" /></g>}
    </g>
  </svg>;
}
