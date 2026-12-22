'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import {
  Activity, ArrowLeft, ChevronDown, Compass, Database, Download, ExternalLink, FileSearch,
  Printer, Scale, ShieldAlert, ShieldCheck,
} from 'lucide-react';
import {
  AsOf, Empty, ExcellenceBadge, LoadError, Loading, Mark, Money, TrackLabel, TrendBadge,
} from '@/components/Common';
import { TrendMetrics } from '@/components/TrendMetrics';
import { issuerUrl, profileUrl, useCompany, validTicker } from '@/lib/data';
import { markets, number, percent } from '@/lib/format';
import type { CompanyData, LatestScan, PublicIssuer, ScanStatus } from '@/lib/types';
import { ExcellenceEvidence, Research } from './Research';
import { CuratedSection } from './CuratedSection';
import { ValuationSections } from './Valuation';

const scanBadges: Record<ScanStatus, { label: string; badge: string }> = {
  SKIP: { label: '快速略过', badge: 'bg-canvas text-muted' },
  INSUFFICIENT_DATA: { label: '资料不足', badge: 'bg-[#fdf3dc] text-[#8b5b00]' },
  TO_DEEP_DIVE: { label: '待深挖 · 未独立复核', badge: 'bg-[#e6f7f2] text-[#0b6b53]' },
  PENDING_REVIEW: { label: '待复核', badge: 'bg-[#eef2ff] text-[#35469c]' },
  REVIEWED: { label: '复核通过', badge: 'bg-gain-soft text-gain' },
};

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
      {issuer.latest_scan && <ScanSection scan={issuer.latest_scan} reviewed={issuer.research_status === 'RESEARCHED'} />}
      <QualityGatePanel issuer={issuer} />
      <div className="grid gap-5 lg:grid-cols-2">
        <ValuationSections security={security} issuer={issuer} />
      </div>
      {issuer.curated && <CuratedSection curated={issuer.curated} activeTicker={pointer.ticker} />}
      <Research issuer={issuer} />
      <ExcellenceEvidence issuer={issuer} />
      <section className="sheet-panel panel">
        <div className="sheet-heading"><h2><Activity />经营边际</h2><TrendBadge trend={issuer.marginal_trend} /></div>
        {issuer.marginal_trend === 'NOT_EVALUATED'
          ? <p className="text-sm leading-relaxed text-muted">{issuer.quality_gate.summary}</p>
          : <TrendMetrics company={issuer} />}
      </section>
      <DataQuality issuer={issuer} />
    </article>
  );
}

function ScanSection({ scan, reviewed }: { scan: LatestScan; reviewed: boolean }) {
  const st = scanBadges[scan.status];
  return (
    <section className="sheet-panel panel" aria-label="商业翻查与初研记录">
      <div className="sheet-heading">
        <h2><Compass />商业翻查与初研记录</h2>
        <div className="flex flex-wrap items-center gap-2">
          <span className={`badge ${st.badge}`}>{st.label}</span>
          <span className="text-xs text-muted">{scan.scanned_on} · {scan.round_id}</span>
        </div>
      </div>

      {!reviewed && (
        <p className="mb-3 rounded-lg bg-[#fdf3dc] px-3.5 py-2 text-xs font-medium text-[#8b5b00]">
          未经独立复核，不标成已确认的好生意（以下判断与原文定位来自 {scan.agent} 逐家翻查记录）。
        </p>
      )}

      <p className="text-sm leading-relaxed text-ink">{scan.summary}</p>

      {(scan.why_overlooked || scan.how_it_makes_money || scan.biggest_risk) && (
        <dl className="mt-4 grid gap-3 rounded-xl bg-canvas/50 p-4 text-[13px] leading-relaxed md:grid-cols-3">
          <div>
            <dt className="font-semibold text-ink">为什么容易被忽略</dt>
            <dd className="mt-1 text-secondary">{scan.why_overlooked || '—'}</dd>
          </div>
          <div>
            <dt className="font-semibold text-ink">它靠什么持续赚钱</dt>
            <dd className="mt-1 text-secondary">{scan.how_it_makes_money || '—'}</dd>
          </div>
          <div>
            <dt className="font-semibold text-loss">最强反证 / 最可能看错什么</dt>
            <dd className="mt-1 text-secondary">{scan.biggest_risk || '—'}</dd>
          </div>
        </dl>
      )}

      <div className="mt-4 border-t border-line pt-3">
        <p className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-secondary">
          <FileSearch size={14} />一手披露原文定位
        </p>
        <ul className="space-y-1.5 text-xs text-secondary">
          {scan.evidence_refs.map((ref, idx) => (
            <li key={idx} className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
              {ref.url ? (
                <a href={ref.url} target="_blank" rel="noopener noreferrer" className="text-link inline-flex items-center gap-1">
                  {ref.title}<ExternalLink size={12} />
                </a>
              ) : (
                <strong className="text-ink">{ref.title}</strong>
              )}
              <span className="text-muted">定位：{ref.locator}</span>
              <span className="text-muted">披露日：{ref.disclosed_on}</span>
              {ref.note && <span className="text-muted">({ref.note})</span>}
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-3 flex justify-end text-xs">
        <Link href="/scans/" prefetch={false} className="text-link">查看完整 A→Z 翻查台账与断点 →</Link>
      </div>
    </section>
  );
}

function QualityGatePanel({ issuer }: { issuer: PublicIssuer }) {
  const gate = issuer.quality_gate;
  const passed = gate.status === 'PASS';
  const failed = gate.status === 'FAIL';
  const Icon = passed ? ShieldCheck : ShieldAlert;
  const metrics = gate.metrics;
  return (
    <section className="sheet-panel panel" aria-label="商业质量前置闸门">
      <div className="sheet-heading">
        <h2><Icon />商业质量前置闸门</h2>
        <b className={passed ? 'text-gain' : failed ? 'text-loss' : 'text-secondary'}>
          {passed ? 'PASS · 好生意' : failed ? 'FAIL · 差生意极速跳过' : 'INSUFFICIENT_DATA · 证据不足'}
        </b>
      </div>
      <p className="text-[13px] leading-relaxed text-secondary">{gate.summary}</p>
      <dl className="assumption-grid mt-4">
        <div><dt>观察窗口</dt><dd>{gate.periods.join(' / ') || '—'}</dd></div>
        <div><dt>累计 OCF / 净利润</dt><dd>{percent(metrics.ocf_to_net_income as number | null)}</dd></div>
        <div><dt>累计自由现金流</dt><dd><Money value={metrics.cumulative_fcf as number | null} currency={issuer.financial_currency ?? issuer.securities[0]?.currency ?? 'CNY'} /></dd></div>
        <div><dt>平均 {String(metrics.return_metric ?? 'ROIC / ROE')}</dt><dd>{percent(metrics.average_returns as number | null)}</dd></div>
      </dl>
      {gate.reasons.length > 0 && (
        <ul className="mt-4 list-disc space-y-1 pl-5 text-[13px] text-loss">
          {gate.reasons.map((reason, i) => <li key={`${reason.code}-${i}`}>{reason.detail}</li>)}
        </ul>
      )}
      {gate.gaps.length > 0 && <p className="mt-3 text-xs leading-relaxed text-muted">缺口：{gate.gaps.join('；')}</p>}
      <p className="mt-3 text-xs text-muted">
        闸门只做数学初筛，不是投资结论。港股扣非字段缺失时，指标中显式标注 reported_net_income_proxy。
      </p>
    </section>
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
