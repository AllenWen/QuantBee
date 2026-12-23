'use client';

import Link from 'next/link';
import { ArrowUpRight, BookOpenText, ChevronDown, FileText, Scale, Shield, Wallet } from 'lucide-react';
import { Citation, Interval, Pauses, quote, unitName, useRelease } from '@/components/Desk';
import { companyUrl, conclusionStatus, number, percent, verdicts } from '@/lib/format';
import { categories, factorUrls, methodNames, type Assertion, type Revision, type Statement, type Thesis } from '@/lib/desk';
import type { CompanyData } from '@/lib/types';

const stages = { APPROVED: '复核通过', DISPUTED: '实质争议', NEEDS_WORK: '需修订', UNREVIEWED: '待独立复核' };
const trends = { STABLE: '稳定', WIDENING: '变宽', NARROWING: '变窄', UNCERTAIN: '待确认', WEAK: '偏弱' };
const trading = { TRADING: '有成交', SUSPENDED: '停牌', UNKNOWN: '交易状态待核' };
const labels: Record<string, string> = {
  offering: '产品或服务', user: '谁使用', buyer: '谁采购', payer: '谁付款', why_pay: '为何付钱', unit_cash: '一单位留下的现金', growth_cost: '增量成本和占款',
  moat: '竞争者难抢的原因', alternative: '另一种解释', test: '区分证据', to_common: '普通股东所得',
  rationale: '便宜的原因', why_wait: '为什么值得等', counter: '最强反证', withdraw: '撤回条件', sensitivity: '最敏感假设', downside: '下行情景',
  collections: '应收回款', inventory: '存货变现', restrictions: '使用限制', priority_claims: '优先索偿', distribution: '回流普通股',
  waiting_cost: '等待期消耗', largest_loss: '最大折损', customer_cohorts: '存量与新增', reinvestment: '再投资回报', capex_split: '维持与成长', cycle: '跨周期依据', price_test: '现价隐含要求',
  original: '原件与定位', assumptions: '关键假设', calculation: '独立复算', specificity: '公司特有性',
  current_assets: '流动资产', total_liabilities: '负债合计', senior_claims_ex_liabilities: '负债外优先索偿', receivables: '应收', inventories: '存货', restricted_cash: '受限资金',
  maintenance_capex: '维持支出', growth_capex: '成长支出', capex: '资本支出', non_common_cash: '非普通股现金', equity: '合并总权益', da: '折旧及摊销',
  interest_debt: '含租赁有息债务', minority_interest: '少数权益', preferred_equity: '优先股', excess_cash: '可用超额现金', ocf: '经营净现金流', consolidated_net_income: '合并净利',
  operating_ebit: '经营 EBIT', operating_wc_change: '经营营运资金增量', diluted_shares: '稀释股数（股）', average_invested_capital: '平均投入资本', tax_rate: '税率（小数）',
  receivables_rate: '应收回收率', inventory_rate: '存货回收率', restricted_rate: '受限回收率', other_rate: '其他回收率', taxes: '税款', disposal_cost: '处置开支', annual_burn: '年消耗', years: '等待年数', payout_rate: '分配比例',
  discount_rate: '折现率', cash_factor: '现金调整系数', growth: '前五年增速', ncav: '账面 NCAV', costs: '各项折损', largest: '最大折损项', other: '其他资产', burn: '累计消耗',
  not_distributed: '未分配', time_cost: '时间成本', value: '普通股现值', annual_cash: '逐年现金', annual_cash_per_share: '逐年每股现金', normalized_cash: '跨周期现金', base_cash: '起始现金', pv_multiple: '现值倍数',
};

export function CompanyDossier({ issuer, pointer }: CompanyData) {
  const { historical } = useRelease();
  const d = issuer.dossier;
  const view = d.securities.find(r => r.ticker === pointer.ticker)!;
  const rd = d.reading;
  const active = d.history.filter(h => h.current);
  const fx = issuer.valuations.find(r => r.ticker === pointer.ticker)?.fx;
  return <div className="col-span-full desk company-dossier">
    <section className="business panel">
      <div className="section-line"><h2><BookOpenText size={19} />这家公司怎么赚钱</h2>
        <span className="stamp">{active.length ? '分路线研究' : rd?.status === 'SKIP' ? '初读 · 略过' : rd?.status === 'DEEP_DIVE' ? '初读 · 待深挖' : rd ? '待补原文' : '本轮未读'}</span>
      </div>
      {active.map(({report: r,state}) => <div key={r.research_id} className="business-story">
        <b>{methodNames[r.route]} · {stages[state]}</b><p className="story">{r.business.offering.text}</p>
        <dl className="questions">
          <div><dt>谁掏钱</dt><dd>{r.business.user.text} {r.business.buyer.text} {r.business.payer.text} {r.business.why_pay.text}</dd></div>
          <div><dt>一笔生意</dt><dd>{r.business.unit_cash.text} {r.business.growth_cost.text}</dd></div>
          <div><dt>股东所得</dt><dd>{r.business.to_common.text}</dd></div>
        </dl></div>)}
      {!active.length && (rd?.source ? <>
        {rd.business && <p className="story">{rd.business}</p>}
        <p>{rd.fact}</p>
        <p className="micro mt-2">来自 {rd.source.title} · {rd.source.locator} · 初读不代表独立复核</p>
      </> : <p>{rd?.reason || '本轮还没有可核验的原文阅读记录。不能用财务指标推断谁愿意付钱，或普通股东能留下多少。'}</p>)}
    </section>
    <div className="dossier-pair">
      <section className="panel reasoning">
        <h2><Shield size={18} />护城河与反证</h2>
        {active.map(({report:r,state}) => <div key={r.research_id}>
          <strong>{methodNames[r.route]} · {trends[r.moat_trend]} · {stages[state]}</strong>
          <p>{r.business.moat.text}</p>
          <dl className="questions">
            <div><dt>反面解释</dt><dd>{r.business.alternative.text}</dd></div>
            <div><dt>如何区分</dt><dd>{r.business.test.text}</dd></div>
          </dl><p className="pitfall"><b>最可能看错　</b>{r.argument.counter.text}</p>
        </div>)}
        {!active.length && <><p className="font-semibold">尚未形成经独立复核的竞争判断。</p>
          {rd?.pitfall && <p className="pitfall"><b>最可能看错　</b>{rd.pitfall}</p>}
          {rd?.source && <p>{rd.reason}</p>}
          {!rd?.source && <p className="micro">客户选择、替换难度和反面解释待查。资产回收路线不要求强护城河。</p>}</>}
      </section>
      <section className="panel reasoning price-view" aria-label={historical ? '历史报价与保守区间' : '现价与保守区间'}>
        <h2><Wallet size={18} />{historical ? `历史报价与估值 · ${d.as_of}` : '按这个价格有多少余地'}</h2>
        <div className="flex flex-wrap justify-between gap-2 items-end">
          <b className="text-xl">{quote(pointer.price,pointer.currency)}</b>
          <span className="micro">{pointer.price_date || '缺行情'} · {trading[view.trading_status]}</span></div>
        {view.routes.map(r => <div className="route-value" key={r.research_id}>
          <Interval item={r} currency={pointer.currency} />
          <p>{r.price_test}</p><p><b>{r.meets_policy ? '撤回条件' : '停止跟踪'}　</b>{r.withdraw}</p>
          <p className="micro">判断于 {r.decision_as_of} · 有效至 {r.expires_on}</p>
        </div>)}
        {view.paused.length > 0 && <div className="notice caution mt-3"><Pauses rows={view.paused} /></div>}
        {!view.routes.length && <>
          <p className="my-3"><strong>暂不能给出每股价值区间或折价。</strong></p>
          {view.market_issues.length > 0 && !view.paused.length && <p className="pitfall">{view.market_issues.join('；')}</p>}
          {!view.paused.length && <p>没有经独立复核的有效路线估值。因子排名、旧版初筛和价格下跌都不作替代。</p>}
        </>}
        <details className="fold"><summary>查看总股本与报价口径 <ChevronDown /></summary>
          <p>发行主体普通股总股本：{number(view.total_shares,0)} 股</p>
          <p>本地挂牌：{number(view.listing_shares,0)} 股（不用作整司分母）</p>
          <p>报价来源：{pointer.price_source || '—'} · 财报币种 {issuer.financial_currency || '—'}</p>
          {fx && <p>1 {fx.from_currency} = {fx.fx_rate} {pointer.currency} · {fx.fx_date} · {fx.fx_source}</p>}
        </details>
      </section>
    </div>
    <div className="evidence-stack">
      {d.history.map(h => <Report key={h.report.research_id} revision={h} />)}
      {!!d.events.length && <details className="panel fold dossier-fold"><summary>新财报与重大事项（{d.events.length}）<ChevronDown /></summary>
        {d.events.map(e => <div key={e.event_id}><b>{e.ticker || '发行主体'} · {e.detail}</b>
          {e.total_shares && <p>公告后普通股总股本 {number(e.total_shares,0)} 股，须与变更后行情一致。</p>}
          <Citation source={e.source} /></div>)}</details>}
      {rd?.source && <details className="panel fold dossier-fold">
        <summary><span><FileText size={17} />初读原文与定位 · {rd.package_id}</span><ChevronDown /></summary>
        <p>{rd.fact}</p><p>{rd.reason}</p>{rd.pitfall && <p>{rd.pitfall}</p>}
        <Citation source={rd.source} />
        <p className="micro">{rd.agent} · {rd.reading_id} · 阅读 {rd.read_on} · 基准 {rd.decision_as_of}</p><code className="hash">名册 {rd.roster_version}</code>
      </details>}
      <details className="panel fold dossier-fold">
        <summary><span><Scale size={17} />因子线索与合并财报摘录 · {d.statements.length} 份</span><ChevronDown /></summary>
        <p className="micro">仅供安排研究时间，账面值不等于普通股可回收价值。</p>
        {(['GRAHAM','BUFFETT'] as const).map(k => {
          const f = view.factors[k];
          return <div key={k} className="factor-check">
            <Link className="ink-link" href={factorUrls[k]} prefetch={false}>{methodNames[k]}因子榜 <ArrowUpRight size={14} /></Link>
            {'reasons' in f ? <p>{categories[f.category]} · {f.reasons.join('；')}</p> : <>
              <p>{historical && `${d.as_of} 历史排名 · `}第 {f.rank} 名 · {'ncav' in f ? `每股 NCAV ${number(f.ncav_per_share,3)} ${f.currency}，价格为其 ${number(f.multiple,3)} 倍` : `正常化 FCFF / EV ${percent(f.fcff_yield)}`} · 财报可用 {f.available_on}</p>
              <p>{f.reason} {f.risks.join('；')}</p></>}
          </div>;
        })}
        {d.statements.map(s => <StatementNotes statement={s} key={s.statement_id} />)}
      </details>
    </div>
    <Link href="/ledger/" className="ink-link justify-self-start" prefetch={false}>返回研究台账 <ArrowUpRight size={15} /></Link>
  </div>;
}

function StatementNotes({ statement: s }: { statement: Statement }) {
  return <details className="fold filing">
    <summary>合并财报 {s.source.period_end} · 可用 {s.available_on} · {s.source.currency} / {unitName[s.source.unit]}<ChevronDown /></summary>
    <p className="micro">{s.statement_id} · 摘录人 {s.agent} · 仅列已核对的字段，未披露不按零处理。</p>
    {s.risk_notes?.map(r => <p className="pitfall" key={r}>{r}</p>)}
    <dl>{Object.entries(s.values).map(([key,v]) => <div className="field-note" key={key}><dt>{labels[key] || key}</dt>
      <dd><b>{v.toLocaleString('en-US',{maximumFractionDigits: 16})}</b><p className="micro">{s.locators[key]}</p></dd>
    </div>)}</dl>
    <Citation source={s.source} />
  </details>;
}

function Claims({ items }: {items: Record<string,Assertion>}) {
  return <dl className="questions">{Object.entries(items).map(([k,v]) => <div key={k}>
    <dt>{labels[k] || k}</dt><dd>{v.text}<small>　[{v.evidence_ids.join(' · ')}]</small></dd></div>)}</dl>;
}

function Report({ revision: h }: { revision: Revision }) {
  const r = h.report;
  return <details className="panel fold dossier-fold">
    <summary><span><BookOpenText size={17} />{methodNames[r.route]} · {h.current ? stages[h.state] : `历史版本 / ${stages[h.state]}`} · 估值、反证、原文与复核</span><ChevronDown /></summary>
    <p><b>{conclusionStatus[r.conclusion]} · {r.reliability === 'SENSITIVE' ? '假设敏感，暂不能估值' : '可复算'}</b>　{r.author_agent} · 判断 {r.decision_as_of} · 有效至 {r.expires_on}</p>
    <p className="micro">{r.research_id} · {r.created_on} 提交 · 这里是报告原判断，是否仍适用以本证券上方的定价状态为准。</p>
    {r.parent_research_id && <p>修订 {r.parent_research_id}：{r.revision_note}</p>}
    <h3>生意与竞争机制</h3><Claims items={r.business} />
    <h3>估值依据、风险与撤回条件</h3><Claims items={r.argument} />
    <p><b>已知范围　</b>{r.knowledge_scope}</p>
    {r.to_verify.map(line => <p key={line}><b>待验证　</b>{line}</p>)}
    <Bridge report={r} />
    <h3>证据原件</h3>{r.evidence.map(s => <div key={s.id}><b>[{s.id}]</b><Citation source={s} /></div>)}
    <h3>独立复核</h3>
    {!h.reviews.length && <p>尚无独立复核。</p>}
    {h.reviews.map(v => <div className="check" key={v.review_id}>
      <b>{verdicts[v.verdict]} · {v.reviewer_agent} · {v.reviewed_on}</b><p>{v.judgement}</p>
      {v.unresolved.map(text => <p className="pitfall" key={text}>分歧 · {text}</p>)}
      <dl className="questions">{Object.entries(v.checks).map(([k,test]) => <div key={k}><dt>{labels[k]}</dt>
        <dd>{test.passed ? '通过' : '待修正'} · {test.note}</dd></div>)}</dl>
      <code className="hash">报告 SHA-256 {v.content_sha256}</code>
      <details className="fold"><summary>独立重录与复算明细 <ChevronDown /></summary>
        {v.checked_sources.map(s => <Citation key={s.id} source={s} />)}
        {Object.entries(v.checked_amounts).map(([id,values]) => <div key={id}><b>{id}</b><DataPairs rows={values} /></div>)}
        {v.recalculation && <p>复算普通股现值（{v.recalculation.currency}） {v.recalculation.low} – {v.recalculation.high}</p>}
      </details>
    </div>)}
  </details>;
}

function DataPairs({ rows }: {rows: Record<string,unknown>}) {
  return <dl className="values">{Object.entries(rows).map(([k,v]) => <div key={k}><dt>{labels[k] || k}</dt>
    <dd>{Array.isArray(v) ? v.join(' / ') : v && typeof v === 'object' ? <DataPairs rows={v as Record<string,unknown>} /> :
      v == null ? '—' : labels[String(v)] || String(v)}</dd></div>)}</dl>;
}

function Bridge({ report: r }: { report: Thesis }) {
  const c = r.calculation;
  if (!c || !r.assumptions) return <p className="notice caution">暂不能可靠估值，不显示价格区间。</p>;
  return <details className="fold filing"><summary>程序复算 · {c.formula} · 原币 {c.currency} <ChevronDown /></summary>
    <p>{r.route === 'GRAHAM' ? '从账面 NCAV 扣不重叠的分项折损、税费及消耗，按实际回流比例与等待期折现。' :
      '逐年经营现金扣维持、成长开支和非普通股现金。总额中位数与每股中位数按末年稀释股数还原后取低，调整后推演五年，第六年起零增长。'}</p>
    <p className="micro">以下是当时假设下的整司普通股现值，不是单地挂牌市值或每股目标价。小数为复算留痕。</p>
    <div className="bridge-grid">{(['low','high'] as const).map(k => <div key={k}><h3>{k === 'low' ? '下限' : '上限'}情景</h3>
      <DataPairs rows={r.assumptions![k]} /><DataPairs rows={c.bridge[k]} /></div>)}</div>
    {Object.entries(c.statement_sha256).map(([id,sha]) => <code className="hash" key={id}>{id} · SHA-256 {sha}</code>)}
  </details>;
}
