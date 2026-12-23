'use client';

import { useEffect, useRef, useState } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import Image from 'next/image';
import Link from 'next/link';
import {
  Activity, ArrowUpRight, BookOpen, BookMarked, ClipboardList, FolderOpen, Gem, Layers3, Radar, Search, X,
} from 'lucide-react';
import { flatten, useIndex } from '@/lib/data';
import { companyUrl, matches, percent } from '@/lib/format';
import { Empty, LoadError, Loading, Mark } from './Common';

const links = [
  { href: '/', name: '研究首页' },
  { href: '/graham/', name: '格雷厄姆因子榜' },
  { href: '/buffett/', name: '巴菲特因子榜' },
  { href: '/ledger/', name: '研究台账' },
];
const archive = [
  { href: '/archive/', name: '历史翻查记录', icon: BookMarked },
  { href: '/cases/', name: '深度案例', icon: Layers3 },
  { href: '/excellence/', name: '长期卓越', icon: Gem },
  { href: '/tasks/', name: '研究任务', icon: ClipboardList },
  { href: '/screen/', name: '数学初筛', icon: Radar },
  { href: '/universe/', name: '全市场', icon: Layers3 },
  { href: '/trends/', name: '经营边际', icon: Activity },
];

type DialogKind = 'search' | 'guide' | 'archive';

export function Header({ unavailable = false }: { unavailable?: boolean }) {
  const path = usePathname();
  const [dialog, setDialog] = useState<DialogKind | null>(null);
  const modal = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    if (unavailable) { setDialog(null); return; }
    if (!dialog) return;
    const node = modal.current!;
    node.showModal();
    node.querySelector('input')?.focus();
    return () => node.close();
  }, [dialog, unavailable]);

  useEffect(() => {
    function hotkey(event: KeyboardEvent) {
      if (unavailable) return;
      if (event.target instanceof HTMLElement && event.target.closest('input, textarea, select, [contenteditable]')) return;
      if (event.key === '/' || ((event.metaKey || event.ctrlKey) && event.key === 'k')) {
        event.preventDefault();
        setDialog('search');
      }
    }
    window.addEventListener('keydown', hotkey);
    return () => window.removeEventListener('keydown', hotkey);
  }, [unavailable]);

  const close = () => setDialog(null);
  return (
    <header className="site-header">
      <div className="shell header-inner">
        <Link className="brand" href="/" prefetch={false} aria-label="QuantBee 量化蜂首页">
          <Image src="/quantbee.svg" alt="" width={39} height={39} unoptimized />QuantBee
        </Link>
        <nav className="primary-nav" aria-label="主导航">
          {links.map(({ href, name }) => (
            <Link key={href} href={href} prefetch={false}
              aria-current={path === href || (href === '/ledger/' && path.startsWith('/scans')) || `${path}/` === href ? 'page' : undefined}>
              {name}
            </Link>
          ))}
        </nav>
        <div className="header-tools">
          <button disabled={unavailable} className="global-search" aria-label="搜索公司或代码" onClick={() => setDialog('search')}>
            <Search size={17} /><span>搜索公司或代码</span><kbd>/</kbd>
          </button>
          <button disabled={unavailable} className="guide-button" aria-label="资料库" onClick={() => setDialog('archive')}>
            <FolderOpen size={18} /><span>资料库</span>
          </button>
          <button disabled={unavailable} className="guide-button" aria-label="指标说明" onClick={() => setDialog('guide')}>
            <BookOpen size={18} /><span>指标说明</span>
          </button>
        </div>
      </div>
      {dialog && (
        <dialog ref={modal} aria-label={dialog === 'search' ? '搜索公司' : dialog === 'archive' ? '资料库' : '指标说明'}
          onCancel={close} onClick={e => { if (e.target === modal.current) close(); }}>
          <section>
            <button className="icon-button absolute top-4 right-4" onClick={close} aria-label="关闭"><X size={19} /></button>
            {dialog === 'search' ? <SearchPanel close={close} /> : dialog === 'archive' ? (
              <div className="p-6 sm:p-8">
                <h2 className="text-xl font-bold">资料库</h2>
                <p className="my-4 text-sm text-secondary">历史研究和辅助工具单独保留，不作本轮阅读进度或准入依据。</p>
                <nav className="grid sm:grid-cols-2 gap-2" aria-label="资料库">
                  {archive.map(({ href, name, icon: Icon }) => <Link key={href} href={href} prefetch={false} onClick={close}
                    className="flex gap-2 rounded-lg border border-line items-center p-3 text-sm hover:bg-canvas">
                    <Icon size={16} />{name}<ArrowUpRight size={15} className="ml-auto" /></Link>)}
                </nav>
              </div>
            ) : <Guide />}
          </section>
        </dialog>
      )}
    </header>
  );
}

function SearchPanel({ close }: { close: () => void }) {
  const router = useRouter();
  const { data, error, retry } = useIndex();
  const [query, setQuery] = useState('');
  const [current, setCurrent] = useState(0);
  const results = (data && query.trim() ? flatten(data) : []).filter(c => matches(c, query)).slice(0, 8);
  return (
    <>
      <div className="flex items-center gap-3 border-b border-line py-5 pr-16 pl-6 text-muted">
        <Search size={20} />
        <input className="min-w-0 grow text-base text-ink outline-none" placeholder="输入公司名称或股票代码" aria-label="公司名称或股票代码"
          value={query} onChange={e => { setQuery(e.target.value); setCurrent(0); }}
          onKeyDown={e => {
            if (e.nativeEvent.isComposing || !results.length) return;
            if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
              e.preventDefault();
              setCurrent(i => (i + (e.key === 'ArrowUp' ? -1 : 1) + results.length) % results.length);
            }
            if (e.key === 'Enter') {
              close();
              router.push(companyUrl(results[current].ticker));
            }
          }} />
      </div>
      {error ? <LoadError retry={retry} /> : !data ? <Loading /> : !query.trim() ? <p className="p-6 text-sm text-muted">输入公司名称或代码，按回车打开公司研究。</p> : !results.length ? (
        <Empty title="未找到匹配的公司，请检查名称或代码。" />
      ) : (
        <div className="p-3">
          <p className="mb-1 px-3 py-1 text-xs text-muted">{query ? '搜索结果' : '公司档案'}</p>
          {results.map((c, i) => (
            <Link key={c.ticker} href={companyUrl(c.ticker)} prefetch={false} onClick={close}
              onMouseEnter={() => setCurrent(i)}
              className={`flex items-center gap-3 rounded-lg p-3 text-sm ${i === current ? 'bg-canvas' : ''}`}>
              <Mark company={c} size={30} /><strong>{c.name}</strong><span className="text-muted">{c.ticker}</span>
              <ArrowUpRight className="ml-auto shrink-0 text-muted" size={16} />
            </Link>
          ))}
        </div>
      )}
    </>
  );
}

function Guide() {
  const { data } = useIndex();
  return (
    <div className="guide p-6 sm:p-8">
      <h2 className="mb-6 flex items-center gap-2 text-xl font-bold"><BookOpen size={21} />指标说明</h2>
      <h3>研究名单 · 每股下限折价</h3>
      <p>1 − 证券现价 ÷ 同币种每股保守下限。按发行主体总股本换算。资产回收与股东现金两条路线分别复核，不平均区间。复看价不是买卖指令。</p>
      <h3>因子榜 · 研究顺序</h3>
      <p>格雷厄姆榜看正的账面净流动资产，巴菲特榜看三年经营质量和正常化企业自由现金流。都不替代研究或复核。</p>
      <h3>历史数学初筛 · 安全边际（折价率）</h3>
      <p>1 − 当前市值 ÷ 保守股权价值。正值表示折价，负值表示溢价。{data && `达到 ${percent(data.thresholds.deep_value, false, '%', 0)} 即进入深度低估初筛。`}空值不参与排名。</p>
      <h3>保守估值与基准估值</h3>
      <p>保守估值按零增长计算，即所有者收益 ÷ 折现率 + 净现金调整。基准估值使用温和永续增长假设，增长率至少比折现率低 0.5 个百分点。</p>
      <h3>经营边际</h3>
      <p>对比相邻财年。自由现金流剪刀差扩大且营运资本占用未显著恶化、增量回报未触发弱势信号，判为变好。剪刀差收窄、转负、营运资本占用上升、增量回报偏低，命中至少两项判为变差。其余为走平，必要数据不全时不作判断。</p>
      <h3>金额与数据范围</h3>
      <p>估值与市值按交易币种展示，财务指标按财报币种展示。pp 为百分点。金融、地产和 REIT 不套用企业现金流模型。覆盖范围以本次同步档案为准，行情快照不是实时行情。</p>
    </div>
  );
}
