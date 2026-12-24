const CAT_COLORS = {
  structure: '#334155',
  masonry_plaster: '#475569',
  electrical: '#0284c7',
  plumbing: '#0891b2',
  finishes: '#2563eb',
  lifts_equipment: '#b45309',
  utilities: '#0d9488',
  external_works: '#64748b',
  inspection: '#059669',
  approval: '#dc2626',
  snagging: '#d97706',
  documentation: '#16a34a',
};

export function GanttTimeline({ items = [], horizonDays = 90 }) {
  if (!items.length) {
    return <div className="empty-state">No scheduled milestone bars available.</div>;
  }

  return (
    <div style={{ overflowX: 'auto', WebkitOverflowScrolling: 'touch' }}>
      <div style={{ minWidth: 380 }}>
        {/* Axis header */}
        <div className="gantt-row" style={{ borderBottom: '1px solid var(--border-strong)', paddingBottom: 6 }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--ink-muted)', textTransform: 'uppercase' }}>
            Milestone
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, color: 'var(--ink-muted)' }} className="mono">
            <span>D1</span>
            <span>D{Math.round(horizonDays * 0.25)}</span>
            <span>D{Math.round(horizonDays * 0.5)}</span>
            <span>D{Math.round(horizonDays * 0.75)}</span>
            <span>D{horizonDays}</span>
          </div>
        </div>

        {items.map((item) => {
          const s = item.planned_start_day;
          const f = item.planned_finish_day;
          const color = item.planned_status === 'completed'
            ? '#059669'
            : item.planned_status === 'deferred'
              ? '#94a3b8'
              : CAT_COLORS[item.category] || '#2563eb';
          const leftPct = s ? ((s - 1) / horizonDays) * 100 : 0;
          const widthPct = s && f ? Math.max(2.2, ((f - s + 1) / horizonDays) * 100) : 0;

          return (
            <div className="gantt-row" key={item.schedule_id || item.milestone_id}>
              <div className="gantt-label">
                <strong>{item.milestone_code || item.code}</strong>
                <span title={item.milestone_name || item.name}>{item.milestone_name || item.name}</span>
              </div>
              <div className="gantt-track">
                {s && f ? (
                  <div
                    className="gantt-bar"
                    style={{
                      left: `${Math.min(leftPct, 97)}%`,
                      width: `${Math.min(widthPct, 100 - leftPct)}%`,
                      background: color,
                    }}
                    title={`Day ${s} – Day ${f} (${item.planned_status})`}
                  >
                    D{s}–{f}
                  </div>
                ) : (
                  <div
                    style={{
                      position: 'absolute',
                      inset: 0,
                      display: 'flex',
                      alignItems: 'center',
                      paddingLeft: 8,
                      fontSize: 11,
                      color: item.planned_status === 'completed' ? 'var(--success)' : 'var(--ink-muted)',
                      fontWeight: 600,
                    }}
                  >
                    {item.planned_status === 'completed' ? '✓ Completed prior to Day 1' : item.planned_status === 'blocked' ? 'Blocked' : 'Deferred beyond horizon'}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
