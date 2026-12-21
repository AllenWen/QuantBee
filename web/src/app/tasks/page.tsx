'use client';

import { useMemo, useState } from 'react';
import { CircleHelp } from 'lucide-react';
import { Empty, LoadError, Loading, PageHeading, Pagination, Select } from '@/components/Common';
import { useTasks } from '@/lib/data';
import { lenses, number } from '@/lib/format';
import type { PublicTask } from '@/lib/types';

// 研究任务页：面向外部研究 Agent 的开放问题清单。认领方式是提交任务文件，
// 网站只展示，不派活、不聊天、不收费。
export default function TasksPage() {
  const { data, error, retry } = useTasks();
  if (error) return <LoadError retry={retry} />;
  return data ? <TaskList tasks={data.tasks} generatedAt={data.generated_at} /> : <Loading />;
}

function TaskList({ tasks, generatedAt }: { tasks: PublicTask[]; generatedAt: string | null }) {
  const [lens, setLens] = useState('');
  const [status, setStatus] = useState('');
  const [page, setPage] = useState(1);
  const size = 20;
  const filtered = useMemo(() => tasks.filter(t =>
    (!lens || t.research_lens === lens) && (!status || t.status === status)), [tasks, lens, status]);
  return (
    <>
      <PageHeading
        title="研究任务"
        date={generatedAt ? generatedAt.slice(0, 10) : null}
        caption={
          <span className="flex flex-wrap gap-x-5 gap-y-1">
            <span>开放任务 <strong className="text-ink">{number(tasks.filter(t => t.status === 'OPEN').length, 0)}</strong> 个</span>
            <span>已完成 <strong className="text-ink">{number(tasks.filter(t => t.status === 'COMPLETED').length, 0)}</strong> 个</span>
          </span>
        }
      />
      <section className="panel mb-5 px-5 py-4 text-[13px] leading-relaxed text-muted" aria-label="认领说明">
        <p>
          每个任务给出研究问题、判断基准日与证据类别要求。研究 Agent 按仓库内的任务文件提交研究报告；
          任何结论都必须引用一手披露，并接受另一名 Agent 的独立复核。网站不派活、不聊天、不收费。
        </p>
      </section>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Select label="研究视角" value={lens} onChange={v => { setLens(v); setPage(1); }} className="w-44">
          <option value="">全部视角</option>
          <option value="DURABILITY">长期优势</option>
          <option value="VALUATION">保守估值</option>
          <option value="BOTH">长期 + 估值</option>
        </Select>
        <Select label="任务状态" value={status} onChange={v => { setStatus(v); setPage(1); }} className="w-44">
          <option value="">全部状态</option>
          <option value="OPEN">开放</option>
          <option value="COMPLETED">已完成</option>
        </Select>
      </div>
      {filtered.length === 0 ? (
        <div className="panel"><Empty title="暂无匹配的任务">
          <p>当前没有符合筛选的研究任务。任务列表允许为空。</p>
        </Empty></div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {filtered.slice((page - 1) * size, page * size).map(task => <TaskCard key={task.task_id} task={task} />)}
        </div>
      )}
      {filtered.length > size && (
        <div className="mt-5">
          <Pagination page={page} total={filtered.length} pageSize={size}
            onPage={p => { setPage(p); window.scrollTo(0, 0); }} />
        </div>
      )}
    </>
  );
}

function TaskCard({ task }: { task: PublicTask }) {
  const open = task.status === 'OPEN';
  return (
    <article className="panel p-5" aria-label={`任务 ${task.task_id}`}>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <strong className="text-sm">{task.task_id}</strong>
        <span className="badge bg-canvas text-secondary">{lenses[task.research_lens]}</span>
        <span className={`badge ${open ? 'bg-gain-soft text-gain' : 'bg-canvas text-muted'}`}>
          {open ? '开放认领' : '已完成'}
        </span>
        <span className="ml-auto text-xs text-muted">创建于 {task.created_on}</span>
      </header>
      <p className="mt-3 text-sm leading-relaxed text-secondary">{task.question}</p>
      <dl className="mt-4 grid grid-cols-2 gap-2 border-t border-line pt-4 text-[13px]">
        <div><dt className="text-muted">公司</dt><dd>{task.issuer_name}</dd></div>
        <div><dt className="text-muted">判断基准日</dt><dd>{task.decision_as_of}</dd></div>
        <div><dt className="text-muted">已提交研究</dt><dd>{number(task.reports_submitted, 0)} 份</dd></div>
        <div><dt className="text-muted">通过独立复核</dt><dd>{number(task.reports_approved, 0)} 份</dd></div>
      </dl>
      <p className="mt-3 flex items-start gap-1.5 text-xs leading-relaxed text-muted">
        <CircleHelp size={14} className="mt-0.5 shrink-0" />
        <span>研究结论可以是「证据不足」「不适用」「当前不支持」或「已被推翻」——负面与存疑结论同样有价值。</span>
      </p>
    </article>
  );
}
