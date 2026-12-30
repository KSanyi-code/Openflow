import { useMemo, useState, type MouseEvent } from 'react';

export interface ResidualPoint {
  time: number;
  residuals: Record<string, number>;
}

const SERIES_COLORS: Record<string, string> = {
  Ux: '#38bdf8',
  Uy: '#a78bfa',
  Uz: '#34d399',
  p: '#fbbf24',
  p_rgh: '#fbbf24',
  k: '#fb7185',
  omega: '#2dd4bf',
  e: '#c084fc',
  h: '#c084fc',
};

const DEFAULT_SERIES = ['Ux', 'Uy', 'Uz', 'p', 'k', 'omega', 'e', 'h'];
const WIDTH = 760;
const HEIGHT = 278;
const PLOT = { left: 56, right: 744, top: 16, bottom: 232 };
const MIN_RESIDUAL = 1e-6;

function downsampleEvenly(points: ResidualPoint[]): ResidualPoint[] {
  if (points.length <= 2_000) return points;
  const firstTime = points[0].time;
  const lastTime = points[points.length - 1].time;
  if (lastTime <= firstTime) return [points[0], points[points.length - 1]];

  const sampled: ResidualPoint[] = [];
  let index = 0;
  for (let sample = 0; sample < 2_000; sample += 1) {
    const targetTime =
      firstTime + ((lastTime - firstTime) * sample) / 1_999;
    while (
      index < points.length - 1 &&
      Math.abs(points[index + 1].time - targetTime) <=
        Math.abs(points[index].time - targetTime)
    ) {
      index += 1;
    }
    if (sampled[sampled.length - 1] !== points[index]) {
      sampled.push(points[index]);
    }
  }
  return sampled;
}

export function ResidualChart({
  points,
  xAxisLabel,
}: {
  points: ResidualPoint[];
  xAxisLabel: string;
}) {
  const [visibleSeries, setVisibleSeries] = useState<Set<string>>(
    () => new Set(DEFAULT_SERIES),
  );
  const [hoveredPoint, setHoveredPoint] = useState<ResidualPoint | null>(null);
  const plottedPoints = useMemo(() => downsampleEvenly(points), [points]);
  const series = useMemo(
    () =>
      DEFAULT_SERIES.filter((name) =>
        points.some((point) => point.residuals[name] !== undefined),
      ),
    [points],
  );
  const maxTime = Math.max(points[points.length - 1]?.time ?? 0, 1e-12);

  function pointX(time: number): number {
    return PLOT.left + (Math.max(0, time) / maxTime) * (PLOT.right - PLOT.left);
  }

  function pointY(value: number): number {
    const clamped = Math.min(1, Math.max(MIN_RESIDUAL, value));
    const fraction = -Math.log10(clamped) / 6;
    return PLOT.top + fraction * (PLOT.bottom - PLOT.top);
  }

  function toggleSeries(name: string) {
    setVisibleSeries((current) => {
      const next = new Set(current);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  }

  function updateHover(event: MouseEvent<SVGSVGElement>) {
    if (!points.length) return;
    const bounds = event.currentTarget.getBoundingClientRect();
    const svgX = ((event.clientX - bounds.left) / bounds.width) * WIDTH;
    const time = Math.max(
      0,
      Math.min(maxTime, ((svgX - PLOT.left) / (PLOT.right - PLOT.left)) * maxTime),
    );
    let nearest = points[0];
    for (const point of points) {
      if (Math.abs(point.time - time) < Math.abs(nearest.time - time)) {
        nearest = point;
      }
    }
    setHoveredPoint(nearest);
  }

  return (
    <div className="rounded border border-[#292f37] bg-[#11161b] p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[10px] font-medium uppercase tracking-wider text-slate-400">
          Live residual convergence
        </h3>
        <span className="mono text-[9px] text-slate-600">
          {points.length.toLocaleString()} samples
        </span>
      </div>
      <div className="mt-2 flex flex-wrap gap-1">
        {series.map((name) => (
          <button
            type="button"
            key={name}
            aria-pressed={visibleSeries.has(name)}
            onClick={() => toggleSeries(name)}
            className={`flex h-6 items-center gap-1.5 rounded border px-1.5 mono text-[9px] ${
              visibleSeries.has(name)
                ? 'border-[#39424d] bg-[#171d24] text-slate-300'
                : 'border-[#252b32] bg-[#0d1014] text-slate-600'
            }`}
          >
            <span
              className="h-1.5 w-1.5 rounded-full"
              style={{
                backgroundColor: visibleSeries.has(name)
                  ? SERIES_COLORS[name]
                  : '#475569',
              }}
            />
            {name}
          </button>
        ))}
      </div>
      <div className="relative mt-2">
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          role="img"
          aria-label="Logarithmic solver residuals over simulation time"
          className="block h-auto w-full"
          onMouseMove={updateHover}
          onMouseLeave={() => setHoveredPoint(null)}
        >
          {[0, 1, 2, 3, 4, 5, 6].map((exponent) => {
            const y = PLOT.top + (exponent / 6) * (PLOT.bottom - PLOT.top);
            return (
              <g key={exponent}>
                <line
                  x1={PLOT.left}
                  x2={PLOT.right}
                  y1={y}
                  y2={y}
                  stroke="#28303a"
                  strokeWidth="1"
                />
                <text
                  x={PLOT.left - 8}
                  y={y + 3}
                  textAnchor="end"
                  fill="#64748b"
                  fontSize="9"
                  fontFamily="monospace"
                >
                  {exponent === 0 ? '1e0' : `1e-${exponent}`}
                </text>
              </g>
            );
          })}
          <line
            x1={PLOT.left}
            x2={PLOT.left}
            y1={PLOT.top}
            y2={PLOT.bottom}
            stroke="#475569"
          />
          <line
            x1={PLOT.left}
            x2={PLOT.right}
            y1={PLOT.bottom}
            y2={PLOT.bottom}
            stroke="#475569"
          />
          <text
            x={PLOT.left}
            y={HEIGHT - 14}
            fill="#64748b"
            fontSize="9"
            fontFamily="monospace"
          >
            0
          </text>
          <text
            x={PLOT.right}
            y={HEIGHT - 14}
            textAnchor="end"
            fill="#64748b"
            fontSize="9"
            fontFamily="monospace"
          >
            {maxTime.toPrecision(4)}
          </text>
          <text
            x={(PLOT.left + PLOT.right) / 2}
            y={HEIGHT - 2}
            textAnchor="middle"
            fill="#64748b"
            fontSize="9"
            fontFamily="monospace"
          >
            {xAxisLabel}
          </text>
          {series
            .filter((name) => visibleSeries.has(name))
            .map((name) => {
              const pointsForSeries = plottedPoints
                .filter((point) => point.residuals[name] !== undefined)
                .map(
                  (point) =>
                    `${pointX(point.time).toFixed(2)},${pointY(point.residuals[name]).toFixed(2)}`,
                )
                .join(' ');
              return pointsForSeries ? (
                <polyline
                  key={name}
                  points={pointsForSeries}
                  fill="none"
                  stroke={SERIES_COLORS[name]}
                  strokeWidth="1.6"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  vectorEffect="non-scaling-stroke"
                  opacity="0.9"
                />
              ) : null;
            })}
          {hoveredPoint && (
            <line
              x1={pointX(hoveredPoint.time)}
              x2={pointX(hoveredPoint.time)}
              y1={PLOT.top}
              y2={PLOT.bottom}
              stroke="#94a3b8"
              strokeDasharray="3 4"
              opacity="0.5"
            />
          )}
        </svg>
        {hoveredPoint && (
          <div className="pointer-events-none absolute right-2 top-2 rounded border border-[#39424d] bg-[#0b0e12]/95 px-2 py-1.5">
            <div className="mono text-[9px] text-slate-400">
              t = {hoveredPoint.time.toPrecision(5)}
            </div>
            <div className="mt-1 grid grid-cols-2 gap-x-3 gap-y-0.5">
              {series
                .filter(
                  (name) =>
                    visibleSeries.has(name) &&
                    hoveredPoint.residuals[name] !== undefined,
                )
                .map((name) => (
                  <span key={name} className="mono text-[9px]">
                    <span style={{ color: SERIES_COLORS[name] }}>{name}</span>{' '}
                    <span className="text-slate-300">
                      {hoveredPoint.residuals[name].toExponential(2)}
                    </span>
                  </span>
                ))}
            </div>
          </div>
        )}
      </div>
      {!points.length && (
        <div className="mono -mt-2 pb-2 text-center text-[9px] text-slate-600">
          Waiting for solver residuals
        </div>
      )}
    </div>
  );
}
