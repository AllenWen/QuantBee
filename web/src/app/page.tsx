'use client';

import { useState } from 'react';
import Link from 'next/link';
import {
  ArrowRight, ArrowUpRight, BookOpenText, Building2, ChartColumn, ChevronDown, Eye,
  FileSpreadsheet, Layers3, NotebookPen, ShieldCheck,
} from 'lucide-react';
import { Loading } from '@/components/Common';
import { AdmissionRule, Basis, Broken, DeskHeading, Interval, Pauses, quote, useRelease } from '@/components/Desk';
import { useResearch } from '@/lib/data';
import type { ResearchRow, ResearchView } from '@/lib/desk';
import { companyUrl, number, percent } from '@/lib/format';

function complete({ coverage: c, preview: p, policy, safety, watch, paused }: ResearchView) {
  return c && policy && [safety, watch, paused].every(Array.isArray) &&
    Array.isArray(p?.leads) && p.leads.length === Math.min(c.leads, 3) &&
    (['graham', 'buffett'] as const).every(key => Array.isArray(p[key]?.rows) &&
      p[key].rows.length === Math.min(c[key], 4) && Number.isInteger(p[key].complete_issuers));
}

export default function Home() {
  const release = useRelease();
  const { data, error, retry } = useResearch();
  if (error || (data && (!complete(data) || data.as_of !== release.as_of || data.status !== release.status ||
    data.market_date !== release.market_date || data.coverage.issuers !== release.issuers ||
    data.coverage.securities !== release.securities))) return <Broken retry={retry} />;
  if (!data) return <Loading label="正在读取研究名单" />;

  const showListsFirst = !release.historical && (data.safety.length > 0 || data.watch.length > 0);
  const previews = <div className="desk-previews"><Leads data={data} /><Factors data={data} /></div>;
  return <div className="desk">
    <DeskHeading title="公司研究台">沪深 A 股与港股通 · 从原始披露理解生意，区分初读线索、财报因子和经独立复核的研究。</DeskHeading>
    <Overview data={data} />
    {!showListsFirst && previews}
    <div className="policy-bar">
      <h2>{release.historical ? `历史研究名单 · ${release.as_of}` : '研究名单'}</h2>
      <span><ShieldCheck size={16} />至少一条路线通过独立复核</span>
      <a href="#rule" onClick={() => { document.querySelector('#rule details')?.setAttribute('open', ''); }}>查看准入规则 <ChevronDown size={14} /></a>
    </div>
    <div className="shortlists">
      <List kind="safety" data={data} />
      <List kind="watch" data={data} />
    </div>
    {!!data.paused.length && <details className="fold rule-card mt-4"><summary>已暂停的研究路线 · {data.paused.length}<ChevronDown /></summary>
      <Pauses rows={data.paused} link /></details>}
    <div id="rule" className="mt-4"><AdmissionRule /></div>
    {showListsFirst && previews}
  </div>;
}

function Overview({ data: { coverage: c, status, preview } }: { data: ResearchView }) {
  const paused = status === 'STALE';
  const items = [
    { href: '/universe/', label: '覆盖发行主体', icon: Building2, count: c.issuers, unit: '家', note: `${number(c.securities, 0)} 只证券` },
    { href: '/ledger/', label: '已读原文', icon: BookOpenText, count: c.readings, unit: '家', note: `${number(c.leads, 0)} 家有深挖线索` },
    { href: '/graham/', label: '格雷厄姆因子榜', icon: Layers3, count: paused ? null : c.graham, unit: '只', note: '股价与净流动资产' },
    { href: '/buffett/', label: '巴菲特因子榜', icon: ChartColumn, count: paused ? null : c.buffett, unit: '只',
      note: preview.buffett.complete_issuers ? '经营质量与现金流' : '三年财务字段未齐' },
  ];
  return <section className="desk-overview" aria-label="研究概览">
    {items.map(({ href, label, icon: Icon, count, unit, note }) => <Link key={href} href={href} prefetch={false}>
      <span><Icon size={17} />{label}<ArrowUpRight size={15} /></span>
      <strong>{count === null ? '暂停' : <>{number(count, 0)} <small>{unit}</small></>}</strong>
      <p>{note}</p>
    </Link>)}
  </section>;
}

function Leads({ data: { coverage: c, preview: { leads } } }: { data: ResearchView }) {
  return <section className="panel preview-card lead-preview" aria-label="深挖线索">
    <header>
      <h2><NotebookPen />深挖线索 <small>{number(c.leads, 0)} 家</small></h2>
      <Link href="/ledger/?view=leads" prefetch={false} className="ink-link">全部线索 <ArrowRight size={15} /></Link>
    </header>
    <p className="micro">按名册顺序摘录初读问题，不作为入榜依据。</p>
    {leads.map(lead => <Link key={lead.issuer_id} className="lead-row" href={companyUrl(lead.ticker)} prefetch={false}>
      <div><b>{lead.name}</b><span className="micro">{lead.ticker}</span><span className="stamp gold">{lead.state}</span><ArrowUpRight size={15} /></div>
      <p>{lead.reason}</p>
    </Link>)}
    {!leads.length && <p className="preview-empty">本次阅读尚未标记深挖线索。可在台账中查看略过理由与待补原文。</p>}
    <Link href="/ledger/" className="preview-foot" prefetch={false}>
      {c.next_issuer_id ? `续读 ${c.next_package} · ${c.next_name} ${c.next_issuer_id}` : '本版名册已读完'} <ArrowRight size={15} />
    </Link>
  </section>;
}

function Factors({ data: { coverage: c, preview, status } }: { data: ResearchView }) {
  const { historical, as_of } = useRelease();
  const [method, select] = useState<'graham' | 'buffett'>(!c.graham && c.buffett ? 'buffett' : 'graham');
  const { rows, complete_issuers } = preview[method];
  const graham = method === 'graham';
  return <section className="panel preview-card factor-preview" aria-label="财报因子">
    <header>
      <h2><FileSpreadsheet />财报因子 <small>{number(c.issuers_with_statements, 0)} 家 · {number(c.statements, 0)} 份摘录</small></h2>
      <Link href={`/${method}/`} prefetch={false} className="ink-link">完整榜单 <ArrowRight size={15} /></Link>
    </header>
    <div className="preview-tabs" role="group" aria-label="切换因子预览">
      {(['graham', 'buffett'] as const).map(key => <button key={key} aria-pressed={key === method} onClick={() => select(key)}>
        {key === 'graham' ? '格雷厄姆' : '巴菲特'} <span>{status === 'STALE' ? '暂停' : number(c[key], 0)}</span>
      </button>)}
    </div>
    {status === 'STALE' ? <p className="preview-empty">行情过期，因子排名已暂停。完整榜单保留缺项与排除理由。</p> :
      !rows.length ? <div className="preview-empty" role="status">
        <b>本期没有证券入榜</b>
        <p>{complete_issuers ? '未同时满足财务门槛和定价条件。' : `尚无公司备齐${graham ? '本榜所需的' : '连续三年的'}财务字段，缺失值不按零计算。`}</p>
        <Link prefetch={false} href={`/${method}/`} className="ink-link">查看未入榜原因 <ArrowRight size={15} /></Link>
      </div> : <table aria-label={graham ? '格雷厄姆榜节选' : '巴菲特榜节选'}>
        <thead><tr><th>证券</th><th>{graham ? '股价' : 'ROIC 中位'}</th><th>{graham ? '每股 NCAV' : '现金转化'}</th>
          <th>{graham ? '价格 / NCAV ↑' : 'FCFF / EV ↓'}</th></tr></thead>
        <tbody>{rows.map(row => <tr key={row.ticker}>
          <th scope="row"><Link prefetch={false} href={companyUrl(row.ticker)} className="company-link">{row.name} <ArrowUpRight /><span>{row.ticker}</span></Link></th>
          {'multiple' in row ? <>
            <td>{quote(row.price, row.currency)}</td><td>{number(row.ncav_per_share, 3)}</td><td>{number(row.multiple, 3)}×</td>
          </> : <>
            <td>{percent(row.median_roic)}</td><td>{percent(row.cash_conversion)}</td><td>{percent(row.fcff_yield)}</td>
          </>}
        </tr>)}</tbody>
      </table>}
    <p className="preview-foot">{historical && `${as_of} 历史排序 · `}{graham ? '每股 NCAV 与股价同币种，账面值不等于回收价值。' : '按正常化企业自由现金流收益率排序，不代表研究结论。'}</p>
  </section>;
}

function List({ kind, data }: { kind: 'safety' | 'watch'; data: ResearchView }) {
  const { historical } = useRelease();
  const safe = kind === 'safety', title = safe ? '安全边际够' : '值得跟踪';
  const rows = data[kind];
  const picks = rows.map(row => <Pick row={row} key={row.ticker} />);
  return <section className={`panel research-list ${kind}`} aria-label={title}>
    <header>
      <i>{safe ? <ShieldCheck /> : <Eye />}</i>
      <div><h2>{title}</h2><p>{safe ? `股价不高于保守下限的 ${percent(data.policy.max_price_fraction, false, '%', 0)}` : '生意与估值经得起复核，价格还需等待'}</p></div>
      <span>{data.status === 'READY' ? `${rows.length} 只` : '暂停'}</span>
    </header>
    {data.status === 'STALE' ? <p role="status" className="blank">行情过期，等待重新定价。</p> : !rows.length ? (
      <p className="blank" role="status">{!data.coverage.reports
        ? safe ? '还没有经独立复核的路线估值，不能判断折价。' : '初读线索留在研究台账，完成研究和独立复核后再判断。'
        : safe ? '本期没有通过复核且达到折价线的有效估值。' : '本期暂无经复核且需要等待价格的证券。'}</p>
    ) : historical ? <details className="fold past-picks">
      <summary>回看当时的名单 · {data.as_of}<ChevronDown /></summary>{picks}
    </details> : picks}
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
