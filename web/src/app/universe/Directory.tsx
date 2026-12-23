'use client';

import { useMemo, useState } from 'react';
import { RotateCcw, Search, X } from 'lucide-react';
import { Empty, LoadError, Loading, PageHeading, Pagination, Select } from '@/components/Common';
import { CompanyTable } from '@/components/CompanyTable';
import { flatten, useIndex } from '@/lib/data';
import { markets, matches, number, reasonText, research } from '@/lib/format';
import type { MarketIndex } from '@/lib/types';

const noFilters = { query: '', market: '', status: '', sector: '', quality: '', reason: '' };

export function Directory() {
  const { data, error, retry } = useIndex();
  if (error) return <LoadError retry={retry} />;
  return data ? <MarketTable index={data} /> : <Loading />;
}

function MarketTable({ index }: { index: MarketIndex }) {
  const { counts, thresholds, as_of } = index;
  const companies = flatten(index);
  const [filters, setFilters] = useState(noFilters);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const { query, market, status, sector, quality, reason } = filters;
  const sectors = useMemo(() => Array.from(new Set(companies.map(c => c.sector)))
    .sort((a, b) => a.localeCompare(b, 'zh-CN')), [companies]);
  const reasons = useMemo(() => Array.from(new Set(companies.map(c => c.screening_reason))), [companies]);
  const results = useMemo(() => companies.filter(c =>
    (!query || matches(c, query)) && (!market || c.market === market) &&
    (!status || c.research_status === status) && (!sector || c.sector === sector) &&
    (!quality || c.quality_gate.status === quality) &&
    (!reason || c.screening_reason === reason)), [companies, query, market, status, sector, quality, reason]);

  function change(next: Partial<typeof noFilters>) {
    setFilters(previous => ({ ...previous, ...next }));
    setPage(1);
  }

  return (
    <>
      <PageHeading title="全市场目录" date={as_of} caption={
        <span className="flex flex-wrap gap-x-5 gap-y-1">
          <span>覆盖 <strong className="text-ink">{number(counts.issuers, 0)}</strong> 家发行主体</span>
          <span>{number(counts.securities, 0)} 只证券</span>
          <span>沪深 A 股 {number(counts.by_market?.A_SHARE ?? 0, 0)} 只</span>
          <span>港股通 {number(counts.by_market?.HK_CONNECT ?? 0, 0)} 只</span>
        </span>
      } />
      <section className="panel mb-5 grid gap-3 p-4 text-sm sm:grid-cols-3 sm:p-5" aria-label="商业质量漏斗">
        <div className="rounded-lg bg-gain-soft px-4 py-3 text-gain">
          <div className="text-xs">通过质量闸门</div>
          <strong className="text-2xl">{number(counts.quality_pass ?? 0, 0)}</strong> 家
        </div>
        <div className="rounded-lg bg-loss-soft px-4 py-3 text-loss">
          <div className="text-xs">差生意极速跳过</div>
          <strong className="text-2xl">{number(counts.quality_failed ?? 0, 0)}</strong> 家
        </div>
        <div className="rounded-lg bg-canvas px-4 py-3 text-secondary">
          <div className="text-xs">质量证据不足</div>
          <strong className="text-2xl">{number(counts.quality_insufficient_data ?? 0, 0)}</strong> 家
        </div>
        <div className="text-xs leading-relaxed text-muted sm:col-span-3">
          淘汰原因（可多选命中）：
          {Object.entries(counts.quality_skip_reasons ?? {}).map(([code, count]) => (
            <span key={code} className="mr-3 inline-flex gap-1">
              <span className="rounded bg-[#fff0f0] px-1.5 py-0.5 text-loss">{reasonText(code, thresholds.deep_value)}</span>
              {number(count, 0)}
            </span>
          ))}
          {!Object.keys(counts.quality_skip_reasons ?? {}).length && '无'}
        </div>
      </section>
      <section className="panel overflow-hidden" aria-label="公司目录">
        <div className="grid grid-cols-2 gap-3 border-b border-line p-4 sm:p-6 md:grid-cols-4 lg:grid-cols-[1.8fr_1fr_1.1fr_1fr_1.05fr_1.35fr_auto]">
          <div className="input-box col-span-2 lg:col-span-1">
            <Search size={17} />
            <input aria-label="搜索代码或名称" value={query} placeholder="搜索代码或公司名称"
              onChange={e => change({ query: e.target.value })} />
            {query && <button aria-label="清除搜索" onClick={() => change({ query: '' })}><X size={16} /></button>}
          </div>
          <Select label="市场" value={market} onChange={market => change({ market })}>
            <option value="">全部市场</option>
            {Object.entries(markets).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <Select label="研究状态" value={status} onChange={status => change({ status })}>
            <option value="">研究状态</option>
            {Object.entries(research).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </Select>
          <Select label="行业" value={sector} onChange={sector => change({ sector })}>
            <option value="">全部行业</option>
            {sectors.map(s => <option key={s} value={s}>{s}</option>)}
          </Select>
          <Select label="商业质量" value={quality} onChange={quality => change({ quality })}>
            <option value="">全部质量状态</option>
            <option value="PASS">通过 · 好生意</option>
            <option value="FAIL">淘汰 · 差生意</option>
            <option value="INSUFFICIENT_DATA">证据不足</option>
          </Select>
          <Select label="未入选原因" value={reason} onChange={reason => change({ reason })} className="md:col-span-2 lg:col-span-1">
            <option value="">未入选原因</option>
            {reasons.map(r => <option key={r} value={r}>{reasonText(r, thresholds.deep_value)}</option>)}
          </Select>
          <button className="btn col-span-2 text-secondary md:col-span-1" onClick={() => change(noFilters)}
            disabled={!Object.values(filters).some(Boolean)}><RotateCcw size={15} />重置</button>
        </div>
        {results.length ? (
          <div className="overflow-x-auto">
            <CompanyTable rows={results.slice((page - 1) * size, page * size)} directory threshold={thresholds.deep_value} />
          </div>
        ) : (
          <Empty title="未找到符合条件的公司">
            <button className="btn" onClick={() => change(noFilters)}>清空筛选</button>
          </Empty>
        )}
        <div className="border-t border-line p-4 sm:px-6">
          <Pagination page={page} total={results.length} pageSize={size}
            onPage={p => { setPage(p); window.scrollTo(0, 0); }}
            onSize={n => { setPage(1); setSize(n); window.scrollTo(0, 0); }} />
        </div>
      </section>
    </>
  );
}
