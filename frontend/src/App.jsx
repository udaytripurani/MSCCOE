import { useCallback, useEffect, useState } from 'react';
import { api, formatDateShort } from './api/client';
import { Modal } from './components/Modal';
import { StatusBadge } from './components/StatusBadge';
import { ApprovalsAudit } from './pages/ApprovalsAudit';
import { CashFlowTimeline } from './pages/CashFlowTimeline';
import { PortfolioOverview } from './pages/PortfolioOverview';
import { ProjectDetails } from './pages/ProjectDetails';
import { RecommendedAllocation } from './pages/RecommendedAllocation';
import { WhatIfAnalysis } from './pages/WhatIfAnalysis';

const NAV_ITEMS = [
  {
    id: 'overview',
    label: 'Portfolio Overview',
    shortLabel: 'Overview',
    icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /></svg>,
  },
  {
    id: 'projects',
    label: 'Project Details',
    shortLabel: 'Projects',
    icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 21h18M5 21V7l7-4 7 4v14M9 21v-4h6v4" /></svg>,
  },
  {
    id: 'cashflow',
    label: 'Cash-Flow Timeline',
    shortLabel: 'Cash',
    icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 3v18h18" /><path d="m7 14 4-4 4 3 5-6" /></svg>,
  },
  {
    id: 'allocations',
    label: 'Recommended Allocation',
    shortLabel: 'Plan',
    icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2" /><rect x="9" y="3" width="6" height="4" rx="1" /><path d="m9 14 2 2 4-4" /></svg>,
  },
  {
    id: 'whatif',
    label: 'What-If Analysis',
    shortLabel: 'What-If',
    icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="18" cy="18" r="3" /><circle cx="6" cy="6" r="3" /><path d="M6 21V9a9 9 0 0 0 9 9" /><path d="M18 3v6a9 9 0 0 1-9-9" opacity=".35" /></svg>,
  },
  {
    id: 'audit',
    label: 'Approvals & Audit',
    shortLabel: 'Audit',
    icon: <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" /><path d="m9 12 2 2 4-4" /></svg>,
  },
];

export default function App() {
  const [page, setPage] = useState('overview');
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [overview, setOverview] = useState(null);
  const [receipts, setReceipts] = useState([]);
  const [resources, setResources] = useState([]);
  const [selectedProjectId, setSelectedProjectId] = useState(null);
  const [runModalOpen, setRunModalOpen] = useState(false);
  const [runningOpt, setRunningOpt] = useState(false);
  const [toast, setToast] = useState(null);

  const [runForm, setRunForm] = useState({
    planning_date: '2026-12-24',
    horizon_days: 90,
    minimum_cash_reserve: 5000000,
    scenario_policy: 'conservative_feasibility_base_plan',
    objective_profile: 'maximum_handovers_then_earliest',
    include_resource_constraints: true,
    include_site_preservation: true,
    include_schedule_continuity: true,
  });

  const notify = useCallback((message, tone = 'info') => {
    setToast({ message, tone });
    window.clearTimeout(window.__msccoe_toast);
    window.__msccoe_toast = window.setTimeout(() => setToast(null), 4000);
  }, []);

  const loadData = useCallback(async () => {
    try {
      const [ov, rec, res] = await Promise.all([
        api.getOverview(),
        api.getReceipts(),
        api.getResources(),
      ]);
      setOverview(ov);
      setReceipts(rec);
      setResources(res);
      if (!selectedProjectId && ov.projects?.length) {
        setSelectedProjectId(ov.projects[0].project_id);
      }
    } catch (e) {
      notify(`Failed to reach API: ${e.message}`, 'error');
    }
  }, [notify, selectedProjectId]);

  useEffect(() => {
    loadData();
  }, []);

  const handleNavigate = (nextPage) => {
    setPage(nextPage);
    setDrawerOpen(false);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleSelectProject = (pid) => {
    setSelectedProjectId(pid);
    setPage('projects');
    setDrawerOpen(false);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handleRunOptimization = async (e) => {
    e.preventDefault();
    setRunningOpt(true);
    try {
      const res = await api.runOptimization({
        ...runForm,
        horizon_days: Number(runForm.horizon_days),
        minimum_cash_reserve: Number(runForm.minimum_cash_reserve),
      });
      setRunModalOpen(false);
      notify(
        `Optimization ${res.status}: ${res.maximum_handovers ?? 0} handovers in ${res.runtime_seconds ?? '—'}s`,
        res.status === 'optimal' || res.status === 'feasible' ? 'success' : 'error',
      );
      await loadData();
    } catch (err) {
      notify(err.message, 'error');
    } finally {
      setRunningOpt(false);
    }
  };

  const activeNav = NAV_ITEMS.find((n) => n.id === page) || NAV_ITEMS[0];
  const latestRun = overview?.latest_run;
  const projects = overview?.projects || [];
  const pendingCount = overview?.pending_approvals || 0;

  return (
    <div className="app-shell">
      {/* Mobile Sidebar Backdrop */}
      <div
        className={`sidebar-backdrop ${drawerOpen ? 'open' : ''}`}
        onClick={() => setDrawerOpen(false)}
      />

      {/* Sidebar / Mobile Drawer */}
      <aside className={`sidebar ${drawerOpen ? 'open' : ''}`} aria-label="Primary navigation">
        <div className="sidebar-brand">
          <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
            <div className="brand-mark">MC</div>
            <div>
              <span className="brand-title">MSCCOE</span>
              <span className="brand-sub">Capital Optimizer v1.0</span>
            </div>
          </div>
          <button
            type="button"
            className="sidebar-close-btn"
            onClick={() => setDrawerOpen(false)}
            aria-label="Close navigation"
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M18 6 6 18M6 6l12 12" /></svg>
          </button>
        </div>

        <nav className="sidebar-nav">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${page === item.id ? 'active' : ''}`}
              onClick={() => handleNavigate(item.id)}
            >
              {item.icon}
              <span>{item.label}</span>
              {item.id === 'audit' && pendingCount > 0 && (
                <span className="nav-badge">{pendingCount}</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div>Solver: <strong>HiGHS (Pyomo MILP)</strong></div>
          <div>Horizon: <strong>{latestRun?.horizon_days || 90} days rolling</strong></div>
          <div>Objective: <strong>Max → Earliest Handover</strong></div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="menu-btn"
              onClick={() => setDrawerOpen(true)}
              aria-label="Open navigation menu"
            >
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 6h18M3 12h18M3 18h18" /></svg>
            </button>
            <div className="topbar-title-group">
              <h1>{activeNav.label}</h1>
              <div className="topbar-meta">
                <span>Plan date: <strong>{formatDateShort(latestRun?.planning_date || '2026-12-24')}</strong></span>
                <span className="meta-sep">·</span>
                <span className="meta-extra">{projects.length} active sites</span>
                {latestRun && <StatusBadge status={latestRun.status} />}
              </div>
            </div>
          </div>

          <div className="topbar-actions">
            <button
              type="button"
              className="btn btn-secondary btn-sm hide-mobile"
              onClick={loadData}
              title="Refresh data"
            >
              Refresh
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => setRunModalOpen(true)}
            >
              Run Optimizer
            </button>
          </div>
        </header>

        <main className="page-content">
          {page === 'overview' && (
            <PortfolioOverview
              overview={overview}
              onNavigate={handleNavigate}
              onSelectProject={handleSelectProject}
            />
          )}
          {page === 'projects' && (
            <ProjectDetails
              projects={projects}
              selectedProjectId={selectedProjectId}
              onSelectProject={setSelectedProjectId}
              latestRun={latestRun}
              onRefresh={loadData}
              notify={notify}
            />
          )}
          {page === 'cashflow' && (
            <CashFlowTimeline
              latestRun={latestRun}
              projects={projects}
              onRefresh={loadData}
              notify={notify}
            />
          )}
          {page === 'allocations' && (
            <RecommendedAllocation
              latestRun={latestRun}
              onSelectProject={handleSelectProject}
            />
          )}
          {page === 'whatif' && (
            <WhatIfAnalysis
              latestRun={latestRun}
              projects={projects}
              receipts={receipts}
              resources={resources}
              notify={notify}
            />
          )}
          {page === 'audit' && (
            <ApprovalsAudit
              onRefresh={loadData}
              notify={notify}
            />
          )}
        </main>
      </div>

      {/* Mobile Bottom Tab Navigation */}
      <nav className="bottom-nav" aria-label="Mobile quick navigation">
        {NAV_ITEMS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`bottom-nav-btn ${page === item.id ? 'active' : ''}`}
            onClick={() => handleNavigate(item.id)}
          >
            {item.icon}
            <span>{item.shortLabel}</span>
            {item.id === 'audit' && pendingCount > 0 && <span className="bottom-dot" />}
          </button>
        ))}
      </nav>

      {/* Run Optimizer Modal */}
      <Modal
        open={runModalOpen}
        title="Run Daily MILP Optimization"
        onClose={() => !runningOpt && setRunModalOpen(false)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setRunModalOpen(false)} disabled={runningOpt}>Cancel</button>
            <button type="submit" form="run-opt-form" className="btn btn-primary" disabled={runningOpt}>
              {runningOpt ? <><span className="spinner" /> Solving…</> : 'Execute Optimization'}
            </button>
          </>
        }
      >
        <form id="run-opt-form" onSubmit={handleRunOptimization} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="form-grid">
            <div className="field">
              <label>Planning Date</label>
              <input className="input" type="date" value={runForm.planning_date} onChange={(e) => setRunForm({ ...runForm, planning_date: e.target.value })} required />
            </div>
            <div className="field">
              <label>Horizon (days)</label>
              <input className="input" type="number" min="7" max="180" value={runForm.horizon_days} onChange={(e) => setRunForm({ ...runForm, horizon_days: e.target.value })} required />
            </div>
            <div className="field">
              <label>Min Cash Reserve (₹)</label>
              <input className="input" type="number" min="0" step="500000" value={runForm.minimum_cash_reserve} onChange={(e) => setRunForm({ ...runForm, minimum_cash_reserve: e.target.value })} required />
            </div>
            <div className="field">
              <label>Scenario Policy</label>
              <select className="select" value={runForm.scenario_policy} onChange={(e) => setRunForm({ ...runForm, scenario_policy: e.target.value })}>
                <option value="conservative_feasibility_base_plan">Conservative Feasibility + Base Plan</option>
                <option value="base_only">Base Only (Fast)</option>
                <option value="conservative_only">Conservative Only</option>
                <option value="optimistic_only">Optimistic Only</option>
              </select>
            </div>
          </div>

          <div className="field">
            <label>Objective Profile</label>
            <select className="select" value={runForm.objective_profile} onChange={(e) => setRunForm({ ...runForm, objective_profile: e.target.value })}>
              <option value="maximum_handovers_then_earliest">Max Handovers → Earliest Dates → Min Disruption</option>
              <option value="priority_weighted_handovers">Priority-Weighted Max Handovers</option>
            </select>
          </div>

          <label style={{ display: 'flex', alignItems: 'center', gap: 9, fontSize: 13 }}>
            <input type="checkbox" checked={runForm.include_resource_constraints} onChange={(e) => setRunForm({ ...runForm, include_resource_constraints: e.target.checked })} />
            Enforce shared contractor &amp; equipment capacity
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 9, fontSize: 13 }}>
            <input type="checkbox" checked={runForm.include_site_preservation} onChange={(e) => setRunForm({ ...runForm, include_site_preservation: e.target.checked })} />
            Include mandatory site preservation costs
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 9, fontSize: 13 }}>
            <input type="checkbox" checked={runForm.include_schedule_continuity} onChange={(e) => setRunForm({ ...runForm, include_schedule_continuity: e.target.checked })} />
            Penalize unnecessary changes vs approved plan
          </label>
        </form>
      </Modal>

      {toast && (
        <div className={`toast ${toast.tone}`} role="status">
          <span>{toast.message}</span>
          <button type="button" onClick={() => setToast(null)} style={{ background: 'transparent', border: 0, color: '#fff', cursor: 'pointer', fontSize: 16 }}>×</button>
        </div>
      )}
    </div>
  );
}
