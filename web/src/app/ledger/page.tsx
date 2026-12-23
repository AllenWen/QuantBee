'use client';

import { Suspense, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { ArrowUpRight, BookOpenText, ChevronDown, FileSearch, FolderArchive, ListOrdered, Search } from 'lucide-react';
import { Broken, Citation, DeskHeading } from '@/components/Desk';
import { Loading, Pagination } from '@/components/Common';
import { useLedger } from '@/lib/data';
import type { Ledger } from '@/lib/desk';
import { companyUrl, number } from '@/lib/format';

export default function LedgerPage() {
  const { data, error, retry } = useLedger();
  if (error || (data && (!Array.isArray(data.packages) || !Array.isArray(data.entries) ||
      !Array.isArray(data.leads) || !Array.isArray(data.follow_up) || data.entries.length !== data.read_count))) {
    return <Broken retry={retry} />;
  }
  if (!data) return <Loading label="正在打开阅读台账" />;
  return <div className="desk">
    <DeskHeading title="研究台账">按发行主体编号从 A 到 Z 读原件。A / H 只读一次，财务预筛、历史标签和待补原文都不计入进度。</DeskHeading>
    <Progress book={data} />
    <Suspense fallback={<Loading label="正在读取明细" />}>
      <ReadingList book={data} />
    </Suspense>
    <div className="archive-bar"><FolderArchive size={16} />旧记录单独保存
      <Link className="ink-link" href="/archive/" prefetch={false}>历史翻查记录 <ArrowUpRight size={14} /></Link>
      <Link className="ink-link" href="/tasks/" prefetch={false}>历史任务 <ArrowUpRight size={14} /></Link>
    </div>
  </div>;
}

function Progress({ book: b }: { book: Ledger }) {
  const next = b.packages.find(p => !!p.next_issuer_id);
  const [page,setPage] = useState(1);
  const size = 10;
  return <section className="panel packet" aria-label="名册与续读断点">
    <div className="packet-status">
      <div><h2><BookOpenText size={17} />已核验原文</h2>
        <p><b>{number(b.read_count,0)}</b> / {number(b.total,0)} 家发行主体</p>
        <progress max={b.total} value={b.read_count} aria-label="已读主体" /></div>
      <div><h2><ListOrdered size={17} />当前工作包</h2>
        <p><strong>{next?.package_id || '全部完成'}</strong>{next && ` · ${next.read_count} / ${next.count} 家`}</p>
        {next && <p>{next.range_start} → {next.range_end}</p>}
      </div>
      <div><h2><FileSearch size={17} />最早未核验</h2>
        {b.next_issuer_id ? <><p><strong>{b.next_name}</strong></p>
          <p>{b.next_issuer_id} {b.next_tickers.map(t => <Link key={t} href={companyUrl(t)} prefetch={false} className="text-white ml-1 underline underline-offset-4">{t}</Link>)}</p>
        </> : <p>本版名册已读完</p>}</div>
    </div>
    <details className="fold">
      <summary><span>{b.frozen ? '冻结名册' : '未冻结 · 只读计划'} · 基准日 {b.decision_as_of}</span><span>查看 {b.packages.length} 个工作包 <ChevronDown /></span></summary>
      <code className="hash">名册版本　{b.roster_version}</code>
      {b.register_sha256 && <code className="hash">主体登记　{b.register_sha256}</code>}
      <p>每包最多 {b.package_size} 家，区间包含首尾两家。以下断点是包内最早尚未读到原件的主体。</p>
      <div className="packet-grid packet-labels"><span>工作包</span><span>发行主体区间</span><span>已读</span><span>包内断点</span></div>
      {b.packages.slice((page-1)*size,page*size).map(p => <div className="packet-grid" key={p.package_id}>
        <b>{p.package_id}</b><span>{p.range_start} → {p.range_end}</span><span>{p.read_count} / {p.count}</span><span>{p.next_issuer_id || '已读完'}</span></div>)}
      {b.packages.length > size && <div className="mt-4"><Pagination page={page} total={b.packages.length} pageSize={size} onPage={setPage} unit="包" /></div>}
    </details>
  </section>;
}

function ReadingList({ book }: { book: Ledger }) {
  const initial = useSearchParams().get('view') === 'leads' ? 'DEEP_DIVE' : 'all';
  return <Notes key={initial} book={book} initial={initial} />;
}

function Notes({ book: b, initial }: { book: Ledger; initial: string }) {
  const [mode,setMode] = useState(initial);
  const [page,setPage] = useState(1);
  const [text,setText] = useState('');
  const size = 10;
  const leads = new Map(b.leads.map(r => [r.issuer_id,r]));
  const groups = [
    ['all', '逐家阅读', b.entries.length], ['DEEP_DIVE','深挖线索',b.leads.length],
    ['SKIP','略过理由',b.entries.filter(r => r.status === 'SKIP').length], ['missing','待补原文',b.follow_up.length],
  ] as const;
  const q = text.trim().toLowerCase();
  const items: Array<Ledger['entries'][number] | Ledger['follow_up'][number]> = mode === 'missing' ? b.follow_up : b.entries.filter(r => mode === 'all' || mode === r.status);
  const filtered = items.filter(r => `${r.issuer_id} ${r.name} ${r.tickers.join(' ')} ${r.reason} ${'fact' in r ? `${r.fact} ${r.business || ''} ${r.package_id}` : ''}`.toLowerCase().includes(q));
  return <section aria-label="原文阅读明细">
    <div className="section-line"><h2>阅读记录</h2>
      <label className="input-box"><Search size={16} /><input aria-label="搜索阅读记录" placeholder="公司、代码、工作包或关键词" value={text} onChange={e => {setText(e.target.value);setPage(1);}} /></label>
    </div>
    <div className="panel notes">
      <div className="tabs" role="group" aria-label="阅读类型">{groups.map(([value,name,count]) =>
        <button key={value} aria-pressed={mode === value} onClick={() => {setMode(value);setPage(1);}}>{name} <span>{number(count,0)}</span></button>)}</div>
      {mode === 'DEEP_DIVE' && <p className="notice caution m-4">初读待核，不等于已确认的好生意或可兑现的折价。独立复核与分歧见公司档案。</p>}
      {!filtered.length && <p role="status" className="p-8 text-secondary text-center">{q ? '未找到符合条件的记录。' : mode === 'missing' ? '目前没有登记为待补原文的记录。' : '本栏暂无记录。'}</p>}
      {filtered.slice((page-1)*size,page*size).map(r => <article key={r.issuer_id} className="reading-note" aria-label={r.name}>
        <div><h3>{r.name}</h3><span className="micro">{r.issuer_id}</span>
          <div>{r.tickers.map(t => <Link href={companyUrl(t)} key={t} prefetch={false} className="ink-link">{t}<ArrowUpRight size={14} /></Link>)}</div>
          {'status' in r && <span className="micro">{r.package_id} · {r.read_on}</span>}
        </div>
        <div>
          {'status' in r ? <>
            <span className={`stamp ${r.status === 'DEEP_DIVE' ? 'gold' : ''}`}>{r.status === 'SKIP' ? '略过' : leads.get(r.issuer_id)?.state || '待深挖'}</span>
            <p className="mt-2">{r.fact}</p><p className="follow">{r.reason}</p>
            {r.source && <details className="fold"><summary><span>原文定位 · {r.source.locator}</span><ChevronDown /></summary>
              <Citation source={r.source} /><p className="micro">阅读人 {r.agent} · {r.reading_id} · 判断基准日 {r.decision_as_of}</p>
            </details>}
          </> : <><span className="stamp gold">待补原文 · 未计进度</span><p>{r.reason}</p></>}
        </div>
      </article>)}
      {!!filtered.length && <div className="p-4"><Pagination page={page} onPage={setPage} pageSize={size} total={filtered.length} /></div>}
    </div>
  </section>;
}
