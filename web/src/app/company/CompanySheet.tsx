'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import {
  Activity, ArrowLeft, ChevronDown, Compass, Database, Download, ExternalLink, FileSearch,
  Printer, Scale, Shield, ShieldAlert, ShieldCheck, Wallet,
} from 'lucide-react';
import {
  Empty, ExcellenceBadge, LoadError, Loading, Mark, Money, TrendBadge,
} from '@/components/Common';
import { TrendMetrics } from '@/components/TrendMetrics';
import { issuerUrl, profileUrl, useCompany, validTicker } from '@/lib/data';
import { amount, companyUrl, markets, number, percent } from '@/lib/format';
import type {
  CompanyData, LatestScan, MoatJudgement, MoatStatus, MoatTrend, PublicIssuer,
  ScanStatus, ScenarioBand, ValuationJudgement, ValuationVerdict,
} from '@/lib/types';
import { ExcellenceEvidence, Research } from './Research';
import { CuratedSection } from './CuratedSection';
import { ValuationSections } from './Valuation';
import { CompanyDossier } from './Dossier';
import { Broken, useRelease } from '@/components/Desk';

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
  const status = useRelease();
  useEffect(() => {
    if (data) document.title = `${data.pointer.issuer_name} ${data.pointer.ticker} · 公司一页纸 · QuantBee 量化蜂`;
  }, [data]);
  if (data && data.issuer.dossier.as_of !== status.as_of) return <Broken retry={retry} />;
  return (
    <>
      <div className="sheet-toolbar mb-6 flex items-center justify-between gap-3 flex-wrap">
        <Link href="/universe/" prefetch={false} className="text-link"><ArrowLeft size={16} />全市场目录</Link>
        {data && (
          <div className="flex gap-3 flex-wrap">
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
  return (
    <article key={pointer.ticker} className="company-sheet">
      <header className="profile-header">
        <div className="flex min-w-0 items-center gap-3.5">
          <Mark company={{ name: issuer.name, ticker: pointer.ticker }} size={54} />
          <div>
            <div className="flex flex-wrap items-baseline gap-x-3">
              <h1 className="page-title">{issuer.name}</h1>
              <span className="text-base font-medium text-muted">{pointer.ticker}</span>
            </div>
            <p className="mt-1.5 flex flex-wrap items-center gap-x-2 text-[13px] text-secondary">
              {markets[pointer.market]} · {issuer.sector} · {issuer.issuer_id}
              {issuer.securities.length > 1 && <span>同一发行人，共享研究，分证券定价</span>}
            </p>
          </div>
        </div>
        {issuer.securities.length > 1 && <nav className="counter-switch" aria-label="选择挂牌证券">
          {issuer.securities.map(s => <Link href={companyUrl(s.ticker)} prefetch={false} key={s.ticker}
            aria-current={s.ticker === pointer.ticker ? 'page' : undefined}>{s.ticker} · {s.currency}</Link>)}
        </nav>}
      </header>
      <CompanyDossier issuer={issuer} pointer={pointer} />
      {issuer.disputed.active && (
        <section className="sheet-panel col-span-full flex flex-wrap items-center gap-3 rounded-xl bg-[#fde8e9] px-5 py-4 text-sm text-loss" aria-label="研究争议">
          <ShieldAlert size={18} />
          <span className="min-w-0 grow leading-relaxed">{issuer.disputed.reason || '该公司的研究存在未解决的实质分歧。'}</span>
          <span className="inline-flex items-center gap-1.5 text-[13px]"><Scale size={15} />各方结论均完整保留于下方，未被删除或平均。</span>
        </section>
      )}
      <details className="panel col-span-full fold legacy-dossier">
        <summary>历史研究、旧扫描与辅助财务工具 <ChevronDown /></summary>
        <p className="notice caution mb-4">此处是历史口径，不作为当前研究名单、原文进度或两张因子榜的依据。旧估值、案例及初筛不可当作当前路线结论。</p>
        <div className="company-sheet">
          <ExecutiveJudgement issuer={issuer} activeTicker={pointer.ticker} />
          {issuer.latest_scan && <ScanSection scan={issuer.latest_scan} reviewed={issuer.research_status === 'RESEARCHED'} />}
          <FinancialHistoryPanel issuer={issuer} />
          <div className="col-span-full grid gap-5 lg:grid-cols-2">
            <ValuationSections security={security} issuer={issuer} />
          </div>
          <QualityGatePanel issuer={issuer} />
          <section className="sheet-panel panel">
            <div className="sheet-heading"><h2><Activity />经营边际</h2><TrendBadge trend={issuer.marginal_trend} /></div>
            {issuer.marginal_trend === 'NOT_EVALUATED'
              ? <p className="text-sm leading-relaxed text-muted">{issuer.quality_gate.summary}</p>
              : <TrendMetrics company={issuer} />}
          </section>
          {issuer.curated && <CuratedSection curated={issuer.curated} activeTicker={pointer.ticker} />}
          <Research issuer={issuer} />
          <ExcellenceEvidence issuer={issuer} />
          <DataQuality issuer={issuer} />
        </div>
      </details>
    </article>
  );
}

const moatStatusMeta: Record<MoatStatus, { label: string; cls: string }> = {
  CREDIBLE: { label: '护城河可信', cls: 'bg-gain-soft text-gain' },
  CONTESTED: { label: '存在分歧', cls: 'bg-[#fde8e9] text-loss' },
  WEAK: { label: '护城河偏弱/削弱', cls: 'bg-[#fde8e9] text-loss' },
  INSUFFICIENT_EVIDENCE: { label: '证据不足', cls: 'bg-[#fdf3dc] text-[#8b5b00]' },
  UNRESEARCHED: { label: '尚未深挖', cls: 'bg-canvas text-muted' },
};

const moatTrendMeta: Record<MoatTrend, { label: string; cls: string }> = {
  WIDENING: { label: '护城河变宽', cls: 'bg-gain-soft text-gain' },
  STABLE: { label: '护城河稳定', cls: 'bg-canvas text-secondary' },
  NARROWING: { label: '护城河变窄', cls: 'bg-[#fde8e9] text-loss' },
  UNCERTAIN: { label: '趋势待定', cls: 'bg-[#fdf3dc] text-[#8b5b00]' },
};

const valuationVerdictMeta: Record<ValuationVerdict, { label: string; cls: string }> = {
  ATTRACTIVE_MARGIN: { label: '具犯错空间', cls: 'bg-gain-soft text-gain' },
  FAIR_TIGHT: { label: '常态区间·空间有限', cls: 'bg-[#eef2ff] text-[#35469c]' },
  WATCH_EXPENSIVE: { label: '旧版观察 · 偏贵', cls: 'bg-[#fdf3dc] text-[#8b5b00]' },
  UNRELIABLE: { label: '目前无法可靠估值', cls: 'bg-[#fdf3dc] text-[#8b5b00]' },
  MOAT_UNCLEAR: { label: '护城河未清·不作发现', cls: 'bg-[#fde8e9] text-loss' },
  UNRESEARCHED: { label: '尚未估值', cls: 'bg-canvas text-muted' },
};

function fmtBand(band: ScenarioBand | null | undefined, ccy: string | null | undefined) {
  if (!band || band.equity_value_low == null || band.equity_value_high == null) return '—';
  if (band.equity_value_low === band.equity_value_high) return amount(band.equity_value_low, ccy);
  return `${amount(band.equity_value_low, ccy)} – ${amount(band.equity_value_high, ccy)}`;
}

function ExecutiveJudgement({ issuer, activeTicker }: { issuer: PublicIssuer; activeTicker: string }) {
  const moat: MoatJudgement = issuer.moat_judgement ?? {
    status: 'UNRESEARCHED',
    moat_trend: null,
    research_id: null,
    decision_as_of: null,
    summary: '尚未完成经独立复核的护城河深挖研究。',
    counter_evidence: '',
  };
  const val: ValuationJudgement = issuer.valuation_judgement ?? {
    status: 'UNRESEARCHED',
    research_id: null,
    decision_as_of: null,
    summary: '尚未完成经独立复核的区间估值与现价反推。',
    securities: [],
  };
  const moatBadge = moatStatusMeta[moat.status];
  const trendBadge = moat.moat_trend ? moatTrendMeta[moat.moat_trend] : null;
  const activeSec = val.securities.find(s => s.ticker === activeTicker) ?? val.securities[0];
  const valBadge = valuationVerdictMeta[activeSec?.verdict ?? 'UNRESEARCHED'];
  const finCcy = val.financial_currency ?? issuer.financial_currency ?? 'CNY';

  return (
    <section className="col-span-full grid gap-5 lg:grid-cols-2" aria-label="护城河判断与估值现价并列结论">
      {/* 左栏：护城河判断 */}
      <article className="sheet-panel panel flex flex-col justify-between border-t-4 border-t-[#0b6b53]">
        <div>
          <div className="sheet-heading">
            <h2><Shield />护城河判断</h2>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className={`badge ${moatBadge.cls}`}>{moatBadge.label}</span>
              {trendBadge && <span className={`badge ${trendBadge.cls}`}>{trendBadge.label}</span>}
            </div>
          </div>

          <p className="text-[15px] font-medium leading-relaxed text-ink">{moat.summary}</p>

          {(moat.counter_evidence || issuer.kill_switch) && (
            <p className="mt-3 rounded-lg bg-[#fde8e9]/70 px-3.5 py-2.5 text-[13px] leading-relaxed text-loss">
              <strong>最强反证：</strong>{moat.counter_evidence || issuer.kill_switch}
            </p>
          )}

          {(moat.why_customers_pay || moat.mechanism_framework || moat.competing_explanation || moat.buffett_cash_test) && (
            <details className="mt-3 rounded-lg border border-line bg-canvas/40 px-3.5 py-2.5 text-[13px]" open={moat.status !== 'UNRESEARCHED'}>
              <summary className="flex cursor-pointer items-center justify-between font-semibold text-secondary list-none">
                <span>芒格机制拆解与巴菲特现金常识检验</span>
                <ChevronDown size={14} />
              </summary>
              <dl className="mt-2.5 space-y-2 leading-relaxed">
                {moat.why_customers_pay && (
                  <div>
                    <dt className="font-semibold text-ink">为什么客户持续付钱（有便宜/更好替代时会留下吗）</dt>
                    <dd className="text-secondary">{moat.why_customers_pay}</dd>
                  </div>
                )}
                {moat.mechanism_framework && (
                  <div>
                    <dt className="font-semibold text-ink">跨学科机制工具</dt>
                    <dd className="text-secondary">{moat.mechanism_framework}</dd>
                  </div>
                )}
                {moat.competing_explanation && (
                  <div>
                    <dt className="font-semibold text-ink">竞争解释与一手事实验证</dt>
                    <dd className="text-secondary">{moat.competing_explanation}</dd>
                  </div>
                )}
                {moat.buffett_cash_test && (
                  <div>
                    <dt className="font-semibold text-ink">巴菲特常识检验（不靠补贴/降价/高资本开支能否留下更多现金）</dt>
                    <dd className="text-secondary">{moat.buffett_cash_test}</dd>
                  </div>
                )}
              </dl>
            </details>
          )}
        </div>

        <p className="mt-3 border-t border-line pt-2.5 text-xs text-muted">
          {moat.research_id
            ? `依据已复核研究 ${moat.research_id}（基准日 ${moat.decision_as_of}）· 与估值状态独立呈现，不合并打分`
            : '尚未形成经独立复核的护城河研究；下方翻查记录仅作线索。'}
        </p>
      </article>

      {/* 右栏：估值与现价 */}
      <article className="sheet-panel panel flex flex-col justify-between border-t-4 border-t-[#152032]">
        <div>
          <div className="sheet-heading">
            <h2><Wallet />估值与现价</h2>
            <span className={`badge ${valBadge.cls}`}>{valBadge.label}</span>
          </div>

          <p className="text-[15px] font-medium leading-relaxed text-ink">{val.summary}</p>

          {activeSec && (
            <div className="mt-3 rounded-lg bg-canvas px-3.5 py-2.5 text-[13px] leading-relaxed text-secondary">
              <p>
                <strong className="text-ink">今天的价格要求什么（{activeSec.ticker}）：</strong>
                {activeSec.implied_expectation_note}
              </p>
              {activeSec.normal_per_share && (
                <p className="mt-1.5 text-xs text-muted">
                  常态每股估值区间：<strong className="text-ink">{number(activeSec.normal_per_share[0])}–{number(activeSec.normal_per_share[1])} {activeSec.currency}</strong>
                  {activeSec.price != null && (
                    <> · 现价 {number(activeSec.price)} {activeSec.currency}</>
                  )}
                </p>
              )}
            </div>
          )}

          {(val.weak_case || val.normal_case || val.strong_case) && (
            <div className="mt-3 space-y-2 text-[13px]">
              <p className="font-semibold text-ink">大致估值区间（{finCcy} 全公司股权口径）</p>
              <dl className="grid gap-2 sm:grid-cols-3">
                <div className="rounded-lg bg-canvas/60 p-2.5">
                  <dt className="text-xs text-muted">偏弱情景</dt>
                  <dd className="mt-0.5 font-semibold text-ink">{fmtBand(val.weak_case, finCcy)}</dd>
                  {val.weak_case?.conditions && <dd className="mt-1 text-xs text-secondary">{val.weak_case.conditions}</dd>}
                </div>
                <div className="rounded-lg bg-canvas/60 p-2.5">
                  <dt className="text-xs text-muted">常态情景</dt>
                  <dd className="mt-0.5 font-semibold text-ink">{fmtBand(val.normal_case, finCcy)}</dd>
                  {val.normal_case?.conditions && <dd className="mt-1 text-xs text-secondary">{val.normal_case.conditions}</dd>}
                </div>
                <div className="rounded-lg bg-canvas/60 p-2.5">
                  <dt className="text-xs text-muted">偏强情景</dt>
                  <dd className="mt-0.5 font-semibold text-ink">{fmtBand(val.strong_case, finCcy)}</dd>
                  {val.strong_case?.conditions && <dd className="mt-1 text-xs text-secondary">{val.strong_case.conditions}</dd>}
                </div>
              </dl>
            </div>
          )}

          {val.error_tolerance_note && (
            <p className="mt-3 rounded-lg bg-[#fdf3dc]/70 px-3.5 py-2 text-[13px] leading-relaxed text-[#8b5b00]">
              <strong>犯错空间（安全边际）：</strong>{val.error_tolerance_note}
            </p>
          )}

          {val.securities.length > 1 && (
            <div className="mt-3 border-t border-line pt-2.5">
              <p className="mb-1.5 text-xs font-semibold text-secondary">同主体多地上市 · 价格判断分开展示</p>
              <ul className="space-y-1.5 text-xs text-secondary">
                {val.securities.map(s => (
                  <li key={s.ticker} className="rounded bg-canvas/50 px-2.5 py-1.5">
                    <span className="font-semibold text-ink">{s.ticker}</span>（{s.currency} · {s.price_date ?? '—'}）：
                    <span className={`ml-1 badge ${valuationVerdictMeta[s.verdict].cls}`}>{valuationVerdictMeta[s.verdict].label}</span>
                    {s.normal_per_share && (
                      <span className="ml-2 text-muted">
                        常态每股 {number(s.normal_per_share[0])}–{number(s.normal_per_share[1])} {s.currency}
                      </span>
                    )}
                    <p className="mt-0.5 text-secondary">{s.implied_expectation_note}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <p className="mt-3 border-t border-line pt-2.5 text-xs text-muted">
          {val.research_id
            ? `估值基准 ${val.research_id}（${val.period ?? '—'} · ${val.decision_as_of}）· 原文、假设与复算见下方`
            : '尚未完成经独立复核的区间估值；下方数学初筛仅作参考，不代表研究结论。'}
        </p>
      </article>
    </section>
  );
}

function ScanSection({ scan, reviewed }: { scan: LatestScan; reviewed: boolean }) {
  const st = scanBadges[scan.status];
  return (
    <section className="sheet-panel panel col-span-full" aria-label="商业翻查与初研记录">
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

function FinancialHistoryPanel({ issuer }: { issuer: PublicIssuer }) {
  const rows = [...issuer.financials].sort((a, b) => b.year - a.year);
  const ccy = issuer.financial_currency ?? issuer.securities[0]?.currency ?? 'CNY';
  if (!rows.length) return null;
  return (
    <section className="sheet-panel panel col-span-full" aria-label="历年核心财务与毛利率">
      <div className="sheet-heading">
        <h2><Database />历年核心财务与毛利率</h2>
        <span className="text-xs text-muted">财报币种 {ccy} · 标准化年报口径</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[13px]">
          <thead>
            <tr className="border-b border-line text-xs text-muted whitespace-nowrap">
              <th className="py-2.5 pr-4">财年</th>
              <th className="py-2.5 pr-4 text-right">营业收入</th>
              <th className="py-2.5 pr-4 text-right">毛利率</th>
              <th className="py-2.5 pr-4 text-right">归母/扣非净利润</th>
              <th className="py-2.5 pr-4 text-right">净利率</th>
              <th className="py-2.5 pr-4 text-right">经营现金流</th>
              <th className="py-2.5 pr-4 text-right">资本开支</th>
              <th className="py-2.5 pr-4 text-right">自由现金流</th>
              <th className="py-2.5 pr-4 text-right">净现金</th>
              <th className="py-2.5 text-right">ROIC / ROE</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map(r => {
              const profit = r.deduct_net_income ?? r.net_income;
              const fcf = r.ocf != null && r.capex != null ? r.ocf - r.capex : null;
              const ret = r.roic ?? r.roe;
              const retLabel = r.roic != null ? 'ROIC' : r.roe != null ? 'ROE' : '';
              return (
                <tr key={r.period_end} className="whitespace-nowrap">
                  <td className="py-2.5 pr-4 font-semibold text-ink">{r.year}</td>
                  <td className="py-2.5 pr-4 text-right">{amount(r.revenue, ccy)}</td>
                  <td className="py-2.5 pr-4 text-right font-semibold text-ink">{percent(r.gross_margin)}</td>
                  <td className="py-2.5 pr-4 text-right">{amount(profit, ccy)}</td>
                  <td className="py-2.5 pr-4 text-right">{percent(r.net_margin)}</td>
                  <td className="py-2.5 pr-4 text-right">{amount(r.ocf, ccy)}</td>
                  <td className="py-2.5 pr-4 text-right">{amount(r.capex, ccy)}</td>
                  <td className={`py-2.5 pr-4 text-right font-medium ${fcf == null ? 'text-muted' : fcf >= 0 ? 'text-gain' : 'text-loss'}`}>
                    {amount(fcf, ccy)}
                  </td>
                  <td className="py-2.5 pr-4 text-right">{amount(r.net_cash, ccy)}</td>
                  <td className="py-2.5 text-right">
                    {ret == null ? '—' : <>{percent(ret)} <span className="text-xs text-muted">{retLabel}</span></>}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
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
  const latest = issuer.financials.at(-1);
  return (
    <section className="sheet-panel panel" aria-label="商业质量前置闸门">
      <div className="sheet-heading">
        <h2><Icon />商业质量前置闸门</h2>
        <b className={passed ? 'text-gain' : failed ? 'text-loss' : 'text-secondary'}>
          {passed ? 'PASS · 通过旧版初筛' : failed ? 'FAIL · 未通过旧版初筛' : 'INSUFFICIENT_DATA · 证据不足'}
        </b>
      </div>
      <p className="text-[13px] leading-relaxed text-secondary">{gate.summary}</p>
      <dl className="assumption-grid mt-4">
        <div><dt>观察窗口</dt><dd>{gate.periods.join(' / ') || '—'}</dd></div>
        <div><dt>最新年报毛利率</dt><dd>{percent(latest?.gross_margin)}</dd></div>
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
    <section className="sheet-panel panel col-span-full">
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
