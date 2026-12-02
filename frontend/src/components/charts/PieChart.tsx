import React, { useState } from 'react';

export interface PieSlice {
  label: string;
  value: number;
  color: string;
}

interface PieChartProps {
  slices: PieSlice[];
  centerLabel?: string;
  emptyMessage?: string;
}

export const PieChart: React.FC<PieChartProps> = ({
  slices,
  centerLabel = 'Total',
  emptyMessage = 'No data to display',
}) => {
  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const nonZeroSlices = slices.filter((s) => s.value > 0);
  const total = nonZeroSlices.reduce((sum, s) => sum + s.value, 0);

  if (total === 0) {
    return <div className="empty-state py-4">{emptyMessage}</div>;
  }

  const size = 180;
  const center = size / 2;
  const radius = 64;
  const strokeWidth = 28;
  const circumference = 2 * Math.PI * radius;

  let cumulativePercent = 0;

  return (
    <div className="pie-chart-layout">
      <div className="pie-svg-wrap">
        <svg viewBox={`0 0 ${size} ${size}`} className="pie-svg" role="img" aria-label={centerLabel}>
          <circle
            cx={center}
            cy={center}
            r={radius}
            fill="transparent"
            stroke="var(--bg-rail)"
            strokeWidth={strokeWidth}
          />
          {nonZeroSlices.map((slice, idx) => {
            const pct = slice.value / total;
            const dashLength = pct * circumference;
            const dashOffset = -cumulativePercent * circumference;
            cumulativePercent += pct;
            const isHovered = hoveredIdx === idx;

            return (
              <circle
                key={slice.label}
                cx={center}
                cy={center}
                r={radius}
                fill="transparent"
                stroke={slice.color}
                strokeWidth={isHovered ? strokeWidth + 5 : strokeWidth}
                strokeDasharray={`${dashLength} ${circumference}`}
                strokeDashoffset={dashOffset}
                transform={`rotate(-90 ${center} ${center})`}
                style={{
                  transition: 'stroke-width 0.15s ease, opacity 0.15s ease',
                  opacity: hoveredIdx !== null && !isHovered ? 0.55 : 1,
                  cursor: 'pointer',
                }}
                onMouseEnter={() => setHoveredIdx(idx)}
                onMouseLeave={() => setHoveredIdx(null)}
              >
                <title>{`${slice.label}: ${slice.value} (${(pct * 100).toFixed(1)}%)`}</title>
              </circle>
            );
          })}
          <text
            x={center}
            y={center - 4}
            textAnchor="middle"
            fontSize="20"
            fontWeight="800"
            fill="var(--text-primary)"
          >
            {hoveredIdx !== null ? nonZeroSlices[hoveredIdx].value : total}
          </text>
          <text
            x={center}
            y={center + 14}
            textAnchor="middle"
            fontSize="10"
            fontWeight="600"
            fill="var(--text-muted)"
          >
            {hoveredIdx !== null ? nonZeroSlices[hoveredIdx].label.slice(0, 14) : centerLabel}
          </text>
        </svg>
      </div>

      <div className="pie-legend-list">
        {nonZeroSlices.map((slice, idx) => {
          const pct = ((slice.value / total) * 100).toFixed(1);
          const isHovered = hoveredIdx === idx;
          return (
            <div
              key={slice.label}
              className={`pie-legend-row ${isHovered ? 'active' : ''}`}
              onMouseEnter={() => setHoveredIdx(idx)}
              onMouseLeave={() => setHoveredIdx(null)}
            >
              <span className="pie-legend-left">
                <span className="pie-legend-swatch" style={{ backgroundColor: slice.color }} />
                <span className="pie-legend-name">{slice.label}</span>
              </span>
              <span className="pie-legend-metrics font-mono">
                <strong>{slice.value}</strong>
                <span className="text-muted ml-1">({pct}%)</span>
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
};
