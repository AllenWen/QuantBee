'use client';

import { useMemo, useState } from 'react';
import { ExternalLink, ShieldAlert } from 'lucide-react';
import {
  Empty, ExcellenceBadge, LoadError, Loading, Mark, PageHeading, Pagination, ResearchStatus,
} from '@/components/Common';
import { flatten, useIndex } from '@/lib/data';
import { companyUrl, number } from '@/lib/format';
import type { Excellence, Entry, MarketIndex } from '@/lib/types';

// 长期卓越候选页：只展示证据状态与最强正反事实，不显示估值数字或目标价。
const groups: { keys: Excellence[]; title: string; caption: string }[] = [
  {
    keys: ['EVIDENCE_SUPPORTED'], title: '证据支持',
    caption: '已复核研究同时记录了支持与相反事实，且未见足以推翻的证据。',
  },
  {
    keys: ['CANDIDATE'], title: '候选待研',
    caption: '初筛放入候选名单，但尚无通过独立复核的长期研究。知名公司同样不会被跳过反方审查。',
  },
  {
    keys: ['DISPUTED', 'OUTDATED', 'INSUFFICIENT_DATA', 'FALSIFIED'],
    title: '有争议 / 待更新 / 证据不足 / 已证伪',
    caption: '研究存在未解决分歧、未覆盖最新披露、证据不够，或已有证据推翻了原判断。',
  },
  {
    keys: ['NOT_APPLICABLE', 'NOT_TRACKED'], title: '不适用 / 未纳入',
    caption: '行业特征不适用该研究框架，或尚未纳入跟踪。',
  },
];

export default function ExcellencePage() {
  const { data, error, retry } = useIndex();
  if (error) return <LoadError retry={retry} />;
  return data ? <List index={data} /> : <Loading />;
}

function List({ index }: { index: MarketIndex }) {
  const rows = useMemo(() => flatten(index), [index]);
  const grouped = groups.map(group => ({
    ...group,
    items: rows.filter(row => group.keys.includes(row.excellence_status)),
  }));
  return (
    <>
      <PageHeading
        title="长期卓越候选"
        date={index.generated_at ? index.generated_at.slice(0, 10) : null}
        caption="候选来自初筛与研究的证据状态，不是评分结果；本页没有星级、没有综合分，也不显示目标价。"
      />
      <section className="panel mb-5 px-5 py-4 text-[13px] leading-relaxed text-muted" aria-label="研究框架说明">
        <p>长期研究必须同时记录支持与相反事实，覆盖经营质量、每股价值、适应变化、资本与治理四类证据，并给出最强反证。</p>
        <p className="mt-1">证据状态只随已通过独立复核的研究变动；状态可以被推翻（已证伪），也可以过时（待更新）。书籍只用来提出研究问题，不参与评分。</p>
      </section>
      {grouped.map(group => <GroupBlock key={group.title} {...group} />)}
    </>
  );
}

function GroupBlock({ title, caption, items }: { title: string; caption: string; items: Entry[] }) {
  const [page,setPage] = useState(1);
  const size = 12;
  return (
    <section className="mb-6" aria-label={title}>
      <h2 className="mb-1 flex items-center gap-2 text-lg font-semibold">
        {title}<span className="text-sm font-medium text-muted">{number(items.length, 0)} 只</span>
      </h2>
      <p className="mb-3 text-[13px] text-muted">{caption}</p>
      {items.length === 0 ? (
        <div className="panel"><Empty title="暂无公司" /></div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {items.slice((page - 1) * size, page * size).map(item => <Card key={item.ticker} item={item} />)}
        </div>
      )}
      {items.length > size && <div className="mt-4"><Pagination page={page} pageSize={size} total={items.length} unit="只" onPage={setPage} /></div>}
    </section>
  );
}

function Card({ item }: { item: Entry }) {
  return (
    <article className="panel p-5" aria-label={`${item.name} 证据状态`}>
      <div className="flex items-center gap-3">
        <Mark company={item} />
        <div className="min-w-0 grow">
          <h3 className="text-lg"><a className="hover:underline" href={companyUrl(item.ticker)}>{item.name}</a></h3>
          <div className="mt-0.5 truncate text-xs text-muted">{item.ticker} · {item.sector}</div>
        </div>
        <ExcellenceBadge status={item.excellence_status} />
      </div>
      <dl className="mt-4 space-y-2 border-t border-line pt-4 text-[13px] leading-relaxed">
        <div className="flex gap-2">
          <dt className="w-20 shrink-0 text-muted">研究状态</dt>
          <dd><ResearchStatus status={item.research_status} /></dd>
        </div>
        <div className="flex gap-2">
          <dt className="w-20 shrink-0 text-muted">最强支持</dt>
          <dd className="min-w-0">{item.excellence_support
            ? <span className="text-gain">{item.excellence_support}</span>
            : <span className="text-muted">尚无已复核的支持事实</span>}</dd>
        </div>
        <div className="flex gap-2">
          <dt className="w-20 shrink-0 text-muted">最强反证</dt>
          <dd className="min-w-0">{item.excellence_counter
            ? <span className="text-loss">{item.excellence_counter}</span>
            : <span className="text-muted">尚无已复核的反证</span>}</dd>
        </div>
        {item.research_status === 'DISPUTED' && (
          <p className="flex items-center gap-1.5 text-loss">
            <ShieldAlert size={14} />研究存在未解决分歧，各方结论见公司页。
          </p>
        )}
      </dl>
      <a className="text-link mt-4 inline-flex items-center gap-1 border-t border-line pt-4 text-sm"
        href={companyUrl(item.ticker)}>
        查看完整证据 <ExternalLink size={14} />
      </a>
    </article>
  );
}
