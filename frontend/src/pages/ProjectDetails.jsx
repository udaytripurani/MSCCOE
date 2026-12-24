import { useEffect, useState } from 'react';
import { api, formatDateShort, formatINR } from '../api/client';
import { GanttTimeline } from '../components/GanttTimeline';
import { Modal } from '../components/Modal';
import { StatusBadge } from '../components/StatusBadge';

export function ProjectDetails({ projects, selectedProjectId, onSelectProject, latestRun, onRefresh, notify }) {
  const [detail, setDetail] = useState(null);
  const [loading, setLoading] = useState(false);
  const [recDetail, setRecDetail] = useState(null);
  const [progressModal, setProgressModal] = useState(null);
  const [newProjectOpen, setNewProjectOpen] = useState(false);

  const [progForm, setProgForm] = useState({ physical_progress: 50, financial_progress: 50, reported_by: 'Site Engineer', notes: '' });
  const [newProjForm, setNewProjForm] = useState({
    project_code: '',
    name: '',
    location: '',
    target_handover_date: '2027-03-15',
    general_site_cost: '0',
    approval_overhead: '0',
    interruption_cost: '250000',
  });

  const activeId = selectedProjectId || projects[0]?.project_id;

  useEffect(() => {
    if (!activeId) return;
    setLoading(true);
    api.getProject(activeId)
      .then(setDetail)
      .catch((e) => notify(e.message, 'error'))
      .finally(() => setLoading(false));
  }, [activeId]);

  useEffect(() => {
    if (!latestRun?.recommendation_id) return;
    api.getRecommendation(latestRun.recommendation_id).then(setRecDetail).catch(() => {});
  }, [latestRun?.recommendation_id]);

  const projectSchedule = (recDetail?.schedule_plan || []).filter((s) => s.project_id === activeId);
  const projectDiag = (latestRun?.diagnostics?.project_diagnostics || []).find((d) => d.project_id === activeId);

  const toggleHandoverCheck = async (item) => {
    const nextStatus = item.status === 'verified' ? 'pending' : 'verified';
    try {
      await api.updateHandoverCheck(item.check_id, { status: nextStatus, verified_by: 'Project Manager' });
      const updated = await api.getProject(activeId);
      setDetail(updated);
      notify(`Checklist item marked ${nextStatus}`, 'success');
      onRefresh();
    } catch (e) {
      notify(e.message, 'error');
    }
  };

  const toggleProjectLock = async () => {
    if (!detail) return;
    try {
      await api.updateProject(detail.project_id, { is_locked: !detail.is_locked });
      const updated = await api.getProject(activeId);
      setDetail(updated);
      notify(updated.is_locked ? 'Project locked from optimizer pause' : 'Project unlocked', 'success');
      onRefresh();
    } catch (e) {
      notify(e.message, 'error');
    }
  };

  const submitProgress = async (e) => {
    e.preventDefault();
    try {
      await api.recordProgress(activeId, {
        milestone_id: progressModal?.milestone_id || null,
        physical_progress: Number(progForm.physical_progress),
        financial_progress: Number(progForm.financial_progress),
        reported_by: progForm.reported_by,
        verification_status: 'verified',
        notes: progForm.notes,
      });
      setProgressModal(null);
      const updated = await api.getProject(activeId);
      setDetail(updated);
      notify('Verified progress update recorded', 'success');
      onRefresh();
    } catch (err) {
      notify(err.message, 'error');
    }
  };

  const submitNewProject = async (e) => {
    e.preventDefault();
    try {
      const created = await api.createProject({
        ...newProjForm,
        general_site_cost: Number(newProjForm.general_site_cost || 0),
        approval_overhead: Number(newProjForm.approval_overhead || 0),
        interruption_cost: Number(newProjForm.interruption_cost || 0),
      });
      setNewProjectOpen(false);
      setNewProjForm({ project_code: '', name: '', location: '', target_handover_date: '2027-03-15', general_site_cost: '0', approval_overhead: '0', interruption_cost: '250000' });
      notify(`Created ${created.project_code}`, 'success');
      await onRefresh();
      onSelectProject(created.project_id);
    } catch (err) {
      notify(err.message, 'error');
    }
  };

  return (
    <>
      <div className="inline-row" style={{ justifyContent: 'space-between' }}>
        <div className="project-pills" style={{ flex: 1 }}>
          {projects.map((p) => (
            <button
              key={p.project_id}
              type="button"
              className={`project-pill ${p.project_id === activeId ? 'active' : ''}`}
              onClick={() => onSelectProject(p.project_id)}
            >
              <span>{p.project_code}</span>
              <small>{p.name.split(' ').slice(0, 2).join(' ')}</small>
            </button>
          ))}
        </div>
        <button type="button" className="btn btn-primary btn-sm" onClick={() => setNewProjectOpen(true)}>
          + New Project
        </button>
      </div>

      {loading || !detail ? (
        <div className="empty-state"><div className="spinner dark" style={{ margin: '0 auto 10px' }} />Loading project details…</div>
      ) : (
        <>
          <div className="card">
            <div className="card-header">
              <div>
                <div className="inline-row">
                  <h2>{detail.project_code} · {detail.name}</h2>
                  <StatusBadge status={detail.status} />
                  {detail.is_locked && <StatusBadge status="warning" label="Locked" />}
                </div>
                <div className="card-subtitle">
                  {detail.location} · Target: {formatDateShort(detail.target_handover_date)} · Owner: {detail.owner_name || '—'}
                </div>
              </div>
              <div className="inline-row">
                <button type="button" className="btn btn-secondary btn-sm" onClick={toggleProjectLock}>
                  {detail.is_locked ? 'Unlock' : 'Lock Project'}
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => {
                    setProgForm({ physical_progress: detail.physical_progress, financial_progress: detail.financial_progress, reported_by: detail.owner_name || 'Site Engineer', notes: '' });
                    setProgressModal({ milestone_id: null, label: `${detail.project_code} Overall` });
                  }}
                >
                  Log Progress
                </button>
              </div>
            </div>
            <div className="card-body">
              <div className="grid-3">
                <div>
                  <div className="kpi-label">Physical Progress</div>
                  <div style={{ fontSize: 22, fontWeight: 800, margin: '4px 0' }}>{detail.physical_progress}%</div>
                  <div className="progress-track"><div className="progress-fill emerald" style={{ width: `${detail.physical_progress}%` }} /></div>
                </div>
                <div>
                  <div className="kpi-label">Financial Progress</div>
                  <div style={{ fontSize: 22, fontWeight: 800, margin: '4px 0' }}>{detail.financial_progress}%</div>
                  <div className="progress-track"><div className="progress-fill" style={{ width: `${detail.financial_progress}%` }} /></div>
                </div>
                <div>
                  <div className="kpi-label">Cost to Handover (Kᵢ)</div>
                  <div style={{ fontSize: 22, fontWeight: 800, margin: '4px 0' }} className="mono">{formatINR(detail.total_cost_to_handover)}</div>
                  <div style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                    {projectDiag?.handover_feasible
                      ? `Optimal handover: Day ${projectDiag.planned_handover_day} (${formatDateShort(projectDiag.planned_handover_date)})`
                      : (projectDiag?.reasons?.[0] || 'Not feasible in current 90d plan')}
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* Schedule Gantt */}
          {projectSchedule.length > 0 && (
            <div className="card">
              <div className="card-header">
                <div>
                  <h2>Optimized Milestone Schedule</h2>
                  <div className="card-subtitle">Recommended execution bars from latest {latestRun?.horizon_days || 90}-day plan</div>
                </div>
              </div>
              <div className="card-body">
                <GanttTimeline items={projectSchedule} horizonDays={latestRun?.horizon_days || 90} />
              </div>
            </div>
          )}

          {/* Milestones & Handover Checklist */}
          <div className="grid-asymmetric">
            <div className="card">
              <div className="card-header">
                <div>
                  <h2>Milestones &amp; Dependencies</h2>
                  <div className="card-subtitle">{detail.milestones?.length || 0} milestones · {detail.dependencies?.length || 0} DAG links</div>
                </div>
              </div>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Milestone</th>
                      <th className="num">Days</th>
                      <th className="num">Rem. Cost</th>
                      <th>Progress</th>
                      <th>Resources</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(detail.milestones || []).map((m) => (
                      <tr key={m.milestone_id}>
                        <td>
                          <strong>{m.code}</strong> · {m.name}
                          <div style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                            <StatusBadge status={m.status} /> {m.is_mandatory ? '· Mandatory' : ''}
                          </div>
                        </td>
                        <td className="num">{m.remaining_duration_days || m.duration_days}d</td>
                        <td className="num">{formatINR(m.estimated_remaining_cost)}</td>
                        <td style={{ fontSize: 11.5 }} className="mono">P:{m.actual_progress}% / F:{m.financial_progress}%</td>
                        <td style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                          {m.resources?.length ? m.resources.map((r) => `${r.resource_name.split(' ')[0]} (${r.quantity})`).join(', ') : '—'}
                        </td>
                        <td>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            onClick={() => {
                              setProgForm({ physical_progress: m.actual_progress, financial_progress: m.financial_progress, reported_by: detail.owner_name || 'Site Engineer', notes: '' });
                              setProgressModal({ milestone_id: m.milestone_id, label: `${detail.project_code}/${m.code}` });
                            }}
                          >
                            Update
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {detail.dependencies?.length > 0 && (
                <div className="card-body" style={{ borderTop: '1px solid var(--border)', fontSize: 12, color: 'var(--ink-muted)' }}>
                  <strong style={{ color: 'var(--ink-secondary)' }}>DAG Edges: </strong>
                  {detail.dependencies.map((d) => `${d.predecessor_code} → ${d.successor_code} (${d.dependency_type}${d.lag_days ? `+${d.lag_days}d` : ''})`).join('  ·  ')}
                </div>
              )}
            </div>

            <div className="card">
              <div className="card-header">
                <div>
                  <h2>Handover Checklist</h2>
                  <div className="card-subtitle">
                    {detail.handover_status?.mandatory_verified}/{detail.handover_status?.mandatory_total} mandatory verified
                  </div>
                </div>
                <StatusBadge status={detail.handover_status?.ready_for_handover ? 'verified' : 'pending'} label={detail.handover_status?.ready_for_handover ? 'Ready' : 'Incomplete'} />
              </div>
              <div className="card-body">
                <div className="alert-list">
                  {(detail.handover_status?.requirements || []).map((req) => (
                    <div className={`alert-item ${req.status === 'verified' ? 'success' : ''}`} key={req.requirement_id}>
                      <div>
                        <strong style={{ textTransform: 'capitalize' }}>{req.requirement_type}</strong>
                        {req.milestone_code && <span style={{ fontSize: 11, opacity: 0.8 }}> · {req.milestone_code}</span>}
                        <div>{req.description}</div>
                      </div>
                      <button
                        type="button"
                        className={`btn btn-sm ${req.status === 'verified' ? 'btn-secondary' : 'btn-success'}`}
                        onClick={() => toggleHandoverCheck(req)}
                      >
                        {req.status === 'verified' ? 'Undo' : 'Verify'}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </>
      )}

      {/* Progress Update Modal */}
      <Modal
        open={Boolean(progressModal)}
        title={`Update Progress — ${progressModal?.label || ''}`}
        onClose={() => setProgressModal(null)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setProgressModal(null)}>Cancel</button>
            <button type="submit" form="progress-form" className="btn btn-primary">Save Verified Update</button>
          </>
        }
      >
        <form id="progress-form" onSubmit={submitProgress} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="form-grid">
            <div className="field">
              <label>Physical Progress (%)</label>
              <input className="input" type="number" min="0" max="100" step="0.5" value={progForm.physical_progress} onChange={(e) => setProgForm({ ...progForm, physical_progress: e.target.value })} required />
            </div>
            <div className="field">
              <label>Financial Progress (%)</label>
              <input className="input" type="number" min="0" max="100" step="0.5" value={progForm.financial_progress} onChange={(e) => setProgForm({ ...progForm, financial_progress: e.target.value })} required />
            </div>
          </div>
          <div className="field">
            <label>Reported / Verified By</label>
            <input className="input" value={progForm.reported_by} onChange={(e) => setProgForm({ ...progForm, reported_by: e.target.value })} required />
          </div>
          <div className="field">
            <label>Notes / Evidence Reference</label>
            <textarea className="textarea" value={progForm.notes} onChange={(e) => setProgForm({ ...progForm, notes: e.target.value })} placeholder="Site measurement sheet, photo ref, invoice ref…" />
          </div>
        </form>
      </Modal>

      {/* New Project Modal */}
      <Modal
        open={newProjectOpen}
        title="Add New Construction Project"
        onClose={() => setNewProjectOpen(false)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setNewProjectOpen(false)}>Cancel</button>
            <button type="submit" form="new-project-form" className="btn btn-primary">Create Project</button>
          </>
        }
      >
        <form id="new-project-form" onSubmit={submitNewProject} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="form-grid">
            <div className="field">
              <label>Project Code</label>
              <input className="input" placeholder="SITE-008" value={newProjForm.project_code} onChange={(e) => setNewProjForm({ ...newProjForm, project_code: e.target.value })} required />
            </div>
            <div className="field">
              <label>Location</label>
              <input className="input" placeholder="City, State" value={newProjForm.location} onChange={(e) => setNewProjForm({ ...newProjForm, location: e.target.value })} />
            </div>
          </div>
          <div className="field">
            <label>Project Name</label>
            <input className="input" placeholder="e.g. Oakridge Residency Tower D" value={newProjForm.name} onChange={(e) => setNewProjForm({ ...newProjForm, name: e.target.value })} required />
          </div>
          <div className="form-grid">
            <div className="field">
              <label>Target Handover Date</label>
              <input className="input" type="date" value={newProjForm.target_handover_date} onChange={(e) => setNewProjForm({ ...newProjForm, target_handover_date: e.target.value })} />
            </div>
            <div className="field">
              <label>Interruption Cost (₹)</label>
              <input className="input" type="number" min="0" value={newProjForm.interruption_cost} onChange={(e) => setNewProjForm({ ...newProjForm, interruption_cost: e.target.value })} />
            </div>
          </div>
        </form>
      </Modal>
    </>
  );
}
