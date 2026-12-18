'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Activity, ArrowLeft, Download, Printer } from 'lucide-react';
import {
  AsOf, Empty, LoadError, Loading, Mark, Money, TrackLabel, TrendBadge,
} from '@/components/Common';
import { TrendMetrics } from '@/components/TrendMetrics';
import { profileUrl, useCompany, validTicker } from '@/lib/data';
import { markets, number } from '@/lib/format';
import type { Company } from '@/lib/types';
import { Valuation } from './Valuation';
import { Evidence, Research } from './Research';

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
    if (data) document.title = `${data.name} ${data.ticker} · 公司一页纸 · QuantBee 量化蜂`;
  }, [data]);
  return (
    <>
      <div className="sheet-toolbar mb-6 flex items-center justify-between gap-3">
        <Link href="/universe/" prefetch={false} className="text-link"><ArrowLeft size={16} />全市场目录</Link>
        {data && (
          <div className="flex gap-3">
            <a className="text-link" href={profileUrl(id)} download={`${id}.json`}><Download size={15} />下载档案</a>
            <button className="text-link" onClick={() => window.print()}><Printer size={15} />打印</button>
          </div>
        )}
      </div>
      {error ? <LoadError message={`无法读取 ${id} 档案，请检查代码或返回目录。`} retry={retry} />
        : !data ? <Loading label="正在读取公司档案" /> : <Sheet company={data} />}
    </>
  );
}

function Sheet({ company: c }: { company: Company }) {
  return (
    <article className="company-sheet">
      <header className="profile-header">
        <div className="flex min-w-0 items-center gap-3.5">
          <Mark company={c} size={54} />
          <div>
            <div className="flex flex-wrap items-baseline gap-x-3">
              <h1 className="page-title">{c.name}</h1><span className="text-base font-medium text-muted">{c.ticker}</span>
            </div>
            <p className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-secondary">
              {markets[c.market]} · {c.sector} · <TrackLabel track={c.track} />
            </p>
          </div>
        </div>
        <div className="text-muted"><AsOf date={c.price_date} /></div>
      </header>
      <dl className="quote-strip panel">
        <div><dt>最新价</dt><dd>{number(c.price)} <span className="unit">{c.currency}</span></dd></div>
        <div><dt>总股本</dt><dd>{c.shares_outstanding == null ? '—' : number(c.shares_outstanding, 0)} <span className="unit">股</span></dd></div>
        <div><dt>当前市值</dt><dd><Money value={c.market_cap} currency={c.currency} /></dd></div>
        <div><dt>财报期</dt><dd>{c.filing_period ?? c.valuation_inputs.period ?? c.trend_signals.current_period ?? '—'}</dd></div>
      </dl>
      <Valuation company={c} />
      <Research company={c} />
      <section className="sheet-panel panel">
        <div className="sheet-heading"><h2><Activity />经营边际</h2><TrendBadge trend={c.marginal_trend} /></div>
        <TrendMetrics company={c} />
      </section>
      <Evidence company={c} />
    </article>
  );
}
