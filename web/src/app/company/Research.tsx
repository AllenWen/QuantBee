import {
  BookOpen, ChevronDown, CircleHelp, Database, ExternalLink, FileSearch, GitBranch,
  MessageSquareWarning, Scale, ShieldAlert,
} from 'lucide-react';
import { ResearchStatus, ExcellenceBadge, VerdictBadge } from '@/components/Common';
import {
  amount, claimKinds, conclusionStatus as conclusionLabels, lenses, stances, topics,
} from '@/lib/format';
import type {
  Assessment, Claim, ClaimStance, ClaimTopic, Conclusion, EvidenceItem, PublicIssuer, Verdict,
} from '@/lib/types';

export function Research({ issuer }: { issuer: PublicIssuer }) {
  const items = [...issuer.assessments].sort((a, b) =>
    b.created_on.localeCompare(a.created_on) || b.research_id.localeCompare(a.research_id));
  return (
    <section className="sheet-panel panel col-span-full">
      <div className="sheet-heading">
        <h2><FileSearch />完整研究</h2>
        <span className="inline-flex items-center gap-2 text-[13px] text-muted">
          {items.length ? `${items.length} 份` : ''}<ResearchStatus status={issuer.research_status} />
        </span>
      </div>
      <p className="rounded-lg bg-canvas px-3 py-2.5 text-sm leading-relaxed text-secondary">
        {issuer.one_sentence_thesis || '尚未形成经复核的一句话结论。'}{issuer.kill_switch && (
          <span className="mt-1 block text-muted">核心反证：{issuer.kill_switch}</span>
        )}
      </p>
      {items.length === 0 ? (
        <p className="text-sm leading-relaxed text-muted">
          尚无研究报告。该公司目前只有程序化初筛，没有任何研究者提交过结论；这是如实展示，不代表负面评价。
        </p>
      ) : (
        <div className="mt-4 space-y-4">
          {items.map(item => <ResearchCard key={item.research_id} item={item} />)}
        </div>
      )}
    </section>
  );
}

function ResearchCard({ item }: { item: Assessment }) {
  const durable = item.conclusions.DURABILITY;
  const valuation = item.conclusions.VALUATION;
  const showClaims = item.research_lens !== 'VALUATION';
  return (
    <article className="rounded-xl border border-line" aria-label={`研究 ${item.research_id}`}>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-line px-4 py-3 text-[13px]">
        <strong className="text-sm">{item.research_id}</strong>
        <span className="badge bg-canvas text-secondary">{lenses[item.research_lens]}</span>
        <span className="text-muted">作者 {item.author_agent} · {item.created_on}</span>
        <span className="text-muted">判断基准日 {item.decision_as_of}</span>
        {item.parent_research_id && (
          <span className="inline-flex items-center gap-1 text-muted"><GitBranch size={13} />修订自 {item.parent_research_id}</span>
        )}
        <span className="ml-auto"><ReviewStateBadge state={item.review_state} /></span>
      </header>
      <div className="space-y-4 px-4 py-4 text-sm leading-relaxed">
        <p><span className="font-medium text-ink">研究问题：</span>{item.question}</p>
        {durable && <ConclusionBlock label="长期优势结论" conclusion={durable} />}
        {valuation && <ConclusionBlock label="保守估值结论" conclusion={valuation} />}
        {showClaims && <Claims claims={item.claims} evidence={item.evidence} counter={item.counter_evidence} />}
        {item.calculation && (
          <details className="calc-details">
            <summary>估值计算快照（{item.calculation.currency} · {item.calculation.unit}）<ChevronDown size={14} /></summary>
            <dl className="assumption-grid mt-3">
              {item.calculation.formula === 'qb-build-v1' ? (
                <>
                  <div><dt>预测年数</dt><dd>{item.calculation.yearly_schedule?.length ?? 0} 年</dd></div>
                  <div><dt>终局价值（未折现）</dt><dd>{amount(item.calculation.terminal_value, item.calculation.currency)}</dd></div>
                  <div><dt>FCF 现值 + 终局现值</dt><dd>{amount((item.calculation.pv_cash_flows ?? 0) + (item.calculation.pv_terminal_value ?? 0), item.calculation.currency)}</dd></div>
                  <div><dt>净现金</dt><dd>{amount(item.calculation.net_cash, item.calculation.currency)}</dd></div>
                </>
              ) : (
                <div><dt>所有者收益</dt><dd>{amount(item.calculation.owner_earnings, item.calculation.currency)}</dd></div>
              )}
              <div><dt>保守估值</dt><dd>{amount(item.calculation.conservative_dcf, item.calculation.currency)}</dd></div>
              <div><dt>基准估值</dt><dd>{amount(item.calculation.base_dcf, item.calculation.currency)}</dd></div>
              {item.calculation.per_share_value != null && (
                <div><dt>每股内在价值</dt><dd>{amount(item.calculation.per_share_value, item.calculation.currency)}</dd></div>
              )}
            </dl>
            <p className="mt-2 text-xs text-muted">公式 {item.calculation.formula}。计算快照冻结自研究文件；它是否仍适用于当前价格由折价率重算体现，不覆盖原研究。</p>
          </details>
        )}
        <Evidence evidence={item.evidence} />
        {item.falsification_conditions.length > 0 && (
          <div>
            <p className="mb-1.5 font-medium text-ink">可观察的推翻条件</p>
            <ul className="list-disc space-y-1 pl-5 text-secondary">
              {item.falsification_conditions.map((f, i) => (
                <li key={i}>{f.condition}{f.next_check && <span className="text-muted"> · 复查节奏：{f.next_check}</span>}</li>
              ))}
            </ul>
          </div>
        )}
        {item.reviews.length > 0 && <Reviews item={item} />}
        <KnowledgeScope scope={item.knowledge_scope} />
      </div>
    </article>
  );
}

function ConclusionBlock({ label, conclusion }: { label: string; conclusion: Conclusion }) {
  const toneClass = conclusion.status === 'SUPPORTED' ? 'text-gain'
    : conclusion.status === 'NOT_SUPPORTED' || conclusion.status === 'SUPERSEDED' ? 'text-loss'
    : 'text-secondary';
  return (
    <div className="rounded-lg bg-canvas px-3.5 py-3">
      <p className="mb-1 flex items-center gap-2 font-medium text-ink">
        {label}<span className={`badge ${conclusion.status === 'SUPPORTED' ? 'bg-gain-soft text-gain' : 'bg-white text-secondary'} ${toneClass}`}>{conclusionLabels[conclusion.status]}</span>
      </p>
      <p className="text-secondary">{conclusion.text}</p>
    </div>
  );
}

const topicOrder: ClaimTopic[] = ['OPERATING_QUALITY', 'PER_SHARE_VALUE', 'ADAPTATION', 'CAPITAL_GOVERNANCE', 'GENERAL'];

function Claims({ claims, evidence, counter }: {
  claims: Claim[]; evidence: EvidenceItem[]; counter: Assessment['counter_evidence'];
}) {
  if (!claims.length) return null;
  const grouped = topicOrder.map(topic => ({
    topic,
    support: claims.filter(c => c.topic === topic && c.stance === 'SUPPORT'),
    oppose: claims.filter(c => c.topic === topic && c.stance === 'OPPOSE'),
  })).filter(g => g.support.length || g.oppose.length);
  const find = (id: string) => evidence.find(e => e.id === id);
  return (
    <div>
      <p className="mb-2 font-medium text-ink">证据与反证（按证据类别）</p>
      <div className="space-y-2.5">
        {grouped.map(({ topic, support, oppose }) => (
          <div key={topic} className="rounded-lg border border-line px-3.5 py-3">
            <p className="mb-1.5 text-[13px] font-semibold text-secondary">{topics[topic]}</p>
            <ul className="space-y-1.5">
              {[
                ...support.map(c => ({ c, stance: 'SUPPORT' as ClaimStance })),
                ...oppose.map(c => ({ c, stance: 'OPPOSE' as ClaimStance })),
              ].map(({ c, stance }) => (
                <li key={c.claim_id} className="flex gap-2 text-[13px] leading-relaxed">
                  <span className={`mt-0.5 shrink-0 badge ${stance === 'SUPPORT' ? 'bg-gain-soft text-gain' : 'bg-[#fde8e9] text-loss'}`}>
                    {stances[stance]}
                  </span>
                  <span className="min-w-0">
                    <span className="badge mr-1 bg-canvas text-muted">{claimKinds[c.kind]}</span>
                    {c.statement}
                    {c.evidence_ids.length > 0 && (
                      <span className="text-muted"> （证据 {c.evidence_ids.map(id => find(id)?.title || id).join('、')}）</span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      {counter && (
        <p className="mt-2.5 flex items-start gap-2 rounded-lg bg-[#fdf3dc] px-3.5 py-2.5 text-[13px] leading-relaxed text-[#8b5b00]">
          <ShieldAlert size={15} className="mt-0.5 shrink-0" />
          <span>最强反证：{counter.statement}</span>
        </p>
      )}
    </div>
  );
}

function Evidence({ evidence }: { evidence: EvidenceItem[] }) {
  if (!evidence.length) return null;
  return (
    <div>
      <p className="mb-1.5 font-medium text-ink">一手证据</p>
      <ol className="evidence-list">
        {evidence.map((item, i) => (
          <li key={item.id}>
            <div className="flex items-baseline gap-2 text-sm font-semibold">
              <span className="font-normal text-muted">[{i + 1}]</span>
              <a href={item.url} target="_blank" rel="noopener noreferrer" className="hover:underline">
                {item.title}<ExternalLink className="ml-1 inline" size={14} />
              </a>
            </div>
            <p>{[item.doc_type, item.publisher, item.period].filter(Boolean).join(' · ')}</p>
            {item.note && <p>{item.note}</p>}
            <p className="text-xs text-muted">
              披露于 {item.disclosed_on} · 定位 {item.locator} · SHA-256 {item.sha256.slice(0, 12)}…
            </p>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Reviews({ item }: { item: Assessment }) {
  return (
    <div>
      <p className="mb-1.5 flex items-center gap-1.5 font-medium text-ink">
        <Scale size={15} />独立复核（作者 {item.author_agent} 之外）
      </p>
      <div className="space-y-2">
        {item.reviews.map(review => (
          <div key={review.review_id} className="rounded-lg border border-line px-3.5 py-3">
            <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[13px]">
              <VerdictBadge verdict={review.verdict as Verdict} />
              <span className="text-muted">复核者 {review.reviewer_agent} · {review.reviewed_on}</span>
            </p>
            <p className="mt-1.5 text-[13px] leading-relaxed text-secondary">{review.judgement}</p>
            {review.unresolved.length > 0 && (
              <div className="mt-2 rounded-md bg-[#fde8e9] px-3 py-2">
                <p className="flex items-center gap-1.5 text-[13px] font-medium text-loss">
                  <MessageSquareWarning size={14} />未解决分歧
                </p>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[13px] text-secondary">
                  {review.unresolved.map((u, i) => <li key={i}>{u.topic}：{u.note}</li>)}
                </ul>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function KnowledgeScope({ scope }: { scope: Assessment['knowledge_scope'] }) {
  const rows = [
    ['提交时可见最新价格', scope.saw_price],
    ['提交时可见此前研究', scope.saw_prior_research],
    ['提交时可见其他 Agent 研究', scope.saw_other_agents],
  ] as const;
  return (
    <details className="calc-details">
      <summary><CircleHelp size={14} />知识边界声明<ChevronDown size={14} /></summary>
      <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[13px] text-secondary">
        {rows.map(([label, value]) => (
          <li key={label}>{label}：{value == null ? '未声明' : value ? '是' : '否'}</li>
        ))}
      </ul>
      {scope.statement && <p className="mt-1.5 text-[13px] text-muted">{scope.statement}</p>}
    </details>
  );
}

export function ReviewStateBadge({ state }: { state: Assessment['review_state'] }) {
  if (state === 'UNREVIEWED') {
    return <span className="badge bg-canvas text-muted">未经独立复核</span>;
  }
  if (state === 'NEEDS_WORK') {
    return <span className="badge bg-[#fdf3dc] text-[#8b5b00]">曾要求修改</span>;
  }
  if (state === 'DISPUTED') {
    return <span className="badge bg-[#fde8e9] text-loss">存在实质分歧</span>;
  }
  return <VerdictBadge verdict="APPROVE" />;
}

export function ExcellenceEvidence({ issuer }: { issuer: PublicIssuer }) {
  const e = issuer.excellence;
  if (e.status === 'NOT_TRACKED') return null;
  const durable = issuer.assessments.find(a => a.research_id === e.research_id);
  return (
    <section className="sheet-panel panel col-span-full">
      <div className="sheet-heading">
        <h2><Database />长期卓越候选评估</h2>
        <ExcellenceBadge status={e.status} />
      </div>
      <p className="text-[13px] leading-relaxed text-secondary">
        当前证据状态由程序按已复核研究推导，不是评分，也没有星级或目标价。
        {!durable && ' 尚无覆盖四类证据的长期研究。'}
      </p>
      <dl className="research-text mt-3">
        {issuer.excellence_support?.statement && (
          <div><dt className="text-gain">最强支持事实</dt><dd>{issuer.excellence_support.statement}</dd></div>
        )}
        {issuer.excellence_counter?.statement && (
          <div><dt className="text-loss">最强反证</dt><dd>{issuer.excellence_counter.statement}</dd></div>
        )}
        {e.reason && <div><dt>状态说明</dt><dd>{e.reason}</dd></div>}
        {e.as_of && <div><dt>推导基准日</dt><dd>{e.as_of}</dd></div>}
      </dl>
    </section>
  );
}
