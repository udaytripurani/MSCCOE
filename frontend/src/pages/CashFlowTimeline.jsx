import { useEffect, useState } from 'react';
import { api, formatDateShort, formatINR } from '../api/client';
import { CashFlowChart } from '../components/CashFlowChart';
import { KpiCard } from '../components/KpiCard';
import { Modal } from '../components/Modal';
import { StatusBadge } from '../components/StatusBadge';

export function CashFlowTimeline({ latestRun, projects, onRefresh, notify }) {
  const [scenario, setScenario] = useState('base');
  const [cashPos, setCashPos] = useState(null);
  const [receipts, setReceipts] = useState([]);
  const [obligations, setObligations] = useState([]);
  const [receiptModal, setReceiptModal] = useState(false);
  const [oblModal, setOblModal] = useState(false);
  const [recForm, setRecForm] = useState({ project_id: '', payer_name: '', expected_date: '2027-01-15', amount: '5000000', probability: '0.85', confidence_class: 'high', reference: '' });
  const [oblForm, setOblForm] = useState({ project_id: '', invoice_reference: '', description: '', amount: '1000000', due_date: '2027-01-20', priority: 'high', is_mandatory: true });

  const loadFinance = () => {
    Promise.all([api.getCashPosition(), api.getReceipts(), api.getObligations()])
      .then(([cp, rec, obl]) => {
        setCashPos(cp);
        setReceipts(rec);
        setObligations(obl);
      })
      .catch((e) => notify(e.message, 'error'));
  };

  useEffect(() => {
    loadFinance();
  }, []);

  const scData = latestRun?.scenarios?.[scenario];
  const dailyRows = scData?.daily_cash || [];
  const reserve = latestRun?.minimum_cash_reserve ?? 5000000;

  const submitReceipt = async (e) => {
    e.preventDefault();
    try {
      await api.createReceipt({
        ...recForm,
        project_id: recForm.project_id || null,
        amount: Number(recForm.amount),
        probability: Number(recForm.probability),
      });
      setReceiptModal(false);
      notify('Expected receipt added', 'success');
      loadFinance();
      onRefresh();
    } catch (err) {
      notify(err.message, 'error');
    }
  };

  const submitObligation = async (e) => {
    e.preventDefault();
    try {
      await api.createObligation({
        ...oblForm,
        project_id: oblForm.project_id || projects[0]?.project_id,
        amount: Number(oblForm.amount),
      });
      setOblModal(false);
      notify('Payment obligation recorded', 'success');
      loadFinance();
      onRefresh();
    } catch (err) {
      notify(err.message, 'error');
    }
  };

  return (
    <>
      <div className="kpi-grid">
        <KpiCard label="Opening Available Cash" value={formatINR(cashPos?.total_available_cash)} sub={`Earmarked: ${formatINR(cashPos?.total_earmarked)}`} />
        <KpiCard label="Confirmed Receipts" value={formatINR(cashPos?.expected_receipts_confirmed)} sub="Included in Conservative" tone="success" />
        <KpiCard label="Base Expected Receipts" value={formatINR(cashPos?.expected_receipts_base)} sub="Confirmed + High + Medium" tone="accent" />
        <KpiCard label="Outstanding Obligations" value={formatINR(cashPos?.outstanding_obligations)} sub="Contractual / unpaid bills" tone="warning" />
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <h2>Daily Cash Balance Curve</h2>
            <div className="card-subtitle">Scenario view: {scenario.toUpperCase()} · Lowest cash {formatINR(scData?.lowest_cash_balance)}</div>
          </div>
          <div className="segmented">
            {['conservative', 'base', 'optimistic'].map((s) => (
              <button key={s} type="button" className={scenario === s ? 'active' : ''} onClick={() => setScenario(s)}>
                {s.charAt(0).toUpperCase() + s.slice(1)}
              </button>
            ))}
          </div>
        </div>
        <div className="card-body">
          <CashFlowChart
            series={dailyRows.length ? [{
              name: scenario,
              label: scenario.charAt(0).toUpperCase() + scenario.slice(1),
              color: scenario === 'conservative' ? '#b45309' : scenario === 'optimistic' ? '#059669' : '#1d4ed8',
              points: dailyRows,
            }] : []}
            reserve={reserve}
          />
        </div>
      </div>

      <div className="grid-2">
        {/* Expected Receipts */}
        <div className="card">
          <div className="card-header">
            <div>
              <h2>Expected Collections</h2>
              <div className="card-subtitle">Classified by confidence &amp; receipt date</div>
            </div>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setReceiptModal(true)}>+ Add Receipt</button>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Source / Site</th>
                  <th>Date</th>
                  <th>Confidence</th>
                  <th className="num">Amount</th>
                </tr>
              </thead>
              <tbody>
                {receipts.map((r) => (
                  <tr key={r.receipt_id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{r.payer_name || r.reference}</div>
                      <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{r.project_code || 'Portfolio'} · Prob {Math.round(Number(r.probability) * 100)}%</div>
                    </td>
                    <td className="mono" style={{ fontSize: 12 }}>{formatDateShort(r.expected_date)}</td>
                    <td><StatusBadge status={r.confidence_class} /></td>
                    <td className="num">{formatINR(r.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Obligations */}
        <div className="card">
          <div className="card-header">
            <div>
              <h2>Payment Obligations</h2>
              <div className="card-subtitle">Mandatory invoices &amp; contractual commitments</div>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setOblModal(true)}>+ Add Obligation</button>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Invoice / Site</th>
                  <th>Due</th>
                  <th>Status</th>
                  <th className="num">Outstanding</th>
                </tr>
              </thead>
              <tbody>
                {obligations.map((o) => (
                  <tr key={o.obligation_id}>
                    <td>
                      <div style={{ fontWeight: 600 }}>{o.invoice_reference || 'Invoice'}</div>
                      <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>{o.project_code} · {o.vendor_name || o.description}</div>
                    </td>
                    <td className="mono" style={{ fontSize: 12 }}>{formatDateShort(o.due_date)}</td>
                    <td><StatusBadge status={o.obligation_status} /></td>
                    <td className="num">{formatINR(o.outstanding_amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Daily Cash Ledger Table */}
      <div className="card">
        <div className="card-header">
          <div>
            <h2>Daily Cash Ledger ({scenario.charAt(0).toUpperCase() + scenario.slice(1)})</h2>
            <div className="card-subtitle">Opening cash, receipts, outflows, closing balance &amp; reserve headroom</div>
          </div>
        </div>
        <div className="table-scroll" style={{ maxHeight: 380, overflowY: 'auto' }}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Day</th>
                <th>Date</th>
                <th className="num">Opening</th>
                <th className="num">Receipts</th>
                <th className="num">Obligations</th>
                <th className="num">Preserv.</th>
                <th className="num">Milestones</th>
                <th className="num">Closing</th>
                <th className="num">Headroom</th>
              </tr>
            </thead>
            <tbody>
              {dailyRows.map((d) => (
                <tr key={d.day_index} style={d.reserve_headroom < 0 ? { background: '#fef2f2' } : undefined}>
                  <td className="mono"><strong>D{d.day_index}</strong></td>
                  <td className="mono" style={{ fontSize: 12 }}>{formatDateShort(d.date)}</td>
                  <td className="num">{formatINR(d.opening_cash)}</td>
                  <td className="num" style={{ color: d.receipts > 0 ? 'var(--success)' : undefined }}>{d.receipts > 0 ? `+${formatINR(d.receipts)}` : '—'}</td>
                  <td className="num">{d.mandatory_obligations > 0 ? formatINR(d.mandatory_obligations) : '—'}</td>
                  <td className="num">{d.site_preservation > 0 ? formatINR(d.site_preservation) : '—'}</td>
                  <td className="num">{d.milestone_spend > 0 ? formatINR(d.milestone_spend) : '—'}</td>
                  <td className="num"><strong>{formatINR(d.closing_cash)}</strong></td>
                  <td className="num" style={{ color: d.reserve_headroom < 0 ? 'var(--danger)' : 'var(--success)' }}>{formatINR(d.reserve_headroom)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Modals */}
      <Modal open={receiptModal} title="Add Expected Cash Receipt" onClose={() => setReceiptModal(false)} footer={<><button type="button" className="btn btn-secondary" onClick={() => setReceiptModal(false)}>Cancel</button><button type="submit" form="receipt-form" className="btn btn-primary">Save Receipt</button></>}>
        <form id="receipt-form" onSubmit={submitReceipt} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="field">
            <label>Project</label>
            <select className="select" value={recForm.project_id} onChange={(e) => setRecForm({ ...recForm, project_id: e.target.value })}>
              <option value="">Portfolio-level</option>
              {projects.map((p) => <option key={p.project_id} value={p.project_id}>{p.project_code} · {p.name}</option>)}
            </select>
          </div>
          <div className="field">
            <label>Payer / Description</label>
            <input className="input" value={recForm.payer_name} onChange={(e) => setRecForm({ ...recForm, payer_name: e.target.value })} required />
          </div>
          <div className="form-grid">
            <div className="field">
              <label>Amount (₹)</label>
              <input className="input" type="number" min="1" value={recForm.amount} onChange={(e) => setRecForm({ ...recForm, amount: e.target.value })} required />
            </div>
            <div className="field">
              <label>Expected Date</label>
              <input className="input" type="date" value={recForm.expected_date} onChange={(e) => setRecForm({ ...recForm, expected_date: e.target.value })} required />
            </div>
            <div className="field">
              <label>Confidence Class</label>
              <select className="select" value={recForm.confidence_class} onChange={(e) => setRecForm({ ...recForm, confidence_class: e.target.value })}>
                <option value="confirmed">Confirmed</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            </div>
            <div className="field">
              <label>Probability (0–1)</label>
              <input className="input" type="number" min="0" max="1" step="0.05" value={recForm.probability} onChange={(e) => setRecForm({ ...recForm, probability: e.target.value })} required />
            </div>
          </div>
        </form>
      </Modal>

      <Modal open={oblModal} title="Add Payment Obligation" onClose={() => setOblModal(false)} footer={<><button type="button" className="btn btn-secondary" onClick={() => setOblModal(false)}>Cancel</button><button type="submit" form="obl-form" className="btn btn-primary">Save Obligation</button></>}>
        <form id="obl-form" onSubmit={submitObligation} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="field">
            <label>Project</label>
            <select className="select" value={oblForm.project_id} onChange={(e) => setOblForm({ ...oblForm, project_id: e.target.value })} required>
              <option value="">Select project</option>
              {projects.map((p) => <option key={p.project_id} value={p.project_id}>{p.project_code} · {p.name}</option>)}
            </select>
          </div>
          <div className="form-grid">
            <div className="field">
              <label>Invoice Ref</label>
              <input className="input" placeholder="INV-2027-001" value={oblForm.invoice_reference} onChange={(e) => setOblForm({ ...oblForm, invoice_reference: e.target.value })} />
            </div>
            <div className="field">
              <label>Amount (₹)</label>
              <input className="input" type="number" min="1" value={oblForm.amount} onChange={(e) => setOblForm({ ...oblForm, amount: e.target.value })} required />
            </div>
            <div className="field">
              <label>Due Date</label>
              <input className="input" type="date" value={oblForm.due_date} onChange={(e) => setOblForm({ ...oblForm, due_date: e.target.value })} required />
            </div>
            <div className="field">
              <label>Priority</label>
              <select className="select" value={oblForm.priority} onChange={(e) => setOblForm({ ...oblForm, priority: e.target.value })}>
                <option value="critical">Critical</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            </div>
          </div>
          <div className="field">
            <label>Description</label>
            <input className="input" value={oblForm.description} onChange={(e) => setOblForm({ ...oblForm, description: e.target.value })} />
          </div>
        </form>
      </Modal>
    </>
  );
}
