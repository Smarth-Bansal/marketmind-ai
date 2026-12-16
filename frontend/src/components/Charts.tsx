"use client";

import React from "react";
import type { EquityPoint, EventStudyPoint } from "@/lib/api";

export function CarCurveChart({ curve }: { curve: EventStudyPoint[] }) {
  const valid = curve.filter((p) => p.mean_car !== null);
  if (valid.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center rounded-lg border border-slate-800 bg-slate-950/60 text-xs text-slate-400">
        No valid CAR observations available for the selected cohort.
      </div>
    );
  }

  const W = 640;
  const H = 220;
  const PAD = { top: 20, right: 20, bottom: 30, left: 54 };
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;

  const taus = valid.map((p) => p.tau);
  const minT = Math.min(...taus);
  const maxT = Math.max(...taus);
  const vals = valid.map((p) => (p.mean_car ?? 0) * 100);
  const rawMin = Math.min(0, ...vals);
  const rawMax = Math.max(0, ...vals);
  const padY = Math.max((rawMax - rawMin) * 0.15, 0.5);
  const minY = rawMin - padY;
  const maxY = rawMax + padY;

  const xOf = (t: number) => PAD.left + ((t - minT) / Math.max(maxT - minT, 1)) * innerW;
  const yOf = (y: number) => PAD.top + (1 - (y - minY) / Math.max(maxY - minY, 1e-6)) * innerH;

  const linePath = valid
    .map((p, idx) => `${idx === 0 ? "M" : "L"}${xOf(p.tau).toFixed(1)},${yOf((p.mean_car ?? 0) * 100).toFixed(1)}`)
    .join(" ");

  const zeroY = yOf(0);
  const d0X = xOf(0);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-56 rounded-lg border border-slate-800 bg-slate-950/70">
      {/* Zero return reference */}
      <line x1={PAD.left} x2={W - PAD.right} y1={zeroY} y2={zeroY} stroke="#334155" strokeDasharray="4 4" />
      {/* Event day tau=0 vertical marker */}
      {minT <= 0 && maxT >= 0 && (
        <>
          <line x1={d0X} x2={d0X} y1={PAD.top} y2={H - PAD.bottom} stroke="#f59e0b" strokeDasharray="3 3" strokeOpacity={0.7} />
          <text x={d0X + 4} y={PAD.top + 10} fontSize="10" fill="#fbbf24">
            D0
          </text>
        </>
      )}
      <path d={linePath} fill="none" stroke="#10b981" strokeWidth="2.5" />
      {valid.map((p) => (
        <circle
          key={p.tau}
          cx={xOf(p.tau)}
          cy={yOf((p.mean_car ?? 0) * 100)}
          r="3.2"
          fill={p.tau === 0 ? "#fbbf24" : "#10b981"}
        />
      ))}
      <text x={8} y={yOf(maxY) + 10} fontSize="10" fill="#94a3b8">
        {maxY.toFixed(1)}%
      </text>
      <text x={8} y={zeroY + 3} fontSize="10" fill="#94a3b8">
        0.0%
      </text>
      <text x={8} y={yOf(minY)} fontSize="10" fill="#94a3b8">
        {minY.toFixed(1)}%
      </text>
      <text x={PAD.left} y={H - 8} fontSize="10" fill="#94a3b8">
        tau={minT}
      </text>
      <text x={W - PAD.right - 36} y={H - 8} fontSize="10" fill="#94a3b8">
        tau=+{maxT}
      </text>
    </svg>
  );
}

export function EquityCurveChart({
  curve,
  splitDate,
}: {
  curve: EquityPoint[];
  splitDate: string | null;
}) {
  if (curve.length < 2) {
    return (
      <div className="flex h-56 items-center justify-center rounded-lg border border-slate-800 bg-slate-950/60 text-xs text-slate-400">
        Insufficient equity curve history to chart.
      </div>
    );
  }

  const W = 720;
  const H = 240;
  const PAD = { top: 20, right: 20, bottom: 30, left: 64 };
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;

  const allVals = curve.flatMap((p) => [p.strategy_equity, p.benchmark_equity]);
  const minVal = Math.min(...allVals);
  const maxVal = Math.max(...allVals);
  const pad = Math.max((maxVal - minVal) * 0.1, 1000);
  const lo = minVal - pad;
  const hi = maxVal + pad;

  const xOf = (idx: number) => PAD.left + (idx / (curve.length - 1)) * innerW;
  const yOf = (val: number) => PAD.top + (1 - (val - lo) / Math.max(hi - lo, 1)) * innerH;

  const stratPath = curve
    .map((p, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(p.strategy_equity).toFixed(1)}`)
    .join(" ");
  const benchPath = curve
    .map((p, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(p.benchmark_equity).toFixed(1)}`)
    .join(" ");

  const splitIdx = splitDate ? curve.findIndex((p) => p.date >= splitDate) : -1;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-60 rounded-lg border border-slate-800 bg-slate-950/70">
      {splitIdx > 0 && (
        <>
          <rect
            x={xOf(splitIdx)}
            y={PAD.top}
            width={W - PAD.right - xOf(splitIdx)}
            height={innerH}
            fill="#1e293b"
            fillOpacity={0.45}
          />
          <line x1={xOf(splitIdx)} x2={xOf(splitIdx)} y1={PAD.top} y2={H - PAD.bottom} stroke="#38bdf8" strokeDasharray="4 3" />
          <text x={xOf(splitIdx) + 5} y={PAD.top + 12} fontSize="10" fill="#38bdf8">
            OOS Split ({splitDate})
          </text>
        </>
      )}
      <path d={benchPath} fill="none" stroke="#64748b" strokeWidth="1.8" strokeDasharray="4 2" />
      <path d={stratPath} fill="none" stroke="#10b981" strokeWidth="2.4" />
      <text x={8} y={PAD.top + 8} fontSize="10" fill="#94a3b8">
        ₹{(hi / 1e5).toFixed(2)}L
      </text>
      <text x={8} y={H - PAD.bottom} fontSize="10" fill="#94a3b8">
        ₹{(lo / 1e5).toFixed(2)}L
      </text>
      <text x={PAD.left} y={H - 8} fontSize="10" fill="#94a3b8">
        {curve[0].date}
      </text>
      <text x={W - PAD.right - 68} y={H - 8} fontSize="10" fill="#94a3b8">
        {curve[curve.length - 1].date}
      </text>
      <g transform={`translate(${PAD.left + 8}, ${H - PAD.bottom - 14})`}>
        <line x1="0" x2="14" y1="0" y2="0" stroke="#10b981" strokeWidth="2.5" />
        <text x="18" y="3" fontSize="10" fill="#cbd5e1">Strategy (Net)</text>
        <line x1="100" x2="114" y1="0" y2="0" stroke="#64748b" strokeWidth="1.8" strokeDasharray="4 2" />
        <text x="118" y="3" fontSize="10" fill="#94a3b8">Nifty 50</text>
      </g>
    </svg>
  );
}
