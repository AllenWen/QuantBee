'use client';

import Link from 'next/link';
import { useState, type ReactNode } from 'react';
import { ArrowUpRight, ChevronDown, FileSpreadsheet, ListFilter, Search, TriangleAlert } from 'lucide-react';
import { Loading, Pagination } from '@/components/Common';
import { Basis, Broken, DeskHeading, quote, useRelease } from '@/components/Desk';
import { useFactor } from '@/lib/data';
import { categories, methodNames, type Buffett, type Exclusion, type FactorView, type Graham, type Method } from '@/lib/desk';
import { amount, companyUrl, number, percent } from '@/lib/format';

export function FactorBoard({ method }: { method: Method }) {
  const { data, error, retry } = useFactor(method);
  const release = useRelease();
  if (error || (data && (data.route !== method || data.status !== release.status || data.as_of !== release.as_of ||
      data.market_date !== release.market_date || data.coverage?.securities !== release.securities ||
      !data.coverage || !data.policy || !Array.isArray(data.rows) || !Array.isArray(data.excluded) ||
      data.rows.length + data.excluded.length !== data.coverage.securities))) return <Broken retry={retry} />;
  if (!data) return <Loading label="正在读取已发布的因子线索" />;
  const p = data.policy;
  return <div className="desk">
    <DeskHeading title={`${methodNames[method]}因子榜`}>只提供深挖线索，不改变名册顺序，也不是研究结论。{p.order}</DeskHeading>
    <section className="panel method-card" aria-label="计算方法">
      <div className="flex justify-between gap-2 items-center flex-wrap"><h2>{method === 'GRAHAM' ? '净流动资产' : '经营质量与现金流收益率'}</h2>
        <code>{p.version}</code></div>
      <p>{method === 'GRAHAM' ? p.formula : p.requirements}</p>
      <details className="fold"><summary>完整公式、门槛与数据要求 <ChevronDown /></summary>
        <p>{method === 'GRAHAM' ? p.requirements : p.formula}</p>
        <p>{p.market_basis} 合并财务按财报币种列示；1 单位财报币种兑相应报价币种。股本按股，报价按股，排序和标记不使用显示舍入值。</p>
        <p>仅用有原件定位的合并年报，按可用日取每年最新版本。财年末距核验日不超过 {p.max_annual_days} 天，行情不超过 {p.max_quote_days} 天，汇率不超过 {p.max_fx_days} 天。未披露不填零。</p>
      </details>
    </section>
    <div className="coverage-line">
      <span>本榜财务字段齐备 <b>{number(data.coverage.complete_issuers,0)} / {number(data.coverage.issuers,0)}</b> 家</span>
      <span>具备可用行情、股本与汇率 <b>{number(data.coverage.market_ready_securities,0)} / {number(data.coverage.securities,0)}</b> 只</span>
    </div>
    <div className="section-line"><h2>{release.historical ? `历史排序 · ${release.as_of}` : '排序结果'} <span>{data.status === 'READY' ? `${number(data.rows.length, 0)} 只` : '暂停'}</span></h2>
      <a className="ink-link" href="#excluded">查看未入榜原因 <ChevronDown size={15} /></a></div>
    {data.status === 'STALE' ? <p className="notice caution">等待有效报价后重新排序。</p> :
      data.rows.length === 0 ? <div className="panel no-rows" role="status"><FileSpreadsheet />
        <div><b>本期没有符合全部条件的证券</b><p>{!data.coverage.complete_issuers ? '还没有一家备齐全部财务字段。这是资料缺口，不能据此判断全市场都不达标。' : '缺数、不适用和未达门槛分别列在下方，不靠填零或放宽条件补足名次。'}</p></div>
      </div> : <Rankings view={data} />}
    <Exclusions excluded={data.excluded} />
  </div>;
}

function Rankings({ view }: { view: FactorView }) {
  const [page, setPage] = useState(1);
  const size = 20;
  const g = view.route === 'GRAHAM';
  return <section className="panel ranking" aria-label="因子排序">
    <div className="rank-grid table-labels" aria-hidden="true">
      <span>序</span><span>证券 / 研究</span><span>每股报价</span><span>{g ? '每股 NCAV' : '三年 ROIC 中位'}</span>
      <span>{g ? '合并净利' : '现金转化'}</span><span>{g ? '经营现金流' : '债务 / 权益'}</span>
      <span>{g ? '价格 / NCAV ↑' : 'FCFF / EV ↓'}</span>
    </div>
    {view.rows.slice((page-1)*size, page*size).map(r => <Ranked row={r} key={r.ticker} />)}
    {view.rows.length > size && <div className="p-4"><Pagination page={page} pageSize={size} total={view.rows.length} unit="只" onPage={setPage} /></div>}
  </section>;
}

function Metric({ label, children, note }: { label: string; children: ReactNode; note?: ReactNode }) {
  return <div className="rank-number"><span className="mobile-label">{label}</span><b>{children}</b>{note && <small>{note}</small>}</div>;
}

function Ranked({ row: r }: { row: Graham | Buffett }) {
  const g = 'ncav' in r;
  return <article className="ranked" aria-label={`${r.rank} ${r.name}`}>
    <div className="rank-grid">
      <span className="rank-id">{r.rank}</span>
      <div className="rank-company"><Link href={companyUrl(r.ticker)} prefetch={false} className="company-link">{r.name} <ArrowUpRight />
        <span>{r.ticker} · {r.research_state}</span></Link></div>
      <Metric label="报价" note={r.price_date}>{quote(r.price, r.currency)}</Metric>
      {g ? <>
        <Metric label="每股 NCAV">{number(r.ncav_per_share, 3)} {r.currency}</Metric>
        <Metric label="合并净利">{amount(r.consolidated_net_income, r.financial_currency)}</Metric>
        <Metric label="经营现金流">{amount(r.ocf, r.financial_currency)}</Metric>
        <Metric label="价格 / NCAV" note={<>{r.below_two_thirds && <span className="stamp green">低于 2/3</span>}{r.below_one && <span className="stamp green">低于 1</span>}</>}>{number(r.multiple, 3)}×</Metric>
      </> : <>
        <Metric label="三年 ROIC 中位数">{percent(r.median_roic)}</Metric>
        <Metric label="现金转化">{percent(r.cash_conversion)}</Metric>
        <Metric label="债务 / 权益">{percent(r.leverage)}</Metric>
        <Metric label="FCFF / EV">{percent(r.fcff_yield)}</Metric>
      </>}
    </div>
    <div className="rank-foot">
      <span className="micro">财年末 {r.period_end} · 财报可用 {r.available_on}</span>
      {!!r.risks.length && <p><TriangleAlert size={14} />{r.risks.join('；')}</p>}
    </div>
    <details className="fold raw-data"><summary>入榜原因与计算原值 <ChevronDown /></summary>
      <p>{r.reason} {r.basis} · 金额单位 {r.financial_currency}，未缩写</p>
      <Basis row={r} />
      {g ? <Values rows={[
        ['流动资产', r.current_assets], ['总负债',r.total_liabilities], ['负债外优先索偿',r.senior_claims_ex_liabilities],
        ['普通股 NCAV',r.ncav], ['合并净利',r.consolidated_net_income], ['经营净现金流',r.ocf],
      ]} /> : <>
        <Values rows={[
          ['正常化 FCFF 中位数',r.normalized_fcff], ['合并 EV',r.ev], ['含租赁有息债务',r.interest_debt],
          ['总权益', r.equity], ['优先股', r.preferred_equity], ['少数权益', r.minority_interest], ['可用超额现金', r.excess_cash],
        ]} />
        <div className="series">{r.series.map(y => <div key={y.period_end}><b>{y.period_end}</b><p className="micro">可用 {y.available_on}</p>
          <Values rows={[
            ['经营 EBIT',y.operating_ebit], ['税率',percent(y.tax_rate)], ['折旧摊销',y.da], ['全部资本支出',y.capex],
            ['经营营运资金增量',y.operating_wc_change], ['平均投入资本',y.average_invested_capital], ['合并净利',y.consolidated_net_income],
            ['经营净现金流',y.ocf], ['ROIC',percent(y.roic)], ['FCFF',y.fcff], ['正常化 FCFF',y.normalized],
          ]} /></div>)}</div>
      </>}
      <Link href={companyUrl(r.ticker)} prefetch={false} className="ink-link mt-2">查看公司研究、报表与原文 <ArrowUpRight size={15} /></Link>
    </details>
  </article>;
}

function Values({ rows }: {rows: [string, string | number][]}) {
  return <dl className="values">{rows.map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{typeof v === 'number' ? v.toLocaleString('en-US', {maximumFractionDigits: 6}) : v}</dd></div>)}</dl>;
}

function Exclusions({ excluded }: { excluded: Exclusion[] }) {
  const [filter,setFilter] = useState('');
  const [query,setQuery] = useState('');
  const [page,setPage] = useState(1);
  const size = 12;
  const q = query.trim().toLowerCase();
  const rows = excluded.filter(r => (!filter || r.category === filter) &&
    `${r.ticker} ${r.issuer_id} ${r.name} ${r.reasons.join(' ')}`.toLowerCase().includes(q));
  return <section id="excluded" aria-label="未入榜明细">
    <div className="section-line"><h2>未入榜 <span>{number(excluded.length,0)} 只</span></h2>
      <label className="input-box"><Search size={15} /><input aria-label="搜索未入榜证券" placeholder="公司、代码或原因" value={query}
        onChange={e => {setQuery(e.target.value);setPage(1);}} /></label>
    </div>
    <div className="panel exclusions">
      <div className="tabs" role="group" aria-label="未入榜类别"><ListFilter size={16} />
        {Object.entries({'':'全部', ...categories}).map(([id,label]) => <button key={id} aria-pressed={filter === id}
          onClick={() => {setFilter(id);setPage(1);}}>{label} <span>{number(id ? excluded.filter(r => r.category === id).length : excluded.length,0)}</span></button>)}
      </div>
      {!rows.length && <p className="p-6 text-secondary">没有符合筛选条件的记录。</p>}
      {rows.slice((page-1)*size,page*size).map(r => <div className="excluded-row" key={r.ticker}>
        <Link href={companyUrl(r.ticker)} className="company-link" prefetch={false}>{r.name} <ArrowUpRight /><span>{r.ticker}</span></Link>
        <span className="stamp">{categories[r.category]}</span>
        <div><p>{r.reasons.join('；')}</p><p className="micro">财报可用 {r.available_on || '—'} · 报价 {r.price_date || '—'} · {r.research_state}</p></div>
      </div>)}
      {!!rows.length && <div className="p-4"><Pagination page={page} total={rows.length} pageSize={size} unit="只" onPage={setPage} /></div>}
    </div>
  </section>;
}
