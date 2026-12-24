/**
 * API client and INR currency formatters for MSCCOE.
 */

const BASE = '/api/v1';

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, {
    headers: options.body instanceof FormData ? {} : { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      detail = err.detail || err.message || detail;
    } catch {
      /* ignore parse error */
    }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
  }
  return res.json();
}

export const api = {
  // Overview & Platform
  getOverview: () => request('/dashboard/overview'),
  getValidation: () => request('/validation'),
  getAudit: (limit = 100) => request(`/audit?limit=${limit}`),
  getResources: () => request('/resources'),
  updateResourceCapacity: (body) => request('/resources/capacity', { method: 'POST', body: JSON.stringify(body) }),
  getImportBatches: () => request('/imports/batches'),
  uploadTransactionsCsv: (file) => {
    const fd = new FormData();
    fd.append('file', file);
    return request('/imports/transactions-csv', { method: 'POST', body: fd });
  },
  uploadReceiptsCsv: (file) => {
    const fd = new FormData();
    fd.append('file', file);
    return request('/imports/receipts-csv', { method: 'POST', body: fd });
  },

  // Projects
  getProjects: () => request('/projects'),
  getProject: (id) => request(`/projects/${id}`),
  createProject: (body) => request('/projects', { method: 'POST', body: JSON.stringify(body) }),
  updateProject: (id, body) => request(`/projects/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  createMilestone: (pid, body) => request(`/projects/${pid}/milestones`, { method: 'POST', body: JSON.stringify(body) }),
  updateMilestone: (mid, body) => request(`/milestones/${mid}`, { method: 'PATCH', body: JSON.stringify(body) }),
  recordProgress: (pid, body) => request(`/projects/${pid}/progress`, { method: 'POST', body: JSON.stringify(body) }),
  updateHandoverCheck: (cid, body) => request(`/handover-checks/${cid}`, { method: 'PATCH', body: JSON.stringify(body) }),

  // Finance
  getCashPosition: () => request('/finance/cash-position'),
  getTransactions: () => request('/finance/transactions'),
  getReceipts: () => request('/finance/receipts'),
  createReceipt: (body) => request('/finance/receipts', { method: 'POST', body: JSON.stringify(body) }),
  updateReceipt: (id, body) => request(`/finance/receipts/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  getObligations: () => request('/finance/obligations'),
  createObligation: (body) => request('/finance/obligations', { method: 'POST', body: JSON.stringify(body) }),
  recordPayment: (body) => request('/finance/payments', { method: 'POST', body: JSON.stringify(body) }),
  getVendors: () => request('/finance/vendors'),
  getCommitments: () => request('/finance/commitments'),

  // Optimization & Governance
  runOptimization: (body) => request('/optimization/runs', { method: 'POST', body: JSON.stringify(body) }),
  listRuns: () => request('/optimization/runs'),
  getRunResults: (id) => request(`/optimization/runs/${id}/results`),
  runWhatIf: (runId, body) => request(`/optimization/runs/${runId}/what-if`, { method: 'POST', body: JSON.stringify(body) }),
  compareRuns: (baseId, altId) => request(`/optimization/compare?baseline_run_id=${baseId}&what_if_run_id=${altId}`),
  listRecommendations: () => request('/recommendations'),
  getRecommendation: (id) => request(`/recommendations/${id}`),
  approveRecommendation: (id, body) => request(`/recommendations/${id}/approve`, { method: 'POST', body: JSON.stringify(body) }),
  rejectRecommendation: (id, body) => request(`/recommendations/${id}/reject`, { method: 'POST', body: JSON.stringify(body) }),
  overrideRecommendation: (id, body) => request(`/recommendations/${id}/override`, { method: 'POST', body: JSON.stringify(body) }),
};

export function formatINR(value, compact = true) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '₹—';
  const num = Number(value);
  const abs = Math.abs(num);
  const sign = num < 0 ? '−' : '';
  if (compact) {
    if (abs >= 1e7) return `${sign}₹${(abs / 1e7).toFixed(2)} Cr`;
    if (abs >= 1e5) return `${sign}₹${(abs / 1e5).toFixed(1)} L`;
  }
  return `${sign}₹${abs.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`;
}

export function formatDateShort(dateStr) {
  if (!dateStr) return '—';
  const d = new Date(`${dateStr.slice(0, 10)}T00:00:00`);
  if (Number.isNaN(d.getTime())) return dateStr;
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' });
}

export function formatDateTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
}
