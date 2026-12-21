'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import {
  Activity, ArrowLeft, ChevronDown, Database, Download, Printer, Scale, ShieldAlert,
} from 'lucide-react';
import {
  AsOf, Empty, ExcellenceBadge, LoadError, Loading, Mark, Money, TrackLabel, TrendBadge,
} from '@/components/Common';
import { TrendMetrics } from '@/components/TrendMetrics';
import { issuerUrl, profileUrl, useCompany, validTicker } from '@/lib/data';
import { markets, number } from '@/lib/format';
import type { CompanyData, PublicIssuer } from '@/lib/types';
import { ExcellenceEvidence, Research } from './Research';
import { ValuationSections } from './Valuation';

export function CompanySheet() {
  const id = useSearchParams().get('id')?.trim().toUpperCase();
  if (!id || !validTicker(id)) {
    return (
      <div className="panel">
        <Empty title={id ? '公司代码格式不正确，请保留交易所后缀。' : '请选择要查看的公司。'}>
          <Link href="/universe/" className="btn">打开全市场目录</Link>
        </Empty>
      </div>
    );
  }
  return <Profile id={id} />;
}

function Profile({ id }: { id: string }) {
  const { data, error, retry } = useCompany(id);
  useEffect(() => {
    if (data) document.title = `${data.pointer.issuer_name} ${data.pointer.ticker} · 公司一页纸 · QuantBee 量化蜂`;
  }, [data]);
  return (
    <>
      <div className="sheet-toolbar mb-6 flex items-center justify-between gap-3">
        <Link href="/universe/" prefetch={false} className="text-link"><ArrowLeft size={16} />全市场目录</Link>
        {data && (
          <div className="flex gap-3">
            <a className="text-link" href={profileUrl(id)} download={`${id}.json`}><Download size={15} />下载证券指针</a>
            <a className="text-link" href={issuerUrl(data.pointer.public_profile)} download={`${data.pointer.public_profile}.json`}>
              <Download size={15} />下载完整档案
            </a>
            <button className="text-link" onClick={() => window.print()}><Printer size={15} />打印</button>
          </div>
        )}
      </div>
      {error ? <LoadError message={`无法读取 ${id} 档案，请检查代码或返回目录。`} retry={retry} />
        : !data ? <Loading label="正在读取公司档案" /> : <Sheet pointer={data.pointer} issuer={data.issuer} />}
    </>
  );
}

function Sheet({ pointer, issuer }: { pointer: CompanyData['pointer']; issuer: CompanyData['issuer'] }) {
  const security = issuer.valuations.find(v => v.ticker === pointer.ticker);
  const latest = issuer.financials.at(-1);
  return (
    <article className="company-sheet">
      <header className="profile-header">
        <div className="flex min-w-0 items-center gap-3.5">
          <Mark company={{ name: issuer.name, ticker: pointer.ticker }} size={54} />
          <div>
            <div className="flex flex-wrap items-baseline gap-x-3">
              <h1 className="page-title">{issuer.name}</h1>
              <span className="text-base font-medium text-muted">{pointer.ticker}</span>
            </div>
            <p className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-secondary">
              {markets[pointer.market]} · {issuer.sector} · <TrackLabel track={pointer.track} />
              {issuer.securities.length > 1 && (
                <span className="text-muted">（同一公司，共 {issuer.securities.length} 个上市地点，各自单独估值）</span>
              )}
            </p>
          </div>
        </div>
        <div className="text-muted"><AsOf date={pointer.price_date} /></div>
      </header>
      <dl className="quote-strip panel">
        <div><dt>最新价</dt><dd>{number(pointer.price)} <span className="unit">{pointer.currency}</span></dd></div>
        <div><dt>总股本</dt><dd>{pointer.shares_outstanding == null ? '—' : number(pointer.shares_outstanding, 0)} <span className="unit">股</span></dd></div>
        <div><dt>当前市值</dt><dd><Money value={pointer.market_cap} currency={pointer.currency} /></dd></div>
        <div><dt>财报期</dt><dd>{latest?.period_end ?? issuer.trend_signals.current_period ?? '—'}</dd></div>
      </dl>
      {issuer.disputed.active && (
        <section className="sheet-panel flex flex-wrap items-center gap-3 rounded-xl bg-[#fde8e9] px-5 py-4 text-sm text-loss" aria-label="研究争议">
          <ShieldAlert size={18} />
          <span className="min-w-0 grow leading-relaxed">{issuer.disputed.reason || '该公司的研究存在未解决的实质分歧。'}</span>
          <span className="inline-flex items-center gap-1.5 text-[13px]"><Scale size={15} />各方结论均完整保留于下方，未被删除或平均。</span>
        </section>
      )}
      <div className="grid gap-5 lg:grid-cols-2">
        <ValuationSections security={security} issuer={issuer} />
      </div>
      <Research issuer={issuer} />
      <ExcellenceEvidence issuer={issuer} />
      <section className="sheet-panel panel">
        <div className="sheet-heading"><h2><Activity />经营边际</h2><TrendBadge trend={issuer.marginal_trend} /></div>
        <TrendMetrics company={issuer} />
      </section>
      <DataQuality issuer={issuer} />
    </article>
  );
}

function DataQuality({ issuer }: { issuer: PublicIssuer }) {
  const { warnings = [], gaps = [], sources, synced_at } = issuer.data_quality;
  return (
    <section className="sheet-panel panel">
      <div className="sheet-heading">
        <h2><Database />数据质量</h2>
        {synced_at && <span className="text-xs text-muted">同步于 {synced_at.slice(0, 10)}</span>}
      </div>
      <p className="text-[13px] leading-relaxed text-secondary">{gaps.length ? `数据缺口：${gaps.join(' ')}` : '未记录数据缺口。'}</p>
      <details className="sources">
        <summary>口径说明与数据来源（{warnings.length} 条说明）<ChevronDown size={15} /></summary>
        <ul className="list-disc space-y-1 pl-4">{warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
        <p className="mt-2">同步来源：{sources.join('、') || '—'}</p>
      </details>
    </section>
  );
}
