'use client';

import { Suspense, useMemo, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import {
  ArrowRight, BookmarkCheck, Compass, ExternalLink, FileSearch, Filter, Search, ShieldAlert,
} from 'lucide-react';
import { useScans } from '@/lib/data';
import { companyUrl, number } from '@/lib/format';
import { AsOf, Empty, LoadError, Loading, Pagination, Select } from '@/components/Common';
import type { PublicScans, PublishedScanRecord, ScanStatus } from '@/lib/types';

export const scanStatusLabels: Record<ScanStatus, { label: string; badge: string }> = {
  SKIP: { label: '快速略过', badge: 'bg-canvas text-muted' },
  INSUFFICIENT_DATA: { label: '资料不足', badge: 'bg-[#fdf3dc] text-[#8b5b00]' },
  TO_DEEP_DIVE: { label: '待深挖 · 未独立复核', badge: 'bg-[#e6f7f2] text-[#0b6b53]' },
  PENDING_REVIEW: { label: '待复核', badge: 'bg-[#eef2ff] text-[#35469c]' },
  REVIEWED: { label: '复核通过', badge: 'bg-gain-soft text-gain' },
};

export default function ScansPage() {
  return (
    <Suspense fallback={<Loading label="正在读取 A→Z 翻查记录" />}>
      <ScansPageInner />
    </Suspense>
  );
}

function ScansPageInner() {
  const params = useSearchParams();
  const initialStatus = params.get('status') ?? '';
  const validInitial = initialStatus in scanStatusLabels ? initialStatus : '';
  const { data, error, retry } = useScans();
  if (error) return <LoadError retry={retry} />;
  if (!data) return <Loading label="正在读取 A→Z 翻查记录" />;
  return <ScansView scans={data} initialStatus={validInitial} />;
}

function ScansView({ scans, initialStatus }: { scans: PublicScans; initialStatus: string }) {
  const [status, setStatus] = useState<string>(initialStatus);
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 25;

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return scans.records.filter(r => {
      if (status && r.status !== status) return false;
      if (!q) return true;
      return (
        r.issuer_id.toLowerCase().includes(q)
        || r.name.toLowerCase().includes(q)
        || (r.primary_ticker || '').toLowerCase().includes(q)
        || r.sector.toLowerCase().includes(q)
        || r.summary.toLowerCase().includes(q)
      );
    });
  }, [scans.records, status, query]);

  const visible = filtered.slice((page - 1) * pageSize, page * pageSize);
  const { checkpoint, counts_by_status: counts } = scans;

  return (
    <div className="space-y-6">
      <section className="rounded-2xl bg-[#152032] px-6 py-6 text-white sm:px-8" aria-label="A 到 Z 翻查断点与进度">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-medium tracking-wide text-[#ffcb44]">A → Z 发行主体名册翻查台账</p>
            <h1 className="page-title mt-1 text-white">研究记录、略过理由与续查断点</h1>
          </div>
          <div className="text-[#c5ccd5]"><AsOf date={scans.generated_at} /></div>
        </div>
        <p className="mt-2.5 max-w-3xl text-sm leading-relaxed text-[#d2d8e2]">
          按固定名册顺序（<code className="rounded bg-white/10 px-1">issuer_id</code> 升序，A/H 合并去重）逐家翻查。
          略过理由、资料缺口与翻查进度统一留在此台账，不占用首页；无独立复核前，线索不标成已确认的好生意。
        </p>

        <dl className="mt-5 grid gap-3 sm:grid-cols-4">
          <div className="rounded-xl border border-white/15 bg-white/5 px-4 py-3">
            <dt className="flex items-center gap-1.5 text-xs text-[#52d7b3]"><Compass size={14} />总进度</dt>
            <dd className="mt-1 text-xl font-bold">
              {number(scans.scanned_count, 0)} / {number(scans.total_issuers, 0)} 家
            </dd>
            <p className="mt-0.5 text-xs text-[#bac4d1]">{checkpoint.progress_pct}%</p>
          </div>
          <div className="rounded-xl border border-white/15 bg-white/5 px-4 py-3">
            <dt className="flex items-center gap-1.5 text-xs text-[#ffcb44]"><BookmarkCheck size={14} />下次续查断点</dt>
            <dd className="mt-1 text-xl font-bold">{checkpoint.next_issuer_id ?? '已完成全名册'}</dd>
            <p className="mt-0.5 text-xs text-[#bac4d1]">本轮止于 {checkpoint.last_issuer_id ?? '—'}</p>
          </div>
          <div className="rounded-xl border border-white/15 bg-white/5 px-4 py-3">
            <dt className="text-xs text-[#9fb1c9]">待深挖 / 待复核 / 已复核</dt>
            <dd className="mt-1 text-xl font-bold">
              {number(counts.TO_DEEP_DIVE ?? 0, 0)} / {number(counts.PENDING_REVIEW ?? 0, 0)} / {number(counts.REVIEWED ?? 0, 0)}
            </dd>
            <p className="mt-0.5 text-xs text-[#bac4d1]">发现线索均需独立复核</p>
          </div>
          <div className="rounded-xl border border-white/15 bg-white/5 px-4 py-3">
            <dt className="text-xs text-[#9fb1c9]">快速略过 / 资料不足</dt>
            <dd className="mt-1 text-xl font-bold">
              {number(counts.SKIP ?? 0, 0)} / {number(counts.INSUFFICIENT_DATA ?? 0, 0)}
            </dd>
            <p className="mt-0.5 text-xs text-[#bac4d1]">不把未知写成生意不好</p>
          </div>
        </dl>
      </section>

      {scans.rounds.length > 0 && (
        <section className="panel p-5" aria-label="轮次记录">
          <h2 className="text-base font-bold text-ink">翻查轮次记录</h2>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {scans.rounds.map(r => (
              <div key={r.round_id} className="rounded-xl border border-line bg-canvas/40 p-4 text-[13px]">
                <div className="flex flex-wrap items-center gap-2">
                  <strong className="text-ink">{r.round_id}</strong>
                  <span className="badge bg-white text-secondary">{r.agent}</span>
                  <span className="text-xs text-muted">{r.scanned_on}</span>
                  <span className="ml-auto text-xs font-medium text-ink">
                    {r.range_start} → {r.range_end}（{r.count} 家）
                  </span>
                </div>
                {r.notes && <p className="mt-2 leading-relaxed text-secondary">{r.notes}</p>}
                <p className="mt-1.5 text-xs text-muted">
                  待深挖线索：{r.discoveries_count} 家 · 下一家断点：<strong className="text-ink">{r.next_issuer_id ?? '名册结束'}</strong>
                </p>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="panel p-5" aria-label="逐家翻查明细">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-base font-bold text-ink">逐家翻查记录</h2>
          <div className="ml-auto flex flex-wrap items-center gap-3">
            <label className="relative flex items-center">
              <Search size={15} className="pointer-events-none absolute left-3 text-muted" />
              <input
                type="search"
                aria-label="筛选翻查公司"
                value={query}
                onChange={e => { setQuery(e.target.value); setPage(1); }}
                placeholder="搜代码 / 名称 / 行业 / 原因..."
                className="h-9 rounded-lg border border-line bg-white pl-9 pr-3 text-sm text-ink outline-none focus:border-ink"
              />
            </label>
            <Select label="状态筛选" value={status} icon={Filter}
              onChange={v => { setStatus(v); setPage(1); }}>
              <option value="">全部状态 ({number(scans.records.length, 0)})</option>
              <option value="TO_DEEP_DIVE">待深挖 · 未复核 ({number(counts.TO_DEEP_DIVE ?? 0, 0)})</option>
              <option value="INSUFFICIENT_DATA">资料不足 ({number(counts.INSUFFICIENT_DATA ?? 0, 0)})</option>
              <option value="SKIP">快速略过 ({number(counts.SKIP ?? 0, 0)})</option>
              <option value="PENDING_REVIEW">待复核 ({number(counts.PENDING_REVIEW ?? 0, 0)})</option>
              <option value="REVIEWED">复核通过 ({number(counts.REVIEWED ?? 0, 0)})</option>
            </Select>
          </div>
        </div>

        {visible.length === 0 ? (
          <div className="mt-4"><Empty title="没有匹配的翻查记录" /></div>
        ) : (
          <div className="mt-4 divide-y divide-line">
            {visible.map(rec => <ScanRow key={rec.issuer_id} record={rec} />)}
          </div>
        )}

        {filtered.length > pageSize && (
          <div className="mt-5">
            <Pagination page={page} total={filtered.length} pageSize={pageSize}
              onPage={p => { setPage(p); window.scrollTo(0, 0); }} />
          </div>
        )}
      </section>
    </div>
  );
}

function ScanRow({ record: r }: { record: PublishedScanRecord }) {
  const st = scanStatusLabels[r.status];
  return (
    <article className="py-4 text-sm" aria-label={`翻查记录 ${r.name}`}>
      <div className="flex flex-wrap items-center gap-2.5">
        <span className="font-mono text-xs text-muted">{r.issuer_id}</span>
        <h3 className="font-bold text-ink">
          {r.primary_ticker ? (
            <Link href={companyUrl(r.primary_ticker)} prefetch={false} className="hover:underline">
              {r.name}（{r.primary_ticker}）
            </Link>
          ) : r.name}
        </h3>
        <span className="text-xs text-muted">{r.sector}</span>
        <span className={`badge ${st.badge}`}>{st.label}</span>
        {r.research_status === 'UNRESEARCHED' && r.status === 'TO_DEEP_DIVE' && (
          <span className="inline-flex items-center gap-1 text-xs text-[#8b5b00]">
            <ShieldAlert size={13} />待独立复核
          </span>
        )}
        <span className="ml-auto text-xs text-muted">{r.scanned_on} · {r.round_id}</span>
      </div>
      <p className="mt-2 leading-relaxed text-secondary">{r.summary}</p>
      {r.status === 'TO_DEEP_DIVE' && (
        <div className="mt-2 grid gap-2 rounded-lg bg-canvas/50 p-3 text-xs leading-relaxed text-secondary md:grid-cols-3">
          <div><strong className="text-ink">为什么易被忽略：</strong>{r.why_overlooked}</div>
          <div><strong className="text-ink">持续赚钱机制：</strong>{r.how_it_makes_money}</div>
          <div><strong className="text-ink">最强反证 / 看错点：</strong>{r.biggest_risk}</div>
        </div>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
        <span className="inline-flex items-center gap-1"><FileSearch size={13} />一手出处：</span>
        {r.evidence_refs.map((ref, idx) => (
          <span key={idx} className="inline-flex items-center gap-1">
            {ref.url ? (
              <a href={ref.url} target="_blank" rel="noopener noreferrer" className="text-link inline-flex items-center gap-1">
                {ref.title}（{ref.locator}）<ExternalLink size={12} />
              </a>
            ) : (
              <span>{ref.title} · {ref.locator}（{ref.disclosed_on}）</span>
            )}
          </span>
        ))}
        {r.primary_ticker && (
          <Link href={companyUrl(r.primary_ticker)} prefetch={false} className="text-link ml-auto">
            公司一页纸 <ArrowRight size={12} />
          </Link>
        )}
      </div>
    </article>
  );
}
