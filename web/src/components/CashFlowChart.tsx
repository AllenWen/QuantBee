'use client';

import { useId, useState } from 'react';
import type { PublicIssuer } from '@/lib/types';
import { amount } from '@/lib/format';

const width = 244;
const height = 62;

// Plot actual OCF, not an inferred stock price or a second valuation model.
export function CashFlowChart({ company }: { company: PublicIssuer }) {
  const [focus, setFocus] = useState<number | null>(null);
  const id = useId();
  const series = company.financials.filter(row => row.ocf != null)
    .sort((a, b) => a.year - b.year).slice(-6);
  if (series.length < 2) return <div className="chart-placeholder">经营现金流年度数据不足</div>;
  const values = series.map(row => row.ocf!);
  const high = Math.max(...values);
  const low = Math.min(...values);
  const start = series[0].year;
  const end = series.at(-1)!.year;
  const points = series.map(({ year }, i) => ({
    x: 6 + (year - start) / (end - start || 1) * (width - 12),
    y: high === low ? height / 2 : 7 + (high - values[i]) / (high - low) * (height - 17),
    year,
  }));
  const selected = focus ?? points.length - 1;
  const active = points[selected];
  const tone = values.at(-1)! - values.at(-2)!;
  const color = tone === 0 ? '#8090aa' : tone > 0 ? '#09a67c' : '#f05b60';
  const description = series.map(row => `${row.year}：${amount(row.ocf, company.financial_currency)}`).join('，');
  const segments: string[] = [];
  let line = '';
  points.forEach(({ x, y, year }, i) => {
    const prev = points[i - 1];
    if (!prev || prev.year !== year - 1) {
      line = `M ${x},${y}`;
    } else {
      const step = (x - prev.x) * 0.38;
      line += ` C ${prev.x + step},${prev.y} ${x - step},${y} ${x},${y}`;
    }
    if (points[i + 1]?.year !== year + 1) segments.push(line);
  });
  return (
    <div className="cash-chart" role="img" aria-label={`经营现金流，${description}`}
      tabIndex={0} onFocus={() => setFocus(points.length - 1)} onBlur={() => setFocus(null)}
      onKeyDown={e => {
        if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
          e.preventDefault();
          setFocus(Math.min(points.length - 1, Math.max(0, selected + (e.key === 'ArrowLeft' ? -1 : 1))));
        }
      }}
      onPointerMove={e => {
        const box = e.currentTarget.getBoundingClientRect();
        const pos = (e.clientX - box.left) / box.width * width;
        setFocus(points.reduce((best, p, i) => Math.abs(p.x - pos) < Math.abs(points[best].x - pos) ? i : best, 0));
      }}
      onPointerLeave={() => setFocus(null)}>
      <div className="flex items-baseline justify-between gap-1">
        <span>经营现金流</span><span className="text-xs">{start} – {end}</span>
      </div>
      <svg width="100%" height="62" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop stopColor={color} stopOpacity=".21" />
            <stop offset="1" stopColor={color} stopOpacity=".015" />
          </linearGradient>
        </defs>
        {[10, 33, 56].map(y => <line key={y} x1="3" x2={width - 3} y1={y} y2={y} stroke="#e4e9ef" strokeDasharray="3 4" />)}
        {segments.map(path => (
          <path key={path} d={path} stroke={color} strokeWidth="2.3" vectorEffect="non-scaling-stroke" fill="none" />
        ))}
        {segments.length === 1 && <path d={`${line} V ${height} H 6 Z`} fill={`url(#${id})`} />}
        {points.map((p, i) => <circle key={p.year} cx={p.x} cy={p.y} r={i === selected ? 4 : 2.2} stroke={i === selected ? 'white' : color} strokeWidth={i === selected ? 1.8 : 1.2} fill={i === selected ? color : 'white'} />)}
      </svg>
      {focus !== null && <span className="chart-tooltip" style={{ left: `${Math.min(76, Math.max(24, active.x / width * 100))}%` }}>
        {active.year} · {amount(values[selected], company.financial_currency)}
      </span>}
    </div>
  );
}
