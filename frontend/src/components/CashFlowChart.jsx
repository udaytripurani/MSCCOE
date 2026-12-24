import { useState } from 'react';
import { formatINR } from '../api/client';

/**
 * Lightweight responsive SVG Cash-Flow Projection Chart with hover/touch inspection.
 */
export function CashFlowChart({ series = [], reserve = 0, height = 250 }) {
  const [hoverIdx, setHoverIdx] = useState(null);

  if (!series || series.length === 0) {
    return <div className="empty-state">No cash-flow projection available yet.</div>;
  }

  const allValues = series.flatMap((s) => s.points.map((p) => p.closing_cash));
  allValues.push(reserve || 0);
  const rawMin = Math.min(...allValues, 0);
  const rawMax = Math.max(...allValues, reserve * 1.4, 1000000);
  const pad = (rawMax - rawMin) * 0.1 || 1000000;
  const minY = Math.max(0, rawMin - pad * 0.5);
  const maxY = rawMax + pad;

  const W = 720;
  const H = height;
  const ml = 68;
  const mr = 18;
  const mt = 16;
  const mb = 30;
  const plotW = W - ml - mr;
  const plotH = H - mt - mb;

  const maxDay = Math.max(...series.map((s) => s.points.length), 1);
  const xOf = (day) => ml + ((day - 1) / Math.max(maxDay - 1, 1)) * plotW;
  const yOf = (val) => mt + plotH - ((val - minY) / Math.max(maxY - minY, 1)) * plotH;

  const yTicks = 4;
  const tickValues = Array.from({ length: yTicks + 1 }, (_, i) => minY + ((maxY - minY) * i) / yTicks);
  const xTicks = [1, 15, 30, 45, 60, 75, maxDay].filter((v, i, a) => v <= maxDay && a.indexOf(v) === i);

  const reserveY = yOf(reserve || 0);

  return (
    <div>
      <div className="chart-wrap">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          style={{ width: '100%', minWidth: 320, height: 'auto', display: 'block' }}
          onMouseLeave={() => setHoverIdx(null)}
        >
          {/* Gridlines & Y labels */}
          {tickValues.map((tv, i) => {
            const yy = yOf(tv);
            return (
              <g key={i}>
                <line x1={ml} y1={yy} x2={W - mr} y2={yy} stroke="#e2e8f0" strokeWidth="1" />
                <text x={ml - 8} y={yy + 4} textAnchor="end" fontSize="10.5" fill="#64748b" fontFamily="JetBrains Mono, monospace">
                  {formatINR(tv)}
                </text>
              </g>
            );
          })}

          {/* X labels */}
          {xTicks.map((d) => (
            <text key={d} x={xOf(d)} y={H - 8} textAnchor="middle" fontSize="10.5" fill="#64748b" fontFamily="JetBrains Mono, monospace">
              D{d}
            </text>
          ))}

          {/* Minimum reserve dashed line */}
          {reserve > 0 && (
            <g>
              <line x1={ml} y1={reserveY} x2={W - mr} y2={reserveY} stroke="#dc2626" strokeWidth="1.5" strokeDasharray="5 4" />
              <text x={W - mr} y={Math.max(mt + 11, reserveY - 5)} textAnchor="end" fontSize="10" fontWeight="600" fill="#dc2626">
                Reserve {formatINR(reserve)}
              </text>
            </g>
          )}

          {/* Area under primary series */}
          {series[0]?.points.length > 1 && (
            <path
              d={
                `M ${xOf(1)} ${mt + plotH} ` +
                series[0].points.map((p) => `L ${xOf(p.day_index)} ${yOf(p.closing_cash)}`).join(' ') +
                ` L ${xOf(series[0].points[series[0].points.length - 1].day_index)} ${mt + plotH} Z`
              }
              fill={series[0].color}
              fillOpacity="0.08"
            />
          )}

          {/* Lines */}
          {series.map((s) => (
            <path
              key={s.name}
              d={s.points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${xOf(p.day_index)} ${yOf(p.closing_cash)}`).join(' ')}
              fill="none"
              stroke={s.color}
              strokeWidth={s.dashed ? 1.8 : 2.5}
              strokeDasharray={s.dashed ? '6 4' : undefined}
              strokeLinejoin="round"
            />
          ))}

          {/* Hover vertical line & points */}
          {hoverIdx !== null && (
            <g>
              <line x1={xOf(hoverIdx)} y1={mt} x2={xOf(hoverIdx)} y2={mt + plotH} stroke="#94a3b8" strokeDasharray="3 3" strokeWidth="1" />
              {series.map((s) => {
                const pt = s.points.find((p) => p.day_index === hoverIdx);
                if (!pt) return null;
                return <circle key={s.name} cx={xOf(hoverIdx)} cy={yOf(pt.closing_cash)} r="4" fill={s.color} stroke="#fff" strokeWidth="1.5" />;
              })}
            </g>
          )}

          {/* Invisible interaction hit regions */}
          {Array.from({ length: maxDay }, (_, i) => i + 1).map((d) => (
            <rect
              key={d}
              x={xOf(d) - plotW / (maxDay * 2)}
              y={mt}
              width={Math.max(4, plotW / maxDay)}
              height={plotH}
              fill="transparent"
              onMouseEnter={() => setHoverIdx(d)}
              onClick={() => setHoverIdx(d)}
            />
          ))}
        </svg>
      </div>

      {/* Interactive readout & legend */}
      <div className="inline-row" style={{ justifyContent: 'space-between', marginTop: 8 }}>
        <div className="chart-legend" style={{ marginTop: 0 }}>
          {series.map((s) => (
            <span key={s.name}>
              <span className="legend-dot" style={{ background: s.color }} />
              {s.label}
            </span>
          ))}
        </div>
        {hoverIdx !== null && (
          <div style={{ fontSize: 12, color: 'var(--ink-secondary)' }} className="mono">
            <strong>Day {hoverIdx}:</strong>{' '}
            {series.map((s) => {
              const pt = s.points.find((p) => p.day_index === hoverIdx);
              return pt ? `${s.label} ${formatINR(pt.closing_cash)}` : '';
            }).filter(Boolean).join(' · ')}
          </div>
        )}
      </div>
    </div>
  );
}
