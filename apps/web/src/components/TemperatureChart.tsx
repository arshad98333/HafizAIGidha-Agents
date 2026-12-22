import { useMemo, useState } from "react";
import type { Reading } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/**
 * Logger readings against the product's allowed range. Time always runs left to right,
 * also in Arabic (a time axis is not text), and gaps in the log stay visible as gaps.
 */
/** Logger timestamps carry no zone: read and show them exactly as written (as UTC wall time). */
const asWallTime = (at: string) => Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(at) ? at : `${at}Z`);
const wall = (ms: number, opts: Intl.DateTimeFormatOptions, locale = "en-GB") =>
  new Intl.DateTimeFormat(locale, { ...opts, timeZone: "UTC" }).format(ms);

export function TemperatureChart({ readings, min, max }: { readings: Reading[]; min: number; max: number }) {
  const { t, lang, formatNumber } = useI18n();
  const [hover, setHover] = useState<number | null>(null);
  const W = 720;
  const H = 220;
  const pad = { l: 40, r: 12, t: 12, b: 28 };

  const model = useMemo(() => {
    const pts = readings.map((r) => ({ t: asWallTime(r.at), v: r.temp_c }));
    const values = pts.map((p) => p.v).filter((v): v is number => v !== null);
    const lo = Math.floor(Math.min(min, ...values) - 1);
    const hi = Math.ceil(Math.max(max, ...values) + 1);
    const t0 = pts[0]?.t ?? 0;
    const t1 = pts[pts.length - 1]?.t ?? 1;
    const x = (time: number) => pad.l + ((time - t0) / Math.max(1, t1 - t0)) * (W - pad.l - pad.r);
    const y = (v: number) => pad.t + (1 - (v - lo) / Math.max(1, hi - lo)) * (H - pad.t - pad.b);
    const segments: string[] = [];
    let current = "";
    for (const p of pts) {
      if (p.v === null) {
        if (current) segments.push(current);
        current = "";
        continue;
      }
      current += `${current ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`;
    }
    if (current) segments.push(current);
    const step = Math.max(1, Math.round((hi - lo) / 4));
    const ticks: number[] = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(v);
    // whole hours, at most six labels
    const hour = 3_600_000;
    const span = Math.max(hour, t1 - t0);
    const stepH = [1, 2, 3, 4, 6, 12, 24].find((h) => span / (h * hour) <= 6) ?? 24;
    const timeTicks: number[] = [];
    for (let x = Math.ceil(t0 / (stepH * hour)) * stepH * hour; x <= t1; x += stepH * hour) timeTicks.push(x);
    return { pts, x, y, segments, ticks, timeTicks, lo, hi };
  }, [readings, min, max]);

  const out = (v: number | null) => v !== null && (v < min || v > max);
  const h = hover !== null ? model.pts[hover] : null;

  return (
    <figure className="m-0">
      <figcaption className="mb-2 flex flex-wrap items-baseline justify-between gap-2 text-[13px] text-muted-foreground">
        <span>{t.allowedRange(min, max)}</span>
        <span>{t.readings(readings.length)}</span>
      </figcaption>
      <div className="relative" dir="ltr">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="block h-auto w-full touch-pan-y select-none"
          role="img"
          aria-label={`${t.temperatureLog}. ${t.allowedRange(min, max)}.`}
          onPointerMove={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const px = ((e.clientX - rect.left) / rect.width) * W;
            let best = 0;
            let bestD = Infinity;
            model.pts.forEach((p, i) => {
              const d = Math.abs(model.x(p.t) - px);
              if (d < bestD) {
                bestD = d;
                best = i;
              }
            });
            setHover(best);
          }}
          onPointerLeave={() => setHover(null)}
        >
          <rect x={pad.l} y={model.y(max)} width={W - pad.l - pad.r} height={model.y(min) - model.y(max)} fill="var(--chart-band)" />
          {model.ticks.map((v) => (
            <g key={v}>
              <line x1={pad.l} x2={W - pad.r} y1={model.y(v)} y2={model.y(v)} stroke="var(--border)" strokeWidth={1} />
              <text x={pad.l - 8} y={model.y(v)} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--subtle-foreground)">
                {v}°
              </text>
            </g>
          ))}
          {[min, max].map((v) => (
            <line key={`b${v}`} x1={pad.l} x2={W - pad.r} y1={model.y(v)} y2={model.y(v)} stroke="var(--primary)" strokeWidth={1} strokeDasharray="4 4" opacity={0.6} />
          ))}
          {model.timeTicks.map((time, i) => (
            <text
              key={i}
              x={model.x(time)}
              y={H - 8}
              textAnchor={model.x(time) < pad.l + 20 ? "start" : model.x(time) > W - pad.r - 20 ? "end" : "middle"}
              fontSize={11}
              fill="var(--subtle-foreground)"
            >
              {wall(time, { hour: "2-digit", minute: "2-digit" })}
            </text>
          ))}
          {model.segments.map((d, i) => (
            <path key={i} d={d} fill="none" stroke="var(--foreground)" strokeWidth={1.5} strokeLinejoin="round" />
          ))}
          {model.pts.map((p, i) =>
            out(p.v) ? <circle key={i} cx={model.x(p.t)} cy={model.y(p.v as number)} r={2.5} fill="var(--danger)" /> : null,
          )}
          {h && h.v !== null && (
            <g>
              <line x1={model.x(h.t)} x2={model.x(h.t)} y1={pad.t} y2={H - pad.b} stroke="var(--border-strong)" />
              <circle cx={model.x(h.t)} cy={model.y(h.v)} r={4} fill="var(--panel)" stroke={out(h.v) ? "var(--danger)" : "var(--foreground)"} strokeWidth={1.5} />
            </g>
          )}
        </svg>
        {h && (
          <div
            className="pointer-events-none absolute top-1 rounded-md border border-border bg-panel px-2 py-1 text-xs shadow-popover"
            style={{ left: `${(model.x(h.t) / W) * 100}%`, transform: `translateX(${model.x(h.t) > W * 0.7 ? "-105%" : "8px"})` }}
          >
            <div className="font-medium text-foreground">{h.v === null ? "-" : `${formatNumber(h.v, 1)} °C`}</div>
            <div className="text-subtle-foreground">
              {wall(h.t, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }, lang === "ar" ? "ar-AE-u-nu-latn" : "en-GB")}
            </div>
          </div>
        )}
      </div>
    </figure>
  );
}
