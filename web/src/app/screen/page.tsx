'use client';

import { useMemo, useState } from 'react';
import Link from 'next/link';
import {
  Activity, ArrowDownWideNarrow, ArrowRight, ArrowUpWideNarrow, CircleHelp,
  LayoutGrid, List, ShieldAlert,
} from 'lucide-react';
import { flatten, useCompany, useIndex } from '@/lib/data';
import { companyUrl, margin, notApplicable, number, percent, qualitySkipped, tone, tracks, trends, valuationIssue } from '@/lib/format';
import type { Entry, MarketIndex, Track } from '@/lib/types';
import { CashFlowChart } from '@/components/CashFlowChart';
import {
  CompanyLink, Empty, LoadError, Loading, Mark, Money, Pagination, ResearchStatus,
  Select, TrackLabel, TrendBadge,
} from '@/components/Common';
import { CompanyTable } from '@/components/CompanyTable';
import { RadarBanner, ThresholdNote } from '@/components/RadarBanner';
import '../radar.css';

export default function ScreenPage() {
  const { data, error, retry } = useIndex();
  if (error) return <LoadError retry={retry} />;
  if (!data) return <Loading />;
  return <Radar index={data} />;
}

function Radar({ index }: { index: MarketIndex }) {
  const [track, setTrack] = useState<Track | ''>('');
  const [quality, setQuality] = useState('PASS');
  const [trend, setTrend] = useState('');
  const [sort, setSort] = useState('desc');
  const [table, setTable] = useState(false);
  const [page, setPage] = useState(1);
  const pageSize = table ? 20 : 10;
  const results = useMemo(() => flatten(index)
    .filter(c => (!quality || c.quality_gate.status === quality)
      && (!track || c.track === track) && (!trend || c.marginal_trend === trend))
    .sort((a, b) => {
      const byTicker = a.ticker.localeCompare(b.ticker);
      if (sort === 'ticker') return byTicker;
      const left = margin(a);
      const right = margin(b);
      if (left == null || right == null) return Number(left == null) - Number(right == null) || byTicker;
      return (sort === 'desc' ? right - left : left - right) || byTicker;
    }), [index, quality, track, trend, sort]);
  const excluded = index.companies.filter(i => !i.recommendable).length;
  const visible = results.slice((page - 1) * pageSize, page * pageSize);

  return (
    <>
      <RadarBanner index={index} />
      <div className="panel mt-4 px-5 py-3.5 text-[13px] leading-relaxed text-secondary">
        <strong className="text-ink">层 A · 数学初筛 · 仅供候选发现 · 非研究结论 · 非推荐：</strong>
        本页按单日快照与自动化公式（<code className="rounded bg-canvas px-1">qb-quality-gate-v3</code> + <code className="rounded bg-canvas px-1">qb-dcf-v2</code>）过滤候选，
        已屏蔽薄净利率、盈利塌陷与负营运资本占款畸变；任何买/卖判断请回到
        <Link href="/cases/" prefetch={false} className="text-link mx-1">定性深度案例</Link>
        与<Link href="/tasks/" prefetch={false} className="text-link mx-1">已复核研究</Link>。
      </div>
      <div className="radar-toolbar">
        <div className="segmented track-controls" role="group" aria-label="赛道类型">
          <button aria-pressed={!track} onClick={() => { setTrack(''); setPage(1); }}>全部赛道</button>
          {(Object.keys(tracks) as Track[]).map(t => (
            <button key={t} onClick={() => { setTrack(t); setPage(1); }} aria-pressed={track === t}>
              <TrackLabel track={t} />
            </button>
          ))}
        </div>
        <Select label="商业质量" value={quality} icon={ShieldAlert}
          onChange={v => { setQuality(v); setPage(1); }} className="quality-select">
          <option value="PASS">仅看好生意</option>
          <option value="FAIL">差生意 · 已跳过</option>
          <option value="INSUFFICIENT_DATA">质量证据不足</option>
          <option value="">全部质量状态</option>
        </Select>
        <Select label="经营趋势" value={trend} icon={Activity}
          onChange={v => { setTrend(v); setPage(1); }} className="trend-select">
          <option value="">全部趋势</option>
          {Object.entries(trends).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </Select>
        <span className="result-count" aria-live="polite">共 {number(results.length, 0)} 家</span>
        <Select label="排序方式" value={sort} icon={sort === 'desc' ? ArrowDownWideNarrow : ArrowUpWideNarrow}
          onChange={v => { setSort(v); setPage(1); }} className="sort-select">
          <option value="desc">初筛折价降序</option>
          <option value="asc">初筛折价升序</option>
          <option value="ticker">公司代码升序</option>
        </Select>
        <div className="segmented view-controls" role="group" aria-label="显示方式">
          <button aria-label="卡片视图" title="卡片视图" aria-pressed={!table} onClick={() => { setTable(false); setPage(1); }}><LayoutGrid size={17} /></button>
          <button aria-label="列表视图" title="列表视图" aria-pressed={table} onClick={() => { setTable(true); setPage(1); }}><List size={19} /></button>
        </div>
      </div>
      {visible.length === 0 ? (
        <div className="panel">
          <Empty title="没有符合条件的公司">
            <button className="btn" onClick={() => { setTrack(''); setQuality('PASS'); setTrend(''); setPage(1); }}>清空筛选</button>
          </Empty>
        </div>
      ) : table ? (
        <div className="panel overflow-x-auto">
          <CompanyTable rows={visible} threshold={index.thresholds.deep_value} />
        </div>
      ) : (
        <div className="radar-grid">
          {visible.map(c => <RadarCard key={c.ticker} company={c} />)}
        </div>
      )}
      {results.length > pageSize && (
        <div className="mt-5">
          <Pagination page={page} total={results.length} pageSize={pageSize}
            onPage={p => { setPage(p); window.scrollTo(0, 0); }} />
        </div>
      )}
      <div className="mt-5">
        <ThresholdNote threshold={index.thresholds.deep_value} />
        {excluded > 0 && (
          <p className="mt-2 flex items-center gap-2 text-[13px] leading-relaxed text-muted">
            <ShieldAlert size={15} className="shrink-0 text-[#e5604c]" />
            另有 {number(excluded, 0)} 家公司的研究存在未解决的实质分歧，已从本页移除；各方结论均完整保留在公司页。
          </p>
        )}
      </div>
    </>
  );
}

function RadarCard({ company: c }: { company: Entry }) {
  const { data, error, retry } = useCompany(c.ticker);
  const discount = margin(c);
  const issue = valuationIssue(c);
  const excluded = notApplicable(c) || qualitySkipped(c);
  const screenOnly = c.research_status === 'UNRESEARCHED' || c.research_margin_of_safety == null;
  return (
    <article className="panel radar-card" aria-label={c.name}>
      <div className="flex items-center gap-3">
        <Mark company={c} size={46} />
        <div className="min-w-0 grow">
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <h2 className="company-name"><CompanyLink company={c} /></h2>
            <span className="track-label"><TrackLabel track={c.track} /></span>
          </div>
          <div className="company-meta">
            <span>{c.ticker}</span>
            <span className="truncate" title={c.sector}>{c.sector}</span>
            <ResearchStatus status={c.research_status} />
          </div>
        </div>
        <TrendBadge trend={c.marginal_trend} />
      </div>
      <div className="card-overview">
        <div>
          <div className="flex items-center gap-1.5 text-[13px] text-muted">
            初筛安全边际
            <span className="formula-hint" tabIndex={0} aria-label="折价率 = 1 − 当前市值 ÷ 保守估值">
              <CircleHelp size={14} />
              <span role="tooltip">折价率 = 1 − 当前市值 ÷ 保守估值</span>
            </span>
          </div>
          {discount == null ? (
            <p className="mt-2 text-lg font-semibold text-secondary">
              {qualitySkipped(c) ? '差生意 · 已跳过' : excluded ? '估值不适用' : '数据不足'}
            </p>
          ) : <p className={`discount ${tone(discount)}`}>{percent(discount, true)}</p>}
          <p className="mt-1 text-xs text-muted">
            {screenOnly ? '数学初筛 · 非研究结论' : `已复核研究折价 ${percent(c.research_margin_of_safety, true)}`}
          </p>
        </div>
        {data ? <CashFlowChart company={data.issuer} /> : error ? (
          <button className="chart-placeholder" onClick={retry}>经营现金流读取失败，点击重试</button>
        ) : <div className="chart-placeholder animate-pulse bg-canvas" aria-label="正在读取现金流" />}
      </div>
      <dl className="valuation-numbers">
        <div><dt>当前市值</dt><dd><Money value={c.market_cap} currency={c.currency} /></dd></div>
        {excluded ? <div className="col-span-2"><dt>不适用原因</dt><dd className="issue-text">{issue}</dd></div> : <>
          <div><dt>保守估值</dt><dd><Money value={c.conservative_dcf} currency={c.currency} /></dd></div>
          <div><dt>基准估值 · 毛利率</dt><dd><Money value={c.base_dcf} currency={c.currency} /><span className="metric-note">毛利率 {percent(c.latest_gross_margin)}</span></dd></div>
        </>}
      </dl>
      {issue && !excluded && <p className="mb-4 text-[13px] text-muted">无法计算安全边际：{issue}</p>}
      <div className="card-footer">
        <span className="inline-flex shrink-0 items-center gap-1.5 font-medium text-secondary"><ShieldAlert size={16} />核心反证</span>
        <span className="line-clamp-2 min-w-0 text-muted" title={c.kill_switch}>{c.kill_switch || '暂未记录'}</span>
        <Link prefetch={false} className="text-link ml-auto" href={companyUrl(c.ticker)} aria-label={`查看${c.name}详情`}>
          查看详情 <ArrowRight size={15} />
        </Link>
      </div>
    </article>
  );
}
