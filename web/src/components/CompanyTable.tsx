import Link from 'next/link';
import { ChevronRight } from 'lucide-react';
import type { Entry } from '@/lib/types';
import { amount, companyUrl, margin, markets, notApplicable, percent, reasonText, tone, valuationIssue } from '@/lib/format';
import { CompanyLink, Mark, Money, ResearchStatus, TrendBadge } from './Common';
import './table.css';

export function CompanyTable({ rows, threshold, directory = false }: {
  rows: Entry[]; threshold: number; directory?: boolean;
}) {
  return (
    <table className={directory ? 'company-table directory' : 'company-table'}>
      <thead><tr>
        <th>公司 / 代码</th>
        {directory ? <><th>市场</th><th>行业</th></> : <><th>当前市值</th><th>保守估值 → 基准估值</th></>}
        <th>毛利率</th><th>安全边际</th><th>经营趋势</th><th>研究状态</th>
        <th>{directory ? '入选情况 / 未入选原因' : '核心反证'}</th><th aria-label="查看详情" />
      </tr></thead>
      <tbody>
        {rows.map(c => (
          <tr key={c.ticker}>
            <td>
              <div className="flex items-center gap-3">
                <Mark company={c} size={34} />
                <div className="min-w-0"><CompanyLink company={c} className="text-[15px] whitespace-nowrap" />
                  <div className="mt-0.5 text-xs text-muted whitespace-nowrap">{c.ticker}</div>
                </div>
              </div>
            </td>
            {directory ? <>
              <td data-label="市场" className="whitespace-nowrap">{markets[c.market]}</td>
              <td data-label="行业" className="whitespace-nowrap">{c.sector}</td>
            </> : <>
              <td data-label="当前市值" className="whitespace-nowrap"><Money value={c.market_cap} currency={c.currency} /></td>
              <td data-label="估值区间">
                {notApplicable(c) ? <span className="whitespace-nowrap">估值不适用</span> : (
                  <div className="whitespace-nowrap">{amount(c.conservative_dcf, c.currency)} → {amount(c.base_dcf, c.currency)}</div>
                )}
                {valuationIssue(c) && <div className="text-xs text-muted">{valuationIssue(c)}</div>}
              </td>
            </>}
            <td data-label="毛利率" className="whitespace-nowrap font-medium text-ink">
              {percent(c.latest_gross_margin)}
            </td>
            <td data-label="安全边际" className={`whitespace-nowrap text-sm font-semibold ${tone(margin(c))}`}>
              {percent(margin(c), true)}
            </td>
            <td data-label="经营趋势"><TrendBadge trend={c.marginal_trend} /></td>
            <td data-label="研究状态"><ResearchStatus status={c.research_status} /></td>
            <td data-label={directory ? '入选情况' : '核心反证'}>
              {directory ? c.screen_bucket === 'DEEP_VALUE' ? <span className="text-gain">深度低估</span> : reasonText(c.screening_reason, threshold)
                : <span className="line-clamp-2" title={c.kill_switch}>{c.kill_switch || '暂未记录'}</span>}
            </td>
            <td>
              <Link prefetch={false} href={companyUrl(c.ticker)} className="icon-button" aria-label={`查看${c.name}详情`}>
                <ChevronRight size={17} />
              </Link>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
