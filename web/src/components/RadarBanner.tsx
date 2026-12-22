import { Building2, CalendarClock, CalendarDays, Info, ScanSearch, ShieldAlert, ShieldCheck } from 'lucide-react';
import type { MarketIndex } from '@/lib/types';
import { number, percent } from '@/lib/format';
import { AsOf } from './Common';

export function RadarBanner({ index }: { index: MarketIndex }) {
  const { counts, as_of, thresholds, research_deadline: deadline, coverage } = index;
  const stats = [
    { label: '覆盖发行主体', value: counts.issuers, icon: Building2, color: '#f8fafc' },
    { label: '通过质量闸门', value: counts.quality_pass ?? 0, icon: ShieldCheck, color: '#52d7b3' },
    { label: '差生意极速跳过', value: counts.quality_failed ?? 0, icon: ShieldAlert, color: '#ff8387' },
    { label: '变好/走平深折证券', value: counts.good_business_deep_value_securities ?? 0,
      icon: ScanSearch, color: '#ffcb44', note: `≥ ${percent(thresholds.deep_value, false, '%', 0)}` },
  ];
  return (
    <section className="radar-banner" aria-label="市场概览">
      <RadarArt />
      <div className="banner-heading">
        <h1 className="page-title">数学初筛候选（层 A）</h1>
        <AsOf date={as_of} />
      </div>
      <dl className="banner-stats">
        {stats.map(({ label, value, icon: Icon, color, note }) => (
          <div key={label}>
            <dt><Icon size={17} color={color} />{label}{note && <small>{note}</small>}</dt>
            <dd style={{ color }}>{number(value ?? 0, 0)}<span>{label.includes('证券') ? '只' : '家'}</span></dd>
          </div>
        ))}
      </dl>
      <div className="banner-meta">
        <span><CalendarDays size={14} />最近价格日 {as_of ?? '—'}</span>
        <span><CalendarClock size={14} />最近研究截止 {deadline ?? '—'}</span>
        <span>质量证据不足 {number(counts.quality_insufficient_data ?? 0, 0)} 家（不冒充好生意）</span>
        <span>{coverage}</span>
        <span className="banner-basis">
          <Info size={14} />数学初筛 · 仅供候选发现 · 非研究结论 · 非推荐（qb-quality-gate-v3 + qb-dcf-v2）
        </span>
      </div>
    </section>
  );
}

// Decorative scope. The quantitative charts below use reported annual data only.
function RadarArt() {
  return (
    <svg className="radar-art" viewBox="0 0 600 208" fill="none" aria-hidden="true" preserveAspectRatio="xMaxYMid slice">
      <defs>
        <pattern id="grid" width="26" height="26" patternUnits="userSpaceOnUse">
          <path d="M26 0H0V26" stroke="#71829b" opacity=".34" />
          <circle cx="0" cy="0" r="1.4" fill="#8593a9" opacity=".5" />
        </pattern>
        <linearGradient id="fade"><stop stopColor="#fff" stopOpacity="0" /><stop offset=".46" stopColor="#fff" /></linearGradient>
        <mask id="art-edge"><rect width="600" height="208" fill="url(#fade)" /></mask>
        <radialGradient id="glow"><stop stopColor="#ffcd45" stopOpacity=".62" /><stop offset="1" stopColor="#ffb537" stopOpacity="0" /></radialGradient>
        <linearGradient id="ray"><stop stopColor="#ffdb67" /><stop offset=".75" stopColor="#ffd246" /><stop offset="1" stopColor="#ffce59" stopOpacity="0" /></linearGradient>
      </defs>
      <g mask="url(#art-edge)">
        <rect width="600" height="208" fill="url(#grid)" />
        <g transform="translate(364 125)">
          <g stroke="#efbb49">
            {[44, 92, 140, 188, 236, 284].map((r, i) => (
              <circle key={r} r={r} opacity={0.48 - i * 0.075} strokeWidth=".9" />
            ))}
            {[70, 164, 212].map(r => <circle key={r} r={r} strokeDasharray="1.1 5.5" opacity=".45" />)}
            {[0, 30, 60, 90, 120, 150].map(deg => (
              <path key={deg} d="M-304 0H304" transform={`rotate(${deg})`} strokeDasharray="4 4" opacity=".28" strokeWidth=".8" />
            ))}
            <circle r="144" strokeDasharray=".85 5.43" strokeWidth="4" opacity=".38" />
            <circle r="192" strokeDasharray=".9 7.48" strokeWidth="5" opacity=".25" />
          </g>
          <g transform="rotate(-32)">
            {Array.from({ length: 36 }, (_, i) => (
              <path key={i} d="M0 0L260 0A260 260 0 0 0 259.4 -18Z" fill="#ffba25"
                transform={`rotate(${-i * 2})`} opacity={0.24 * (1 - i / 36) ** 2} />
            ))}
            <path d="M0 0H249" stroke="url(#ray)" strokeWidth="5" opacity=".17" />
            <path d="M0 0H249" stroke="url(#ray)" strokeWidth="1.45" />
          </g>
          {[[0, 0, 4], [-65, -54, 3.4], [87, -75, 4], [137, 30, 2.6], [-157, 37, 3.2], [39, 46, 2.1], [214, -58, 2.3], [-194, -91, 1.9]].map(([x, y, r]) => (
            <g key={x} transform={`translate(${x} ${y})`}>
              <circle r={r * 5} fill="url(#glow)" />
              {r > 3 && <circle r={r * 2.4} stroke="#ffd156" opacity=".48" />}
              <circle r={r} fill="#ffda61" />
            </g>
          ))}
        </g>
      </g>
    </svg>
  );
}

export function ThresholdNote({ threshold }: { threshold: number }) {
  return (
    <div className="panel px-5 py-4 text-[13px] leading-relaxed text-muted">
      <p>
        折价率 = 1 − 当前市值 ÷ 保守估值；初筛线 <strong className="text-ink">{percent(threshold, false, '%', 0)}</strong>。
        金融、地产与 REIT 不套用现金流折现估值。列表允许为空，这不是错误。
      </p>
      <p className="mt-1">
        此页只有数学初筛与已复核研究两类数字，永远不合并成单一评分，也不构成投资建议。
      </p>
    </div>
  );
}
