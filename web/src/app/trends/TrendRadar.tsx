'use client';

import { useState } from 'react';
import Link from 'next/link';
import { ArrowRight, Info, TrendingDown, TrendingUp } from 'lucide-react';
import { CompanyLink, Empty, LoadError, Loading, Mark, PageHeading, Pagination } from '@/components/Common';
import { TrendMetrics } from '@/components/TrendMetrics';
import { flatten, useCompany, useIndex } from '@/lib/data';
import { companyUrl, number } from '@/lib/format';
import type { Entry } from '@/lib/types';

export function TrendRadar() {
  const { data, error, retry } = useIndex();
  if (error) return <LoadError retry={retry} />;
  if (!data) return <Loading />;
  const counts = data.counts.by_trend ?? {};
  const rows = flatten(data);
  return (
    <>
      <PageHeading title="经营边际雷达" date={data.as_of}
        caption="比较相邻财年的现金流、营运资本占用与增量回报。" />
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <TrendColumn improving rows={rows.filter(c => c.marginal_trend === 'IMPROVING')} />
        <TrendColumn improving={false} rows={rows.filter(c => c.marginal_trend === 'DETERIORATING')} />
      </div>
      <p className="mt-5 flex items-start gap-2 text-[13px] leading-relaxed text-muted">
        <Info className="mt-0.5" size={15} />
        <span>仅列出通过质量闸门且经营变好或变差的公司。另有 {number(counts.STABLE ?? 0, 0)} 家走平、{number(counts.INSUFFICIENT_DATA ?? 0, 0)} 家数据不足、{number(counts.NOT_EVALUATED ?? 0, 0)} 家被质量闸门跳过。pp 表示百分点。判断只来自财报，不是研究结论。</span>
      </p>
    </>
  );
}

function TrendColumn({ rows, improving }: { rows: Entry[]; improving: boolean }) {
  const [page, setPage] = useState(1);
  const size = 6;
  const Icon = improving ? TrendingUp : TrendingDown;
  const title = improving ? '正在变好' : '开始变差';
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3">
      <h2 className={`flex items-center gap-2 rounded-xl px-5 py-3.5 text-lg font-semibold ${improving ? 'bg-[#dff4ed] text-gain' : 'bg-[#fde8e9] text-loss'}`}>
        <Icon size={22} />{title}<span className="ml-auto text-sm font-medium">{number(rows.length, 0)} 家</span>
      </h2>
      {rows.length === 0 && <div className="panel"><Empty title={`暂无${title}的公司`} /></div>}
      {rows.slice((page - 1) * size, page * size).map(c => <TrendCard key={c.ticker} entry={c} />)}
      {rows.length > size && (
        <Pagination total={rows.length} page={page} pageSize={size}
          onPage={p => { setPage(p); window.scrollTo(0, 0); }} />
      )}
    </section>
  );
}

function TrendCard({ entry }: { entry: Entry }) {
  // The lightweight index omits working capital and financial currency. Read
  // those fields from the visible profiles instead of guessing from quotes.
  const { data, error, retry } = useCompany(entry.ticker);
  return (
    <article className="panel p-4 sm:p-6">
      <div className="mb-5 flex items-center gap-3">
        <Mark company={entry} />
        <div className="min-w-0">
          <h3 className="text-lg"><CompanyLink company={entry} /></h3>
          <div className="mt-1 truncate text-xs text-muted">{entry.ticker} · {entry.sector}</div>
        </div>
        <Link href={companyUrl(entry.ticker)} prefetch={false} className="text-link ml-auto" aria-label={`查看${entry.name}详情`}>
          查看详情 <ArrowRight size={15} />
        </Link>
      </div>
      {error ? <LoadError retry={retry} message="无法读取经营指标。" />
        : data ? <TrendMetrics company={data.issuer} /> : <Loading label="正在读取财报指标" />}
    </article>
  );
}
