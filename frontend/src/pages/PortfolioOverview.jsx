import { useState } from 'react';
import { formatDateShort, formatINR } from '../api/client';
import { CashFlowChart } from '../components/CashFlowChart';
import { KpiCard } from '../components/KpiCard';
import { StatusBadge } from '../components/StatusBadge';

export function PortfolioOverview({ overview, onNavigate, onSelectProject }) {
  const [chartScenario, setChartScenario] = useState('all');

  if (!overview) {
    return <div className="empty-state"><div className="spinner dark" style={{ margin: '0 auto 10px' }} />Loading portfolio overview…</div>;
  }

  const cash = overview.cash_position || {};
  const run = overview.latest_run;
  const scenarios = run?.scenarios || {};
  const projectDiags = run?.diagnostics?.project_diagnostics || [];
  const diagMap = Object.fromEntries(projectDiags.map((d) => [d.project_id, d]));
  const bottlenecks = run?.diagnostics?.bottlenecks || [];
  const validation = overview.validation || {};

  const totalHandovers = run?.maximum_handovers ?? 0;
  const totalProjects = overview.project_count || overview.projects?.length || 0;
  const baseScenario = scenarios.base;
  const consScenario = scenarios.conservative;
  const lowestCash = baseScenario?.lowest_cash_balance ?? run?.lowest_projected_cash;
  const fundingGap = baseScenario?.funding_gap ?? 0;

  const chartSeries = [];
  if (scenarios.optimistic?.daily_cash?.length && (chartScenario === 'all' || chartScenario === 'optimistic')) {
    chartSeries.push({ name: 'optimistic', label: 'Optimistic', color: '#059669', dashed: chartScenario === 'all', points: scenarios.optimistic.daily_cash });
  }
  if (scenarios.base?.daily_cash?.length && (chartScenario === 'all' || chartScenario === 'base')) {
    chartSeries.push({ name: 'base', label: 'Base Plan', color: '#1d4ed8', dashed: false, points: scenarios.base.daily_cash });
  }
  if (scenarios.conservative?.daily_cash?.length && (chartScenario === 'all' || chartScenario === 'conservative')) {
    chartSeries.push({ name: 'conservative', label: 'Conservative', color: '#b45309', dashed: chartScenario === 'all', points: scenarios.conservative.daily_cash });
  }

  return (
    <>
      <div className="demo-banner">
        <span>
          <strong>Decision Support Mode:</strong> Recommendations require management approval before any payment or site action. Sample figures shown are illustrative seed data until real project inputs are uploaded.
        </span>
        {run && (
          <span className="inline-row">
            <StatusBadge status={run.status} />
            <span className="mono" style={{ fontSize: 11.5 }}>
              {run.solver_name} · {run.runtime_seconds ?? '—'}s
            </span>
          </span>
        )}
      </div>

      {/* KPI Cards */}
      <div className="kpi-grid">
        <KpiCard
          label="Available Cash"
          value={formatINR(cash.total_available_cash)}
          sub={`Across ${cash.accounts?.length || 0} active accounts`}
        />
        <KpiCard
          label="Projected Handovers"
          value={`${totalHandovers} / ${totalProjects}`}
          sub={run ? `Base scenario · ${run.horizon_days}-day horizon` : 'Run optimizer to compute'}
          tone={totalHandovers > 0 ? 'success' : undefined}
        />
        <KpiCard
          label="Min Projected Cash"
          value={formatINR(lowestCash)}
          sub={`Reserve floor: ${formatINR(run?.minimum_cash_reserve ?? 5000000)}`}
          tone={lowestCash !== null && lowestCash !== undefined && lowestCash < (run?.minimum_cash_reserve ?? 0) ? 'danger' : 'accent'}
        />
        <KpiCard
          label="Funding Gap"
          value={formatINR(fundingGap)}
          sub={consScenario ? `Conservative min: ${formatINR(consScenario.lowest_cash_balance)}` : 'No shortfall'}
          tone={fundingGap > 0 ? 'danger' : 'success'}
        />
      </div>

      {/* Cash Projection Chart + Alerts & Bottlenecks */}
      <div className="grid-asymmetric">
        <div className="card">
          <div className="card-header">
            <div>
              <h2>90-Day Cash Balance Projection</h2>
              <div className="card-subtitle">Daily closing cash across receipt confidence scenarios</div>
            </div>
            <div className="segmented">
              {['all', 'conservative', 'base', 'optimistic'].map((s) => (
                <button
                  key={s}
                  type="button"
                  className={chartScenario === s ? 'active' : ''}
                  onClick={() => setChartScenario(s)}
                >
                  {s === 'all' ? 'All' : s.charAt(0).toUpperCase() + s.slice(1)}
                </button>
              ))}
            </div>
          </div>
          <div className="card-body">
            <CashFlowChart
              series={chartSeries}
              reserve={run?.minimum_cash_reserve ?? 5000000}
            />
          </div>
        </div>

        <div className="card">
          <div className="card-header">
            <div>
              <h2>Alerts &amp; Critical Constraints</h2>
              <div className="card-subtitle">Resource bottlenecks, validation &amp; approvals</div>
            </div>
          </div>
          <div className="card-body">
            <div className="alert-list">
              {overview.pending_approvals > 0 && (
                <div className="alert-item warning">
                  <div>
                    <strong>{overview.pending_approvals} pending recommendation{overview.pending_approvals > 1 ? 's' : ''}</strong>
                    <div>Awaiting management review &amp; approval.</div>
                  </div>
                  <button type="button" className="btn btn-sm btn-secondary" onClick={() => onNavigate('audit')}>
                    Review
                  </button>
                </div>
              )}

              {run?.validation_passed && (
                <div className="alert-item success">
                  <div>
                    <strong>Independent Validator Passed</strong>
                    <div>
                      {run.diagnostics?.independent_validation?.checks_passed}/
                      {run.diagnostics?.independent_validation?.checks_total} constraints verified independently (cash, reserve, DAG, resources, handovers).
                    </div>
                  </div>
                </div>
              )}

              {bottlenecks.map((b) => (
                <div className="alert-item warning" key={b.resource_type_id}>
                  <div>
                    <strong>Bottleneck: {b.resource_name}</strong>
                    <div>
                      At peak capacity ({b.peak_utilization} {b.unit}) for {b.saturated_day_count} days (D{b.first_saturated_day}–D{b.last_saturated_day}).
                    </div>
                  </div>
                </div>
              ))}

              {validation.error_count > 0 && (
                <div className="alert-item danger">
                  <div>
                    <strong>{validation.error_count} data validation error(s)</strong>
                    <div>Fix before publishing optimization recommendations.</div>
                  </div>
                </div>
              )}

              {validation.warning_count > 0 && (
                <div className="alert-item">
                  <div>
                    <strong>{validation.warning_count} data quality warning(s)</strong>
                    <div>Check the Approvals &amp; Audit page for details.</div>
                  </div>
                </div>
              )}

              {!bottlenecks.length && validation.error_count === 0 && (
                <div className="alert-item success">
                  <div><strong>All critical controls healthy.</strong> No unresolved data errors detected.</div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Scenario Comparison Table (Section 9.5) */}
      {Object.keys(scenarios).length > 0 && (
        <div className="card">
          <div className="card-header">
            <div>
              <h2>Scenario Comparison</h2>
              <div className="card-subtitle">Model outputs across receipt certainty assumptions</div>
            </div>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th className="num">Conservative</th>
                  <th className="num">Base Plan</th>
                  <th className="num">Optimistic</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td><strong>Expected handovers</strong></td>
                  <td className="num">{scenarios.conservative?.projected_handovers ?? '—'}</td>
                  <td className="num"><strong>{scenarios.base?.projected_handovers ?? '—'}</strong></td>
                  <td className="num">{scenarios.optimistic?.projected_handovers ?? '—'}</td>
                </tr>
                <tr>
                  <td>Earliest handover</td>
                  <td className="num">{scenarios.conservative?.earliest_handover_day ? `Day ${scenarios.conservative.earliest_handover_day}` : '—'}</td>
                  <td className="num">{scenarios.base?.earliest_handover_day ? `Day ${scenarios.base.earliest_handover_day}` : '—'}</td>
                  <td className="num">{scenarios.optimistic?.earliest_handover_day ? `Day ${scenarios.optimistic.earliest_handover_day}` : '—'}</td>
                </tr>
                <tr>
                  <td>Total planned expenditure</td>
                  <td className="num">{formatINR(scenarios.conservative?.total_planned_spend)}</td>
                  <td className="num">{formatINR(scenarios.base?.total_planned_spend)}</td>
                  <td className="num">{formatINR(scenarios.optimistic?.total_planned_spend)}</td>
                </tr>
                <tr>
                  <td>Lowest projected cash</td>
                  <td className="num">{formatINR(scenarios.conservative?.lowest_cash_balance)}</td>
                  <td className="num">{formatINR(scenarios.base?.lowest_cash_balance)}</td>
                  <td className="num">{formatINR(scenarios.optimistic?.lowest_cash_balance)}</td>
                </tr>
                <tr>
                  <td>Funding gap vs reserve</td>
                  <td className="num">{formatINR(scenarios.conservative?.funding_gap)}</td>
                  <td className="num">{formatINR(scenarios.base?.funding_gap)}</td>
                  <td className="num">{formatINR(scenarios.optimistic?.funding_gap)}</td>
                </tr>
                <tr>
                  <td>Solver status</td>
                  <td className="num"><StatusBadge status={scenarios.conservative?.status} /></td>
                  <td className="num"><StatusBadge status={scenarios.base?.status} /></td>
                  <td className="num"><StatusBadge status={scenarios.optimistic?.status} /></td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Portfolio Project Planning Table */}
      <div className="card">
        <div className="card-header">
          <div>
            <h2>Portfolio Project Plan</h2>
            <div className="card-subtitle">Tap any project to inspect milestones, dependencies, and handover checklist</div>
          </div>
          <button type="button" className="btn btn-sm btn-secondary" onClick={() => onNavigate('allocations')}>
            View Allocations →
          </button>
        </div>
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>Project</th>
                <th>Progress (Phys / Fin)</th>
                <th className="num">Remaining Cost</th>
                <th>Planned Handover</th>
                <th>Checklist</th>
                <th>Constraint / Status</th>
              </tr>
            </thead>
            <tbody>
              {(overview.projects || []).map((p) => {
                const diag = diagMap[p.project_id];
                const feasible = diag?.handover_feasible;
                return (
                  <tr
                    key={p.project_id}
                    className="clickable"
                    onClick={() => onSelectProject(p.project_id)}
                  >
                    <td>
                      <div style={{ fontWeight: 700, color: 'var(--ink-primary)' }}>{p.project_code} · {p.name}</div>
                      <div style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>{p.location} · Owner: {p.owner_name || '—'}</div>
                    </td>
                    <td style={{ minWidth: 140 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 3 }}>
                        <span>Phys {p.physical_progress}%</span>
                        <span style={{ color: 'var(--ink-muted)' }}>Fin {p.financial_progress}%</span>
                      </div>
                      <div className="progress-track">
                        <div className="progress-fill" style={{ width: `${Math.min(100, p.physical_progress)}%` }} />
                      </div>
                    </td>
                    <td className="num">{formatINR(p.total_cost_to_handover)}</td>
                    <td>
                      {feasible ? (
                        <div>
                          <StatusBadge status="optimal" label={`Day ${diag.planned_handover_day}`} />
                          <div style={{ fontSize: 11, color: 'var(--ink-muted)', marginTop: 2 }}>
                            {formatDateShort(diag.planned_handover_date)}
                          </div>
                        </div>
                      ) : (
                        <StatusBadge status="deferred" label="Not in 90d" />
                      )}
                    </td>
                    <td className="mono" style={{ fontSize: 12 }}>
                      {p.handover_requirements_verified}/{p.handover_requirements_total}
                    </td>
                    <td style={{ maxWidth: 260, fontSize: 12, color: 'var(--ink-muted)' }}>
                      {feasible
                        ? 'All mandatory milestones & checks schedulable'
                        : (diag?.reasons?.[0] || 'Outside 90-day optimal set')}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
