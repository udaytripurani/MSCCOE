import { useEffect, useState } from 'react';
import { api, formatDateTime } from '../api/client';
import { Modal } from '../components/Modal';
import { StatusBadge } from '../components/StatusBadge';

export function ApprovalsAudit({ onRefresh, notify }) {
  const [recs, setRecs] = useState([]);
  const [audits, setAudits] = useState([]);
  const [validation, setValidation] = useState(null);
  const [actionModal, setActionModal] = useState(null); // { type: 'approve'|'reject'|'override', rec }
  const [form, setForm] = useState({ approved_by: 'Managing Director', comments: '', reason: '', override_type: 'manual_allocation_shift', new_value: '' });
  const [tab, setTab] = useState('recommendations');

  const loadAll = () => {
    Promise.all([api.listRecommendations(), api.getAudit(60), api.getValidation()])
      .then(([r, a, v]) => {
        setRecs(r);
        setAudits(a);
        setValidation(v);
      })
      .catch((e) => notify(e.message, 'error'));
  };

  useEffect(() => {
    loadAll();
  }, []);

  const submitAction = async (e) => {
    e.preventDefault();
    const { type, rec } = actionModal;
    try {
      if (type === 'approve') {
        await api.approveRecommendation(rec.recommendation_id, { approved_by: form.approved_by, comments: form.comments });
        notify('Recommendation approved & published as baseline', 'success');
      } else if (type === 'reject') {
        await api.rejectRecommendation(rec.recommendation_id, { approved_by: form.approved_by, comments: form.comments });
        notify('Recommendation rejected', 'success');
      } else if (type === 'override') {
        await api.overrideRecommendation(rec.recommendation_id, {
          override_type: form.override_type,
          old_value: { maximum_handovers: rec.summary?.maximum_handovers },
          new_value: { note: form.new_value || 'Manual adjustment' },
          reason: form.reason,
          approved_by: form.approved_by,
        });
        notify('Override recorded in immutable audit trail', 'success');
      }
      setActionModal(null);
      loadAll();
      onRefresh();
    } catch (err) {
      notify(err.message, 'error');
    }
  };

  const handleCsvUpload = async (e, kind) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const res = kind === 'transactions'
        ? await api.uploadTransactionsCsv(file)
        : await api.uploadReceiptsCsv(file);
      notify(`Imported ${res.imported_rows}/${res.total_rows} rows (${res.error_rows} errors)`, res.error_rows > 0 ? 'error' : 'success');
      loadAll();
      onRefresh();
    } catch (err) {
      notify(err.message, 'error');
    }
    e.target.value = '';
  };

  return (
    <>
      <div className="segmented">
        <button type="button" className={tab === 'recommendations' ? 'active' : ''} onClick={() => setTab('recommendations')}>
          Recommendations ({recs.length})
        </button>
        <button type="button" className={tab === 'validation' ? 'active' : ''} onClick={() => setTab('validation')}>
          Validation ({(validation?.error_count || 0) + (validation?.warning_count || 0)})
        </button>
        <button type="button" className={tab === 'imports' ? 'active' : ''} onClick={() => setTab('imports')}>
          CSV Import
        </button>
        <button type="button" className={tab === 'audit' ? 'active' : ''} onClick={() => setTab('audit')}>
          Audit Log
        </button>
      </div>

      {tab === 'recommendations' && (
        <div className="card">
          <div className="card-header">
            <div>
              <h2>Recommendation Approvals</h2>
              <div className="card-subtitle">Immutable management approval &amp; override records</div>
            </div>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Created</th>
                  <th>Type</th>
                  <th>Status</th>
                  <th className="num">Handovers</th>
                  <th className="num">Runtime</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {recs.map((rec) => (
                  <tr key={rec.recommendation_id}>
                    <td className="mono" style={{ fontSize: 12 }}>
                      {formatDateTime(rec.created_at)}
                      <div style={{ color: 'var(--ink-muted)', fontSize: 11 }}>{rec.recommendation_id.slice(0, 8)}</div>
                    </td>
                    <td>{rec.is_what_if ? 'What-If Simulation' : 'Daily Portfolio Plan'}</td>
                    <td><StatusBadge status={rec.status} /></td>
                    <td className="num"><strong>{rec.handover_count ?? rec.summary?.maximum_handovers ?? '—'}</strong></td>
                    <td className="num">{rec.runtime_seconds ?? '—'}s</td>
                    <td>
                      <div className="inline-row">
                        {rec.status === 'pending_approval' && !rec.is_what_if && (
                          <>
                            <button type="button" className="btn btn-success btn-sm" onClick={() => { setForm({ ...form, comments: '' }); setActionModal({ type: 'approve', rec }); }}>Approve</button>
                            <button type="button" className="btn btn-danger btn-sm" onClick={() => { setForm({ ...form, comments: '' }); setActionModal({ type: 'reject', rec }); }}>Reject</button>
                          </>
                        )}
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => { setForm({ ...form, reason: '', new_value: '' }); setActionModal({ type: 'override', rec }); }}>Override</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === 'validation' && (
        <div className="card">
          <div className="card-header">
            <div>
              <h2>Data Quality &amp; Integrity Checks</h2>
              <div className="card-subtitle">Bank reconciliation, duplicates, cycles, dates &amp; freshness</div>
            </div>
            <StatusBadge status={validation?.is_valid ? 'verified' : 'error'} label={validation?.is_valid ? 'No Blocking Errors' : `${validation?.error_count} Errors`} />
          </div>
          <div className="card-body">
            <div className="alert-list">
              {(validation?.errors || []).map((err, i) => (
                <div className="alert-item danger" key={`e-${i}`}>
                  <div><strong>{err.code}</strong> ({err.category}) — {err.message}</div>
                </div>
              ))}
              {(validation?.warnings || []).map((w, i) => (
                <div className="alert-item warning" key={`w-${i}`}>
                  <div><strong>{w.code}</strong> ({w.category}) — {w.message}</div>
                </div>
              ))}
              {validation?.error_count === 0 && validation?.warning_count === 0 && (
                <div className="alert-item success">All financial, construction, and freshness checks passed with zero issues.</div>
              )}
            </div>
          </div>
        </div>
      )}

      {tab === 'imports' && (
        <div className="grid-2">
          <div className="card">
            <div className="card-header">
              <div>
                <h2>Import Bank Transactions (CSV)</h2>
                <div className="card-subtitle">Columns: account_name, transaction_type, amount, transaction_date, reference, description</div>
              </div>
            </div>
            <div className="card-body">
              <input className="input" type="file" accept=".csv,text/csv" onChange={(e) => handleCsvUpload(e, 'transactions')} />
            </div>
          </div>
          <div className="card">
            <div className="card-header">
              <div>
                <h2>Import Expected Receipts (CSV)</h2>
                <div className="card-subtitle">Columns: project_code, payer_name, expected_date, amount, probability, confidence_class, reference</div>
              </div>
            </div>
            <div className="card-body">
              <input className="input" type="file" accept=".csv,text/csv" onChange={(e) => handleCsvUpload(e, 'receipts')} />
            </div>
          </div>
        </div>
      )}

      {tab === 'audit' && (
        <div className="card">
          <div className="card-header">
            <div>
              <h2>Immutable Audit Trail</h2>
              <div className="card-subtitle">Append-only SQLite trigger-protected change history</div>
            </div>
          </div>
          <div className="table-scroll" style={{ maxHeight: 480, overflowY: 'auto' }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Actor</th>
                  <th>Entity</th>
                  <th>Action</th>
                  <th>Reason / Note</th>
                </tr>
              </thead>
              <tbody>
                {audits.map((a) => (
                  <tr key={a.audit_id}>
                    <td className="mono" style={{ fontSize: 11.5 }}>{formatDateTime(a.created_at)}</td>
                    <td><strong>{a.actor_id}</strong></td>
                    <td className="mono" style={{ fontSize: 11.5 }}>{a.entity_type}</td>
                    <td><StatusBadge status="info" label={a.action} /></td>
                    <td style={{ fontSize: 12, color: 'var(--ink-muted)' }}>{a.reason || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <Modal
        open={Boolean(actionModal)}
        title={actionModal?.type === 'approve' ? 'Approve Recommendation' : actionModal?.type === 'reject' ? 'Reject Recommendation' : 'Record Management Override'}
        onClose={() => setActionModal(null)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setActionModal(null)}>Cancel</button>
            <button type="submit" form="approval-form" className={`btn ${actionModal?.type === 'reject' ? 'btn-danger' : 'btn-primary'}`}>
              Confirm {actionModal?.type}
            </button>
          </>
        }
      >
        <form id="approval-form" onSubmit={submitAction} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="field">
            <label>Authorized By</label>
            <input className="input" value={form.approved_by} onChange={(e) => setForm({ ...form, approved_by: e.target.value })} required />
          </div>
          {actionModal?.type === 'override' ? (
            <>
              <div className="field">
                <label>Override Type</label>
                <select className="select" value={form.override_type} onChange={(e) => setForm({ ...form, override_type: e.target.value })}>
                  <option value="manual_allocation_shift">Manual allocation shift</option>
                  <option value="priority_change">Project priority change</option>
                  <option value="lock_project">Lock project from pause</option>
                  <option value="payment_deferral">Payment deferral</option>
                </select>
              </div>
              <div className="field">
                <label>Override Details</label>
                <input className="input" placeholder="e.g. Shift ₹20L from SITE-004 to SITE-003" value={form.new_value} onChange={(e) => setForm({ ...form, new_value: e.target.value })} required />
              </div>
              <div className="field">
                <label>Mandatory Reason</label>
                <textarea className="textarea" placeholder="Explain business/contractual rationale (audited)" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} required />
              </div>
            </>
          ) : (
            <div className="field">
              <label>Comments</label>
              <textarea className="textarea" placeholder="Approval or rejection rationale…" value={form.comments} onChange={(e) => setForm({ ...form, comments: e.target.value })} />
            </div>
          )}
        </form>
      </Modal>
    </>
  );
}
