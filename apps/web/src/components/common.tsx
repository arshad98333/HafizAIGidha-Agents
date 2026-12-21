import { AlertTriangle, Check, CircleAlert, Copy, Info } from "lucide-react";
import { type ReactNode, useState } from "react";
import type { AnswerOutcome, Checkpoint, ShipmentOutcome } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { cn, initials } from "@/lib/utils";
import { Badge, type Tone } from "./ui/badge";
import { Button } from "./ui/button";

/** One clear title per screen, actions on the end side. */
export function PageHeader({ title, meta, actions }: { title: ReactNode; meta?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex min-h-14 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-border bg-panel px-6 py-3">
      <div className="flex min-w-0 items-center gap-3">
        <h1 className="truncate text-lg font-semibold tracking-[-0.01em] text-foreground">{title}</h1>
        {meta}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </header>
  );
}

/** A framed group: used for genuinely separate scopes, never to wrap single fields. */
export function Panel({
  title,
  actions,
  children,
  className,
  bodyClassName,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  bodyClassName?: string;
}) {
  return (
    <section className={cn("rounded-lg border border-border bg-panel", className)}>
      {title && (
        <div className="flex min-h-11 items-center justify-between gap-3 border-b border-border px-5 py-2.5">
          <h2 className="text-sm font-semibold text-foreground">{title}</h2>
          {actions}
        </div>
      )}
      <div className={cn("p-5", bodyClassName)}>{children}</div>
    </section>
  );
}

const noticeTone = {
  info: { cls: "border-border bg-sunken text-muted-foreground", Icon: Info },
  warning: { cls: "border-warning-border bg-warning-soft text-warning", Icon: AlertTriangle },
  danger: { cls: "border-danger-border bg-danger-soft text-danger", Icon: CircleAlert },
} as const;

export function Notice({
  tone = "info",
  children,
  className,
}: {
  tone?: keyof typeof noticeTone;
  children: ReactNode;
  className?: string;
}) {
  const { cls, Icon } = noticeTone[tone];
  return (
    <div className={cn("flex items-start gap-2.5 rounded-md border px-3 py-2.5 text-[13px] leading-5", cls, className)} role={tone === "danger" ? "alert" : undefined}>
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="min-w-0 text-foreground/90">{children}</div>
    </div>
  );
}

export function EmptyState({ title, body, action }: { title: ReactNode; body?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-start gap-1.5 px-5 py-10">
      <p className="text-sm font-medium text-foreground">{title}</p>
      {body && <p className="max-w-prose text-[13px] text-muted-foreground">{body}</p>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useI18n();
  const e = error as { message?: string; correlationId?: string };
  return (
    <div className="flex flex-col items-start gap-1.5 px-5 py-10">
      <p className="text-sm font-medium text-foreground">{t.errorTitle}</p>
      <p className="text-[13px] text-muted-foreground">{e?.message}</p>
      {e?.correlationId && <p className="ltr-island font-mono text-xs text-subtle-foreground">{t.errorRef(e.correlationId)}</p>}
      {onRetry && (
        <Button size="sm" className="mt-3" onClick={onRetry}>
          {t.retry}
        </Button>
      )}
    </div>
  );
}

/** Loading rows keep the final layout's height so nothing jumps when data arrives. */
export function SkeletonRows({ rows = 4, className }: { rows?: number; className?: string }) {
  const { t } = useI18n();
  return (
    <div className={cn("flex flex-col", className)} aria-busy="true" aria-label={t.loading}>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex h-12 items-center gap-4 border-b border-border px-5 last:border-b-0">
          <div className="h-3 w-24 animate-pulse rounded bg-neutral-soft" />
          <div className="h-3 flex-1 animate-pulse rounded bg-neutral-soft" />
          <div className="h-3 w-16 animate-pulse rounded bg-neutral-soft" />
        </div>
      ))}
    </div>
  );
}

const answerTone: Record<AnswerOutcome, Tone> = {
  answered: "success",
  needs_review: "warning",
  refused: "neutral",
  failed: "danger",
};
const shipmentTone: Record<ShipmentOutcome, Tone> = {
  accept: "success",
  hold: "warning",
  reject: "danger",
  insufficient_data: "neutral",
};

export function AnswerOutcomeBadge({ outcome }: { outcome: AnswerOutcome }) {
  const { t } = useI18n();
  return <Badge tone={answerTone[outcome] ?? "neutral"}>{t[outcome] ?? outcome}</Badge>;
}

export function OutcomeBadge({ outcome }: { outcome: ShipmentOutcome | null | undefined }) {
  const { t } = useI18n();
  if (!outcome) return <span className="text-subtle-foreground">–</span>;
  return <Badge tone={shipmentTone[outcome] ?? "neutral"}>{t[outcome] ?? outcome}</Badge>;
}

export function CheckpointBadge({ checkpoint }: { checkpoint: Checkpoint }) {
  const { t } = useI18n();
  return (
    <Badge tone="primary">
      <span className="ltr-island font-mono">{checkpoint}</span>
      <span>{t[checkpoint]}</span>
    </Badge>
  );
}

export function Avatar({ name, email, picture, size = 28 }: { name?: string; email: string; picture?: string; size?: number }) {
  const [broken, setBroken] = useState(false);
  const style = { width: size, height: size };
  if (picture && !broken)
    return (
      <img
        src={picture}
        alt=""
        style={style}
        referrerPolicy="no-referrer"
        onError={() => setBroken(true)}
        className="shrink-0 rounded-full border border-border object-cover"
      />
    );
  return (
    <span
      style={style}
      aria-hidden
      className="inline-flex shrink-0 items-center justify-center rounded-full border border-border bg-primary-soft text-[11px] font-semibold text-primary-soft-foreground"
    >
      {initials(name || email)}
    </span>
  );
}

export function CopyButton({ value, label }: { value: string; label: string }) {
  const { t } = useI18n();
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(value);
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        } catch {
          /* clipboard blocked; nothing to do */
        }
      }}
      className="inline-flex h-6 items-center gap-1 rounded px-1.5 text-xs text-subtle-foreground transition-colors hover:bg-neutral-soft hover:text-foreground"
      aria-label={label}
      title={label}
    >
      {done ? <Check className="size-3.5" aria-hidden /> : <Copy className="size-3.5" aria-hidden />}
      <span className="ltr-island font-mono">{done ? t.copied : value.slice(0, 8)}</span>
    </button>
  );
}

/** Label/value pairs aligned in a grid (instead of a metric-card row). */
export function DefinitionList({ items, className }: { items: { label: ReactNode; value: ReactNode }[]; className?: string }) {
  return (
    <dl className={cn("grid grid-cols-[minmax(8rem,max-content)_1fr] gap-x-6 gap-y-2.5 text-sm", className)}>
      {items.map((it, i) => (
        <div key={i} className="contents">
          <dt className="text-muted-foreground">{it.label}</dt>
          <dd className="min-w-0 text-foreground">{it.value}</dd>
        </div>
      ))}
    </dl>
  );
}
