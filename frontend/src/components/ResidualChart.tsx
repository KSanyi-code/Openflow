import { useMemo, useState } from 'react';
import type { ResidualSample } from '../types';

const SERIES = [
  { key: 'Ux', label: 'Ux', color: '#22d3ee' },
  { key: 'Uy', label: 'Uy', color: '#38bdf8' },
  { key: 'Uz', label: 'Uz', color: '#818cf8' },
  { key: 'p', label: 'p', color: '#fbbf24' },
  { key: 'k', label: 'k', color: '#4ade80' },
  { key: 'omega', label: 'omega', color: '#fb7185' },
] as const;

const CHART = { left: 42, right: 12, top: 12, bottom: 26, width: 620, height: 190 };
const Y_TICKS = [1, 1e-1, 1e-2, 1e-3, 1e-4, 1e-5, 1e-6];

export function ResidualChart({
  samples,
  timeLabel,
  targetTime,
}: {
  samples: ResidualSample[];
  timeLabel: string;
  targetTime: number;
}) {
  const [enabled, setEnabled] = useState<Record<string, boolean>>(
    Object.fromEntries(SERIES.map(({ key }) => [key, true])),
  );
  const [hovered, setHovered] = useState<{
    label: string;
    time: number;
    value: number;
  } | null>(null);
  const plotWidth = CHART.width - CHART.left - CHART.right;
  const plotHeight = CHART.height - CHART.top - CHART.bottom;
  const maxTime = Math.max(
    1,
    targetTime,
    ...samples.map((sample) => sample.time),
  );

  const polylines = useMemo(
    () =>
      SERIES.map((series) => ({
        ...series,
        points: samples
          .map((sample) => {
            const value = sample.residuals[series.key];
            if (value === undefined || !Number.isFinite(value)) return null;
            const x =
              CHART.left + (Math.max(0, sample.time) / maxTime) * plotWidth;
            const logValue = Math.log10(Math.max(value, 1e-6));
            const y = CHART.top + ((0 - logValue) / 6) * plotHeight;
            return { x, y, value, time: sample.time };
          })
          .filter((point): point is NonNullable<typeof point> => point !== null),
      })),
    [maxTime, plotHeight, plotWidth, samples],
  );

  return (
    <div className="rounded border border-[#252b32] bg-[#0c0f13] p-2.5">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-[10px] font-medium text-slate-300">
            Live residual convergence
          </div>
          <div className="mono text-[8px] text-slate-600">
            log10 residual · {timeLabel}
          </div>
        </div>
        <div className="flex flex-wrap gap-1">
          {SERIES.map((series) => (
            <button
              type="button"
              key={series.key}
              aria-pressed={enabled[series.key]}
              onClick={() =>
                setEnabled((current) => ({
                  ...current,
                  [series.key]: !current[series.key],
                }))
              }
              className={`rounded border px-1.5 py-0.5 mono text-[8px] ${
                enabled[series.key]
                  ? 'border-[#343b45] bg-[#171b20]'
                  : 'border-transparent bg-[#101419] text-slate-700'
              }`}
              style={{ color: enabled[series.key] ? series.color : undefined }}
            >
              {series.label}
            </button>
          ))}
        </div>
      </div>
      <div className="mono mb-1 min-h-3 text-[8px] text-slate-500">
        {hovered
          ? `${hovered.label} · time ${hovered.time.toPrecision(4)} · residual ${hovered.value.toExponential(3)}`
          : samples.length
            ? 'Hover a plotted point for its residual'
            : 'Waiting for solver residuals'}
      </div>
      <svg
        viewBox={`0 0 ${CHART.width} ${CHART.height}`}
        role="img"
        aria-label="Live solver residual convergence chart"
        className="block h-36 w-full"
        onMouseLeave={() => setHovered(null)}
      >
        {Y_TICKS.map((tick, index) => {
          const y = CHART.top + (index / 6) * plotHeight;
          return (
            <g key={tick}>
              <line
                x1={CHART.left}
                x2={CHART.width - CHART.right}
                y1={y}
                y2={y}
                stroke="#27303a"
                strokeDasharray={index === 0 || index === 6 ? undefined : '2 4'}
              />
              <text
                x={CHART.left - 6}
                y={y + 3}
                textAnchor="end"
                fill="#64748b"
                fontSize="8"
              >
                {tick === 1 ? '1e0' : `1e-${index}`}
              </text>
            </g>
          );
        })}
        <line
          x1={CHART.left}
          x2={CHART.width - CHART.right}
          y1={CHART.height - CHART.bottom}
          y2={CHART.height - CHART.bottom}
          stroke="#475569"
        />
        <text
          x={CHART.left}
          y={CHART.height - 7}
          fill="#64748b"
          fontSize="8"
        >
          0
        </text>
        <text
          x={CHART.width - CHART.right}
          y={CHART.height - 7}
          textAnchor="end"
          fill="#64748b"
          fontSize="8"
        >
          {maxTime.toPrecision(3)}
        </text>
        {polylines.map(
          (series) =>
            enabled[series.key] &&
            series.points.length > 0 && (
              <g key={series.key}>
                <polyline
                  points={series.points.map(({ x, y }) => `${x},${y}`).join(' ')}
                  fill="none"
                  stroke={series.color}
                  strokeWidth="1.5"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                />
                {series.points.map((point, index) => (
                  <circle
                    key={`${point.time}-${index}`}
                    cx={point.x}
                    cy={point.y}
                    r="3"
                    fill={series.color}
                    stroke="#0c0f13"
                    strokeWidth="1"
                    onMouseEnter={() =>
                      setHovered({
                        label: series.label,
                        time: point.time,
                        value: point.value,
                      })
                    }
                  />
                ))}
              </g>
            ),
        )}
      </svg>
    </div>
  );
}
