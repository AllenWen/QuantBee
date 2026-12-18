import { BookOpen, ChevronDown, Database, ExternalLink, FileSearch, ShieldAlert } from 'lucide-react';
import { ResearchStatus } from '@/components/Common';
import type { Company } from '@/lib/types';

export function Research({ company: c }: { company: Company }) {
  return (
    <section className="sheet-panel panel">
      <div className="sheet-heading">
        <h2><FileSearch />研究结论</h2>
        <span className="inline-flex items-center gap-2 text-[13px] text-muted">
          {c.updated_at && c.updated_at.slice(0, 10)}<ResearchStatus status={c.research_status} />
        </span>
      </div>
      <p className="rounded-lg bg-canvas px-3 py-2.5 text-sm leading-relaxed text-secondary">
        {c.one_sentence_thesis || '尚未形成研究结论。'}
      </p>
      <dl className="research-text">
        <div><dt>商业模式与护城河</dt><dd>{c.business_moat || '暂未记录'}</dd></div>
        <div><dt>财务排雷</dt><dd>{c.forensic_check || '暂未记录'}</dd></div>
        <div><dt className="flex items-center gap-1.5"><ShieldAlert size={16} className="text-[#b6820e]" />唯一死穴（核心反证）</dt>
          <dd>{c.kill_switch || '暂未记录'}</dd>
        </div>
      </dl>
    </section>
  );
}

const docTypes: Record<string, string> = {
  annual_report: '年报', interim_report: '中报', quarterly_report: '季报', prospectus: '招股书',
  exchange_inquiry: '交易所问询', exchange_reply: '问询回复', announcement: '公告',
  official_ir: '官方 IR', regulatory_record: '监管记录',
};

export function Evidence({ company: c }: { company: Company }) {
  const { warnings = [], gaps = [], sources, synced_at } = c.data_quality;
  return (
    <>
      <section className="sheet-panel panel">
        <div className="sheet-heading">
          <h2><BookOpen />一手证据</h2><span className="text-[13px] text-muted">{c.citations.length} 条</span>
        </div>
        {c.citations.length === 0 ? <p className="text-sm text-muted">暂无一手披露引用。</p> : (
          <ol className="evidence-list">
            {c.citations.map((item, i) => (
              <li key={`${i}-${item.url}`}>
                <div className="flex items-baseline gap-2 text-sm font-semibold">
                  <span className="font-normal text-muted">[{i + 1}]</span>
                  {/^https?:\/\//.test(item.url) ? (
                    <a href={item.url} target="_blank" rel="noopener noreferrer" className="hover:underline">
                      {item.title}<ExternalLink className="ml-1 inline" size={14} />
                    </a>
                  ) : <span>{item.title}</span>}
                </div>
                <p>{[docTypes[item.doc_type], item.publisher, item.period].filter(Boolean).join(' · ')}</p>
                {item.note && <p>{item.note}</p>}
              </li>
            ))}
          </ol>
        )}
      </section>
      <section className="sheet-panel panel">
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
    </>
  );
}
