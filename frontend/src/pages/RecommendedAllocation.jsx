import { useEffect, useState } from 'react';
import { api, formatINR } from '../api/client';
import { GanttTimeline } from '../components/GanttTimeline';
import { StatusBadge } from '../components/StatusBadge';

export function RecommendedAllocation({ latestRun, onSelectProject }) {
  const [recDetail, setRecDetail] = useState(null);
  const [period, setPeriod] = useState('project');

  useEffect(() => {
    if (!latestRun?.recommendation_id) return;
    api.getRecommendation(latestRun.recommendation_id).then(setRecDetail).catch(() => {});
  }, [latestRun?.recommendation_id]);

  if (!latestRun) {
    return <div className="empty-state">No optimization run available yet. Tap <strong>Run Optimizer</strong> to generate allocations.</div>;
  }

  const projectAllocations = latestRun.project_allocations || [];
  const byProject = {};
  projectAllocations.forEach((row) => {
    if (!byProject[row.project_id]) {
      byProject[row.project_id] = {
        project_id: row.project_id,
        project_code: row.project_code,
        project_name: row.project_name,
        milestone_spend: 0,
        fixed_start: 0,
        site_preservation: 0,
        total: 0,
      };
    }
    const amt = Number(row.total_amount || 0);
    if (row.allocation_type === 'milestone_spend') byProject[row.project_id].milestone_spend += amt;
    else if (row.allocation_type === 'fixed_start') byProject[row.project_id].fixed_start += amt;
    else if (row.allocation_type === 'site_preservation') byProject[row.project_id].site_preservation += amt;
    byProject[row.project_id].total += amt;
  });

  const diagMap = Object.fromEntries((latestRun.diagnostics?.project_diagnostics || []).map((d) => [d.project_id, d]));
  const projectRows = Object.values(byProject).sort((a, b) => b.total - a.total);

  // Weekly roll-up from granular allocations
  const weeklyMap = {};
  (recDetail?.allocations || []).forEach((a) => {
    const wk = Math.ceil(a.day_index / 7);
    const key = `${wk}__${a.project_code}`;
    if (!weeklyMap[key]) {
      weeklyMap[key] = { week: wk, project_code: a.project_code, project_name: a.project_name, amount: 0, rationale: new Set() };
    }
    weeklyMap[key].amount += Number(a.amount || 0);
    if (a.milestone_code) weeklyMap[key].rationale.add(a.milestone_code);
  });
  const weeklyRows = Object.values(weeklyMap)
    .sort((a, b) => a.week - b.week || a.project_code.localeCompare(b.project_code))
    .slice(0, 60);

  const prevApproved = recDetail?.previous_approved;
  const bottlenecks = latestRun.diagnostics?.bottlenecks || [];

  return (
    <>
      <div className="card">
        <div className="card-header">
          <div>
            <h2>Recommended Funding Allocation</h2>
            <div className="card-subtitle">
              Run <span className="mono">{latestRun.run_id.slice(0, 8)}</span> · {latestRun.maximum_handovers} handovers · {latestRun.horizon_days}-day rolling horizon
            </div>
          </div>
          <div className="segmented">
            <button type="button" className={period === 'project' ? 'active' : ''} onClick={() => setPeriod('project')}>By Site</button>
            <button type="button" className={period === 'weekly' ? 'active' : ''} onClick={() => setPeriod('weekly')}>Weekly</button>
            <button type="button" className={period === 'schedule' ? 'active' : ''} onClick={() => setPeriod('schedule')}>Master Gantt</button>
          </div>
        </div>

        {period === 'project' && (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Project</th>
                  <th className="num">Milestone Spend</th>
                  <th className="num">Mob / Fixed</th>
                  <th className="num">Preservation</th>
                  <th className="num">Total Recommended</th>
                  <th>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {projectRows.map((p) => {
                  const diag = diagMap[p.project_id];
                  return (
                    <tr key={p.project_id} className="clickable" onClick={() => onSelectProject(p.project_id)}>
                      <td>
                        <strong>{p.project_code}</strong> · {p.project_name}
                      </td>
                      <td className="num">{formatINR(p.milestone_spend)}</td>
                      <td className="num">{p.fixed_start > 0 ? formatINR(p.fixed_start) : '—'}</td>
                      <td className="num">{formatINR(p.site_preservation)}</td>
                      <td className="num"><strong>{formatINR(p.total)}</strong></td>
                      <td>
                        {diag?.handover_feasible
                          ? <StatusBadge status="optimal" label={`Handover D${diag.planned_handover_day}`} />
                          : <StatusBadge status="deferred" label="Deferred / Preserved" />}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {period === 'weekly' && (
          <div className="table-scroll" style={{ maxHeight: 460, overflowY: 'auto' }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Week</th>
                  <th>Project</th>
                  <th>Milestones Enabled</th>
                  <th className="num">Weekly Funding</th>
                </tr>
              </thead>
              <tbody>
                {weeklyRows.map((w) => (
                  <tr key={`${w.week}-${w.project_code}`}>
                    <td className="mono"><strong>W{w.week}</strong> (D{(w.week - 1) * 7 + 1}–{Math.min(90, w.week * 7)})</td>
                    <td>{w.project_code} · {w.project_name}</td>
                    <td style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                      {w.rationale.size ? Array.from(w.rationale).join(', ') : 'Site preservation'}
                    </td>
                    <td className="num">{formatINR(w.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {period === 'schedule' && (
          <div className="card-body">
            <GanttTimeline
              items={(recDetail?.schedule_plan || []).filter((s) => s.planned_status !== 'deferred').map((s) => ({
                ...s,
                milestone_code: `${s.project_code} · ${s.milestone_code}`,
              }))}
              horizonDays={latestRun.horizon_days || 90}
            />
          </div>
        )}
      </div>

      {/* Resource Bottlenecks & Comparison vs Previous Approved Plan */}
      <div className="grid-2">
        <div className="card">
          <div className="card-header">
            <div>
              <h2>Shared Resource Bottlenecks</h2>
              <div className="card-subtitle">Contractor / crew capacity utilization constraints</div>
            </div>
          </div>
          <div className="card-body">
            {bottlenecks.length === 0 ? (
              <div className="alert-item success">No shared resources hit peak capacity in this plan.</div>
            ) : (
              <div className="alert-list">
                {bottlenecks.map((b) => (
                  <div className="alert-item warning" key={b.resource_type_id}>
                    <div>
                      <strong>{b.resource_name}</strong>
                      <div>
                        Saturated for {b.saturated_day_count} days (D{b.first_saturated_day}–D{b.last_saturated_day}) · Peak {b.peak_utilization}/{b.average_capacity} {b.unit}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <h2>Comparison vs Approved Plan</h2>
              <div className="card-subtitle">Change tracking across rolling daily runs</div>
            </div>
          </div>
          <div className="card-body">
            {prevApproved ? (
              <div style={{ fontSize: 13 }}>
                <p><strong>Previous Approved Handovers:</strong> {prevApproved.summary?.maximum_handovers ?? '—'}</p>
                <p style={{ marginTop: 4 }}><strong>Current Proposed Handovers:</strong> {latestRun.maximum_handovers}</p>
                <p style={{ marginTop: 4 }}><strong>Handover-Day Sum Delta:</strong> {(latestRun.handover_day_sum ?? 0) - (prevApproved.summary?.handover_day_sum ?? 0)} days</p>
              </div>
            ) : (
              <div className="empty-state" style={{ padding: 18 }}>
                No previously approved baseline plan yet. Approve a recommendation on the <strong>Approvals &amp; Audit</strong> page to enable plan-over-plan diffing.
              </div>
            )}
          </div>
        </div>
      </div>
    </>
  );
}
