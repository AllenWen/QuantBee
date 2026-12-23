import Image from 'next/image';
import Link from 'next/link';
import {
  CalendarDays, ChevronDown, ChevronLeft, ChevronRight, CircleAlert, Gem, LoaderCircle,
  Minus, Scale, SearchX, ShieldAlert, SunMedium, TrendingDown, TrendingUp, type LucideIcon,
} from 'lucide-react';
import type { ReactNode } from 'react';
import type {
  Excellence, Metric, Research, ScanStatus, Track, Trend, Verdict,
} from '@/lib/types';
import {
  amountParts, companyUrl, excellence as excellenceLabels, number, research as researchLabels,
  tracks, trends, verdicts,
} from '@/lib/format';

type Identity = { name: string; ticker: string };

export function Mark({ company: c, size = 42 }: { company: Identity; size?: number }) {
  const style = { width: size, height: size, fontSize: size * 0.48 };
  const classes = 'company-mark grid shrink-0 place-items-center font-bold';
  if (c.ticker === '00700.HK') {
    return (
      <span className={`${classes} bg-[#146af5]`} style={style} aria-hidden="true">
        <svg width="72%" height="72%" viewBox="0 0 32 32" fill="white">
          <path d="M6 5h23l-1.25 5.1h-8.6L15.4 28H9.1l3.8-17.9H4.8Z" />
        </svg>
      </span>
    );
  }
  if (c.ticker === '600519.SH') {
    return (
      <span className={`${classes} border border-line bg-white p-0.5`} style={style}>
        <Image src="/marks/moutai.png" width={size} height={size} alt="" />
      </span>
    );
  }
  return <span aria-hidden="true" className={`${classes} bg-[#fff3cf] text-[#8b5b00]`} style={style}>{c.name[0]}</span>;
}

export function CompanyLink({ company: c, className = '' }: { company: Identity; className?: string }) {
  return <Link prefetch={false} className={`name-link ${className}`} href={companyUrl(c.ticker)}>{c.name}</Link>;
}

export function TrackLabel({ track }: { track: Track }) {
  const Icon = track === 'GIANT' ? SunMedium : track === 'STONE' ? Gem : null;
  return (
    <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap">
      {Icon && <Icon size={15} strokeWidth={1.9} />}{tracks[track]}
    </span>
  );
}

export function TrendBadge({ trend }: { trend: Trend }) {
  const badges = {
    IMPROVING: [TrendingUp, 'bg-gain-soft text-gain'],
    DETERIORATING: [TrendingDown, 'bg-loss-soft text-loss'],
    STABLE: [Minus, 'bg-[#eef3fc] text-[#536a98]'],
    INSUFFICIENT_DATA: [CircleAlert, 'bg-canvas text-muted'],
    NOT_EVALUATED: [ShieldAlert, 'bg-[#fff0f0] text-loss'],
  } as const satisfies Record<Trend, readonly [LucideIcon, string]>;
  const [Symbol, style] = badges[trend];
  return <span className={`badge ${style}`}><Symbol size={15} strokeWidth={2.2} />{trends[trend]}</span>;
}

export function ResearchStatus({ status }: { status: Research }) {
  const color = {
    RESEARCHED: 'bg-gain', UNRESEARCHED: 'bg-[#a4adba]', DISPUTED: 'bg-[#e5604c]',
  };
  return (
    <span className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap text-muted">
      <span className={`size-1.5 rounded-full ${color[status]}`} />{researchLabels[status]}
    </span>
  );
}

export const scanStatusLabels: Record<ScanStatus, { label: string; badge: string }> = {
  SKIP: { label: '快速略过', badge: 'bg-canvas text-muted' },
  INSUFFICIENT_DATA: { label: '资料不足', badge: 'bg-[#fdf3dc] text-[#8b5b00]' },
  TO_DEEP_DIVE: { label: '待深挖 · 未独立复核', badge: 'bg-[#e6f7f2] text-[#0b6b53]' },
  PENDING_REVIEW: { label: '待复核', badge: 'bg-[#eef2ff] text-[#35469c]' },
  REVIEWED: { label: '复核通过', badge: 'bg-gain-soft text-gain' },
};

export function ScanBadge({ status }: { status: ScanStatus }) {
  const { badge, label } = scanStatusLabels[status];
  return <span className={`badge ${badge}`}>{label}</span>;
}

const excellenceStyle: Record<Excellence, string> = {
  CANDIDATE: 'bg-canvas text-secondary',
  EVIDENCE_SUPPORTED: 'bg-gain-soft text-gain',
  DISPUTED: 'bg-[#fde8e9] text-loss',
  FALSIFIED: 'bg-[#fde8e9] text-loss',
  OUTDATED: 'bg-[#fdf3dc] text-[#8b5b00]',
  INSUFFICIENT_DATA: 'bg-canvas text-muted',
  NOT_APPLICABLE: 'bg-canvas text-muted',
  NOT_TRACKED: 'bg-canvas text-muted',
};

export function ExcellenceBadge({ status }: { status: Excellence }) {
  return <span className={`badge ${excellenceStyle[status] ?? 'bg-canvas text-muted'}`}>{excellenceLabels[status]}</span>;
}

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const style = {
    APPROVE: 'bg-gain-soft text-gain',
    NEEDS_WORK: 'bg-[#fdf3dc] text-[#8b5b00]',
    DISPUTED: 'bg-[#fde8e9] text-loss',
  } as const;
  const Icon = verdict === 'APPROVE' ? CircleAlert : verdict === 'DISPUTED' ? ShieldAlert : Scale;
  return (
    <span className={`badge ${style[verdict]}`}>
      <Icon size={14} strokeWidth={2.1} />{verdicts[verdict]}
    </span>
  );
}

export function Money({ value, currency }: { value: Metric | undefined; currency: string }) {
  if (value == null) return <span className="text-muted">—</span>;
  const formatted = amountParts(value, currency);
  return (
    <span title={`${number(value)} ${currency}`} className="money">
      {formatted.value}<span className="unit">{formatted.unit}</span>
    </span>
  );
}

export function AsOf({ date }: { date: string | null }) {
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap text-[13px]">
      <CalendarDays size={15} />行情快照 <time>{date ?? '—'}</time>
    </span>
  );
}

export function PageHeading({ title, date, caption }: { title: string; date: string | null; caption: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-center justify-between gap-3 sm:mb-7">
      <div>
        <h1 className="page-title">{title}</h1>
        <div className="mt-2 text-sm leading-relaxed text-muted">{caption}</div>
      </div>
      <div className="text-muted"><AsOf date={date} /></div>
    </div>
  );
}

interface SelectProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  children: ReactNode;
  icon?: LucideIcon;
  className?: string;
}

export function Select({ label, value, onChange, children, icon: Icon, className = '' }: SelectProps) {
  return (
    <label className={`select-control ${className}`}>
      {Icon && <Icon size={16} className="pointer-events-none absolute left-3.5 text-muted" />}
      <select aria-label={label} value={value} onChange={e => onChange(e.target.value)}>
        {children}
      </select>
      <ChevronDown size={15} className="pointer-events-none absolute right-3 text-muted" />
    </label>
  );
}

export function Loading({ label = '正在读取市场快照' }: { label?: string }) {
  return (
    <div className="flex min-h-64 items-center justify-center gap-2 text-sm text-muted" role="status">
      <LoaderCircle size={18} className="animate-spin" />{label}…
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex min-h-52 flex-col items-center justify-center gap-3 p-6 text-center text-sm text-muted" role="status">
      <SearchX size={30} strokeWidth={1.5} />
      <p>{title}</p>
      {children}
    </div>
  );
}

export function LoadError({ retry, message = '无法读取市场索引，请检查静态数据文件。' }: { retry: () => void; message?: string }) {
  return <Empty title={message}><button className="btn" onClick={retry}>重新加载</button></Empty>;
}

export function Pagination({ page, total, pageSize, onPage, onSize, unit = '家' }: {
  unit?: string;
  page: number; total: number; pageSize: number;
  onPage: (page: number) => void; onSize?: (pageSize: number) => void;
}) {
  const last = Math.max(1, Math.ceil(total / pageSize));
  const pages = Array.from({ length: last }, (_, i) => i + 1)
    .filter(p => p === 1 || p === last || Math.abs(p - page) <= 1);
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 text-[13px] text-muted">
      <div className="flex items-center gap-3">
        <span aria-live="polite">共 {number(total, 0)} {unit}</span>
        {onSize && (
          <Select label="每页显示数量" value={String(pageSize)} onChange={n => onSize(Number(n))} className="page-size">
            {[10, 20, 50, 100].map(n => <option key={n} value={n}>{n} {unit} / 页</option>)}
          </Select>
        )}
      </div>
      <div className="pagination flex items-center gap-1" role="group" aria-label="翻页">
        <button aria-label="上一页" onClick={() => onPage(page - 1)} disabled={page === 1}><ChevronLeft size={16} /></button>
        {pages.map((p, i) => (
          <span className="inline-flex items-center gap-1" key={p}>
            {pages[i - 1] < p - 1 && <span className="px-1">…</span>}
            <button aria-label={`第 ${p} 页`} aria-current={page === p ? 'page' : undefined} onClick={() => onPage(p)}>{p}</button>
          </span>
        ))}
        <button aria-label="下一页" onClick={() => onPage(page + 1)} disabled={page === last}><ChevronRight size={16} /></button>
      </div>
    </div>
  );
}
