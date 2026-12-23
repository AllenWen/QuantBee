'use client';

import Link from 'next/link';
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { AlertTriangle, CalendarDays, ChevronDown, ExternalLink, FileCheck2, Info, RefreshCw } from 'lucide-react';
import { useStatus } from '@/lib/data';
import { companyUrl, number, percent } from '@/lib/format';
import { methodNames, type Pause, type PublicationStatus, type QuoteBasis, type RoutePrice, type Source } from '@/lib/desk';
import { Loading } from './Common';
import { Header } from './Header';

const Status = createContext<PublicationStatus | null>(null);
export const useRelease = () => useContext(Status)!;

/** A stale export must stop looking current even if the static host hasn't rebuilt yet. */
export function Release({ children }: { children: ReactNode }) {
  const { data, error, retry } = useStatus();
  const [today, setToday] = useState('');
  useEffect(() => {
    const checkDate = () => setToday(new Date().toISOString().slice(0, 10));
    checkDate();
    window.addEventListener('focus', checkDate);
    const timer = setInterval(checkDate, 60000);
    return () => { window.removeEventListener('focus', checkDate); clearInterval(timer); };
  }, []);
  const valid = data && !data.error && data.as_of && data.as_of >= today && ['READY', 'STALE'].includes(data.status);
  return <>
    <Header unavailable={!valid} />
    <main className="shell main-area">
      {error ? <Broken retry={retry} /> : !data ? <Loading label="正在核对发布状态" /> : !valid ?
        <Blocked data={data} retry={retry} /> : (
          <Status.Provider value={data}>
            {data.status === 'STALE' && <div role="alert" className="notice caution mb-5"><AlertTriangle size={18} />
              数据过期 · 最近行情 {data.market_date || '缺失'}。定价已暂停，历史阅读与原始记录仍可查。
            </div>}
            {children}
          </Status.Provider>
        )}
    </main>
  </>;
}

function Blocked({ data, retry }: { data: PublicationStatus; retry: () => void }) {
  const failed = !['STALE','READY'].includes(data.status);
  const checkpoint = data.checkpoint;
  return <section className="panel max-w-3xl mx-auto mt-5 p-6 sm:p-9 desk" role="alert">
    <div className="flex items-center gap-3 mb-3"><AlertTriangle size={25} className="text-amber-700" />
      <h1 className="page-title">{failed ? '发布失败' : '数据过期'}</h1></div>
    <p>当前快照未通过当日校验，已停止展示名单。这不代表没有符合条件的公司。</p>
    <p className="notice caution my-4">{data.error || `上次核验于 ${data.as_of}，请更新行情并重新发布。`}</p>
    {checkpoint && <p className="my-4">只读断点 · 已核验 {checkpoint.read_count} 家 · {checkpoint.package?.package_id} {checkpoint.next_issuer_id} {checkpoint.name}</p>}
    {!!data.missing?.length && <details className="fold my-4">
      <summary>需补齐的原件与 SHA-256（{data.missing.length} 份）<ChevronDown /></summary>
      <p>请由归档方按下列摘要恢复原件，不能改写报告或复核。</p>
      {data.missing.map(m => <div className="my-4" key={m.sha256}><strong>{m.title}</strong>
        <p className="micro">{m.task_id || m.input_id} · {m.issuer_id}</p><code className="hash">{m.sha256}</code></div>)}
    </details>}
    <button className="btn" onClick={retry}><RefreshCw size={15} />重新读取状态</button>
  </section>;
}

export function Broken({ retry }: { retry: () => void }) {
  return <div className="panel p-8 desk text-center" role="alert"><h1 className="page-title mb-3">发布文件读取失败</h1>
    <p className="mb-4">无法确认这份快照，不能把缺失的文件当作空榜。</p>
    <button className="btn" onClick={retry}><RefreshCw size={15} />重新加载</button></div>;
}

export function DeskHeading({ title, children, action }: { title: string; children: ReactNode; action?: ReactNode }) {
  const d = useRelease();
  return <div className="desk-heading">
    <div><h1 className="page-title">{title}</h1><div className="caption">{children}</div></div>
    <div className="desk-asof"><span><CalendarDays size={15} />快照 {d.as_of}</span>
      {d.status === 'READY' && <span className="ready"><FileCheck2 size={15} />发布已核验</span>}{action}</div>
  </div>;
}

export function AdmissionRule() {
  const p = useRelease().policy;
  return <details className="fold rule-card">
    <summary><span className="inline-flex items-center gap-2"><Info size={16} />名单规则</span><span>{p.version} <ChevronDown /></span></summary>
    <div className="rule-grid"><div><b>如何入选</b><p>{p.rule}{p.scope}</p>
      <p>下限折价 = 1 − 现价 ÷ 同币种每股下限。按未舍入金额比对；复看价只提示重新核实，不是目标价。</p></div>
      <div><b>何时暂停</b><p>{p.duration}{p.market_basis}</p>
        <p>行情最长 {p.max_quote_days} 天，汇率 {p.max_fx_days} 天，财年末距今不超过 {p.max_annual_days} 天。若上限超过下限的 {p.max_band_multiple} 倍，暂不准入。</p></div>
    </div>
  </details>;
}

export function Pauses({ rows, link = false }: { rows: Pause[]; link?: boolean }) {
  return <ul className="divide-y divide-line">{rows.map(r => <li key={`${r.ticker}-${r.research_id}`} className="py-2 text-sm leading-7">
    <b>{link && <Link className="ink-link" prefetch={false} href={companyUrl(r.ticker)}>{r.ticker} · </Link>}
    {methodNames[r.route]}暂停</b>　{r.reasons.join('；')}</li>)}</ul>;
}

export function Basis({ row }: { row: QuoteBasis }) {
  return <p className="micro">总股本 {number(row.total_shares, 0)} 股 · 财报 {row.financial_currency}
    {row.fx && <> · 1 {row.fx.from_currency} = {row.fx.fx_rate} {row.currency}（{row.fx.fx_date}，{row.fx.fx_source}）</>}</p>;
}

export function quote(n: number | null, ccy: string) {
  return n == null ? '—' : `${n.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 6})} ${ccy}`;
}

export function Interval({ item, currency }: { item: RoutePrice; currency: string }) {
  return <div className="interval">
    <div className="flex items-center justify-between gap-2 flex-wrap">
      <strong>{methodNames[item.route]}</strong>
      <span className={item.meets_policy ? 'stamp green' : 'stamp gold'}>{item.meets_policy ? '达到折价线' : '等待价格'}</span>
    </div>
    <dl><div><dt>每股价值区间 · {currency}</dt><dd>{number(item.low)} – {number(item.high)}</dd></div>
      <div><dt>下限折价</dt><dd>{percent(item.margin, false, '%', 1)}</dd></div>
      <div><dt>复看价 · {currency}</dt><dd>{number(item.revisit)}</dd></div></dl>
  </div>;
}

export const unitName: Record<string,string> = {
  UNIT: '元', THOUSAND: '千元', TEN_THOUSAND: '万元', MILLION: '百万元', HUNDRED_MILLION: '亿元',
};
export function Citation({ source: s }: { source: Source }) {
  return <div className="citation">
    <a className="ink-link" href={s.url} target="_blank" rel="noreferrer noopener">{s.title} <ExternalLink size={13} /></a>
    <p>{s.locator}</p>
    <p className="micro">{({ COMPANY_CLAIM: '公司称', DISCLOSURE: '法定或官方披露', COUNTERPARTY: '交叉证据' })[s.attribution]}
      {' · '}{s.publisher} · 期间至 {s.period_end} · 披露 {s.disclosed_on} · {s.currency} / {unitName[s.unit]}</p>
    <code className="hash">SHA-256　{s.sha256}</code>
  </div>;
}
