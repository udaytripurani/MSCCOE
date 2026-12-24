import { useState } from 'react';
import { api, formatINR } from '../api/client';
import { KpiCard } from '../components/KpiCard';
import { StatusBadge } from '../components/StatusBadge';

export function WhatIfAnalysis({ latestRun, projects, receipts, resources, notify }) {
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState(null);
  const [form, setForm] = useState({
    label: 'Reserve & Cost Stress Test',
    scenario_override: 'base',
    minimum_cash_reserve: String(latestRun?.minimum_cash_reserve ?? 5000000),
    opening_cash_delta: '0',
    cost_escalation_pct: '0',
    paused_project: '',
    locked_project: '',
    cancelled_receipt_id: '',
    delay_receipt_id: '',
    delay_days: '20',
    resource_id: '',
    resource_scale: '1.0',
  });

  const handleRun = async (e) => {
    e.preventDefault();
    if (!latestRun?.run_id) {
      notify('Run a baseline optimization first.', 'error');
      return;
    }
    setRunning(true);
    try {
      const payload = {
        label: form.label || 'Counterfactual simulation',
        scenario_override: form.scenario_override || 'base',
        minimum_cash_reserve: Number(form.minimum_cash_reserve || 0),
        opening_cash_delta: Number(form.opening_cash_delta || 0),
        cost_escalation_pct: Number(form.cost_escalation_pct || 0),
        paused_projects: form.paused_project ? [form.paused_project] : [],
        locked_projects: form.locked_project ? [form.locked_project] : [],
        cancelled_receipt_ids: form.cancelled_receipt_id ? [form.cancelled_receipt_id] : [],
        delayed_receipts: form.delay_receipt_id ? { [form.delay_receipt_id]: Number(form.delay_days || 0) } : {},
        resource_capacity_scale: form.resource_id ? { [form.resource_id]: Number(form.resource_scale || 1) } : {},
      };
      const res = await api.runWhatIf(latestRun.run_id, payload);
      setResult(res);
      notify('What-if simulation completed', 'success');
    } catch (err) {
      notify(err.message, 'error');
    } finally {
      setRunning(false);
    }
  };

  const applyPreset = (preset) => {
    if (preset === 'delay_receipt' && receipts[0]) {
      setForm({
        ...form,
        label: 'Receipt delayed 30 days',
        delay_receipt_id: receipts[0].receipt_id,
        delay_days: '30',
        cost_escalation_pct: '0',
        opening_cash_delta: '0',
      });
    } else if (preset === 'cost_shock') {
      setForm({
        ...form,
        label: '+15% cost escalation across portfolio',
        cost_escalation_pct: '15',
        opening_cash_delta: '0',
        delay_receipt_id: '',
      });
    } else if (preset === 'cash_boost') {
      setForm({
        ...form,
        label: '+₹1.0 Cr bridge capital injection',
        opening_cash_delta: '10000000',
        cost_escalation_pct: '0',
        delay_receipt_id: '',
      });
    }
  };

  const comparison = result?.comparison;
  const sim = result?.simulation;

  return (
    <>
      <div className="demo-banner">
        <span>
          <strong>Simulation Sandbox:</strong> What-if runs never alter actual bank records, project data, or the approved plan.
        </span>
        <div className="inline-row">
          <button type="button" className="btn btn-sm btn-secondary" onClick={() => applyPreset('cash_boost')}>+₹1 Cr Injection</button>
          <button type="button" className="btn btn-sm btn-secondary" onClick={() => applyPreset('cost_shock')}>+15% Cost Shock</button>
          <button type="button" className="btn btn-sm btn-secondary" onClick={() => applyPreset('delay_receipt')}>Delay Receipt 30d</button>
        </div>
      </div>

      <div className="grid-asymmetric">
        <div className="card">
          <div className="card-header">
            <div>
              <h2>Configure Counterfactual</h2>
              <div className="card-subtitle">
                Baseline run: <span className="mono">{latestRun?.run_id?.slice(0, 8) || 'None'}</span>
              </div>
            </div>
          </div>
          <form className="card-body" onSubmit={handleRun} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="form-grid">
              <div className="field">
                <label>Simulation Label</label>
                <input className="input" value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} />
              </div>
              <div className="field">
                <label>Cash Scenario</label>
                <select className="select" value={form.scenario_override} onChange={(e) => setForm({ ...form, scenario_override: e.target.value })}>
                  <option value="conservative">Conservative</option>
                  <option value="base">Base Plan</option>
                  <option value="optimistic">Optimistic</option>
                </select>
              </div>
              <div className="field">
                <label>Opening Cash Change (₹)</label>
                <input className="input" type="number" step="500000" value={form.opening_cash_delta} onChange={(e) => setForm({ ...form, opening_cash_delta: e.target.value })} />
              </div>
              <div className="field">
                <label>Minimum Cash Reserve (₹)</label>
                <input className="input" type="number" min="0" step="500000" value={form.minimum_cash_reserve} onChange={(e) => setForm({ ...form, minimum_cash_reserve: e.target.value })} />
              </div>
              <div className="field">
                <label>Cost Escalation (%)</label>
                <input className="input" type="number" min="-30" max="200" step="1" value={form.cost_escalation_pct} onChange={(e) => setForm({ ...form, cost_escalation_pct: e.target.value })} />
              </div>
              <div className="field">
                <label>Pause Site</label>
                <select className="select" value={form.paused_project} onChange={(e) => setForm({ ...form, paused_project: e.target.value })}>
                  <option value="">None</option>
                  {projects.map((p) => <option key={p.project_id} value={p.project_code}>{p.project_code} · {p.name}</option>)}
                </select>
              </div>
              <div className="field">
                <label>Lock Site Active</label>
                <select className="select" value={form.locked_project} onChange={(e) => setForm({ ...form, locked_project: e.target.value })}>
                  <option value="">None</option>
                  {projects.map((p) => <option key={p.project_id} value={p.project_code}>{p.project_code} · {p.name}</option>)}
                </select>
              </div>
              <div className="field">
                <label>Cancel Receipt</label>
                <select className="select" value={form.cancelled_receipt_id} onChange={(e) => setForm({ ...form, cancelled_receipt_id: e.target.value })}>
                  <option value="">None</option>
                  {receipts.map((r) => <option key={r.receipt_id} value={r.receipt_id}>{r.reference || r.payer_name} ({formatINR(r.amount)})</option>)}
                </select>
              </div>
              <div className="field">
                <label>Delay Receipt</label>
                <select className="select" value={form.delay_receipt_id} onChange={(e) => setForm({ ...form, delay_receipt_id: e.target.value })}>
                  <option value="">None</option>
                  {receipts.map((r) => <option key={r.receipt_id} value={r.receipt_id}>{r.reference || r.payer_name}</option>)}
                </select>
              </div>
              <div className="field">
                <label>Delay Days</label>
                <input className="input" type="number" min="0" max="90" value={form.delay_days} onChange={(e) => setForm({ ...form, delay_days: e.target.value })} />
              </div>
              <div className="field">
                <label>Scale Contractor Resource</label>
                <select className="select" value={form.resource_id} onChange={(e) => setForm({ ...form, resource_id: e.target.value })}>
                  <option value="">None</option>
                  {resources.map((r) => <option key={r.resource_type_id} value={r.resource_type_id}>{r.name}</option>)}
                </select>
              </div>
              <div className="field">
                <label>Capacity Multiplier</label>
                <input className="input" type="number" min="0.5" max="4" step="0.5" value={form.resource_scale} onChange={(e) => setForm({ ...form, resource_scale: e.target.value })} />
              </div>
            </div>

            <button type="submit" className="btn btn-primary" disabled={running}>
              {running ? <><span className="spinner" /> Solving simulation…</> : 'Run What-If Simulation'}
            </button>
          </form>
        </div>

        {/* Result Panel */}
        <div className="card">
          <div className="card-header">
            <div>
              <h2>Simulation Results</h2>
              <div className="card-subtitle">Approved / Baseline vs What-If delta</div>
            </div>
            {sim && <StatusBadge status="simulation" label={`Simulation · ${sim.status}`} />}
          </div>
          {!comparison ? (
            <div className="empty-state">
              Adjust any assumption or tap a quick preset on the left, then run the counterfactual solver to compare outcomes side by side.
            </div>
          ) : (
            <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div className="grid-2">
                <KpiCard label="What-If Handovers" value={sim.maximum_handovers} sub={`vs Baseline ${latestRun.maximum_handovers}`} tone={sim.maximum_handovers >= latestRun.maximum_handovers ? 'success' : 'danger'} />
                <KpiCard label="Runtime" value={`${sim.runtime_seconds ?? '—'}s`} sub={sim.solver_name} />
              </div>

              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Measure</th>
                      <th className="num">Baseline</th>
                      <th className="num">What-If</th>
                      <th className="num">Diff</th>
                    </tr>
                  </thead>
                  <tbody>
                    {comparison.summary_comparison.map((row) => {
                      const isMoney = row.measure.includes('INR');
                      return (
                        <tr key={row.measure}>
                          <td><strong>{row.measure}</strong></td>
                          <td className="num">{isMoney ? formatINR(row.approved) : (row.approved ?? '—')}</td>
                          <td className="num">{isMoney ? formatINR(row.what_if) : (row.what_if ?? '—')}</td>
                          <td className="num" style={{ fontWeight: 700, color: row.difference === 0 || row.difference === null ? 'var(--ink-muted)' : row.difference > 0 ? 'var(--accent)' : 'var(--danger)' }}>
                            {row.difference === null ? '—' : isMoney ? formatINR(row.difference) : (row.difference > 0 ? `+${row.difference}` : row.difference)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Site</th>
                      <th className="num">Baseline Day</th>
                      <th className="num">What-If Day</th>
                      <th className="num">Shift</th>
                    </tr>
                  </thead>
                  <tbody>
                    {comparison.project_deltas.map((p) => (
                      <tr key={p.project_code}>
                        <td><strong>{p.project_code}</strong></td>
                        <td className="num">{p.baseline_handover_day ? `D${p.baseline_handover_day}` : '—'}</td>
                        <td className="num">{p.what_if_handover_day ? `D${p.what_if_handover_day}` : '—'}</td>
                        <td className="num">
                          {p.day_delta === null ? '—' : p.day_delta === 0 ? '0d' : p.day_delta < 0 ? `${p.day_delta}d earlier` : `+${p.day_delta}d later`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      </div>
    </>
  );
}
