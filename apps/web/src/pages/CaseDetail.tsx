import { ArrowLeft } from "lucide-react";
import { type ReactNode, useEffect, useId, useState } from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { RadioGroup } from "@/components/ui/choice";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Select } from "@/components/ui/select";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { CheckpointBadge, DefinitionList, ErrorState, Notice, OutcomeBadge, PageHeader, Panel, SkeletonRows } from "@/components/common";
import {
  api,
  type ApiError,
  type Assessment,
  type CaseView,
  type Checkpoint,
  type EvidenceFile,
  type HumanAction,
  type Memo,
  type Pending,
  type ShipmentOutcome,
} from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { shortId } from "@/lib/utils";
import { EvidenceEditor } from "./Cases";

const OUTCOMES: ShipmentOutcome[] = ["accept", "hold", "reject", "insufficient_data"];
const NEEDS: Record<Checkpoint, string> = { H1: "case:own", H2: "case:own", H3: "case:approve", H4: "case:signoff" };

function Key({ children }: { children: ReactNode }) {
  return <code className="ltr-island rounded-[4px] border border-border bg-sunken px-1 py-px font-mono text-[11.5px] text-muted-foreground">{children}</code>;
}

function AssessmentPanel({ a }: { a: Assessment }) {
  const { t, formatNumber } = useI18n();
  return (
    <Panel title={t.assessment} actions={<span className="text-xs text-muted-foreground">{t.rulesEngine}</span>} bodyClassName="p-0">
      <div className="p-5">
        <DefinitionList
          items={[
            { label: t.outcome, value: <OutcomeBadge outcome={a.outcome} /> },
            ...(a.peak_c !== null ? [{ label: t.peakTemp, value: <span className="ltr-island">{formatNumber(a.peak_c, 1)} °C</span> }] : []),
            ...(a.minutes_out_of_range !== null ? [{ label: t.minutesOut, value: t.minutes(a.minutes_out_of_range) }] : []),
            ...(a.shelf_life_fraction !== null
              ? [{ label: t.shelfLife, value: <span className="ltr-island">{formatNumber(a.shelf_life_fraction * 100)}%</span> }]
              : []),
            { label: t.evidenceHash, value: <Key>{a.evidence_hash}</Key> },
            { label: t.engineVersion, value: <Key>{a.engine_version}</Key> },
          ]}
        />
        {!a.thresholds_signed_off && (
          <Notice tone="warning" className="mt-4">
            {t.thresholdsPending}
          </Notice>
        )}
      </div>
      <div className="border-t border-border">
        <h3 className="px-5 pt-4 pb-2 text-xs font-medium text-muted-foreground">{t.findings}</h3>
        {a.findings.length === 0 ? (
          <p className="px-5 pb-4 text-[13px] text-muted-foreground">{t.findingsNone}</p>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>{t.rule}</Th>
                <Th>{t.outcome}</Th>
                <Th className="w-full">{t.detail}</Th>
              </tr>
            </thead>
            <tbody>
              {a.findings.map((f, i) => (
                <Tr key={i}>
                  <Td className="whitespace-nowrap">
                    <Key>{f.rule_id}</Key>
                  </Td>
                  <Td>
                    <OutcomeBadge outcome={f.outcome} />
                  </Td>
                  <Td dir="auto" className="py-3 text-[13px] text-foreground">
                    {f.detail}
                  </Td>
                </Tr>
              ))}
            </tbody>
          </Table>
        )}
      </div>
    </Panel>
  );
}

function MemoPanel({ memo }: { memo: Memo }) {
  const { t, lang } = useI18n();
  const [both, setBoth] = useState(false);
  const primary = lang === "ar" ? "ar" : "en";
  const other = primary === "ar" ? "en" : "ar";
  const block = (l: "en" | "ar") => (
    <div lang={l} dir={l === "ar" ? "rtl" : "ltr"} className="flex flex-col gap-3">
      <p className="text-sm leading-6 font-medium text-foreground">{l === "ar" ? memo.summary_ar : memo.summary_en}</p>
      <ol className="flex list-decimal flex-col gap-2 ps-5 text-sm leading-6 text-foreground marker:text-subtle-foreground">
        {memo.points.map((p, i) => (
          <li key={i}>
            {l === "ar" ? p.text_ar : p.text_en}{" "}
            <span className="inline-flex flex-wrap gap-1 align-middle">
              {p.citations.map((c) => (
                <Key key={c}>{c}</Key>
              ))}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
  return (
    <Panel
      title={t.memo}
      actions={
        <Button variant="ghost" size="sm" onClick={() => setBoth((v) => !v)} aria-expanded={both}>
          {both ? t.memoHide : t.memoOther}
        </Button>
      }
    >
      {block(primary)}
      {both && <div className="mt-5 border-t border-border pt-5">{block(other)}</div>}
    </Panel>
  );
}

function Timeline({ actions }: { actions: HumanAction[] }) {
  const { t, formatDate } = useI18n();
  const label = (a: HumanAction) =>
    ({
      confirm: a.checkpoint === "H4" ? t.h4Confirm : t.h1Confirm,
      approve: t.h3Approve,
      return: t.h3Return,
      override: t.h3Override,
      change: t.h4Change,
      send_back: t.h4SendBack,
      add_evidence: t.h2Add,
      continue: t.h2Skip,
    })[a.action] ?? a.action;
  return (
    <Panel title={t.timeline} bodyClassName="p-0">
      {actions.length === 0 ? (
        <p className="px-5 py-4 text-[13px] text-muted-foreground">{t.timelineEmpty}</p>
      ) : (
        <ol>
          {actions.map((a, i) => (
            <li key={i} className="flex flex-col gap-1 border-b border-border px-5 py-3 last:border-b-0">
              <div className="flex flex-wrap items-center gap-2">
                <CheckpointBadge checkpoint={a.checkpoint} />
                <span className="text-[13px] font-medium text-foreground">{label(a)}</span>
                {a.new_outcome && <OutcomeBadge outcome={a.new_outcome} />}
              </div>
              <div className="flex flex-wrap gap-x-2 text-xs text-muted-foreground">
                <span className="ltr-island">{a.by}</span>
                <span>{formatDate(a.at)}</span>
              </div>
              {a.reason && (
                <p dir="auto" className="text-[13px] text-foreground">
                  {a.reason}
                </p>
              )}
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}

function H1Form({ pending, onSubmit, busy }: { pending: Pending; onSubmit: (p: Record<string, unknown>) => void; busy: boolean }) {
  const { t } = useI18n();
  const flagged = new Set([
    ...(pending.low_confidence ?? []).map((k) => k.split(":").pop() as string),
    ...(pending.conflicts ?? []).map((c) => c.split(":")[0]),
  ]);
  const facts = Object.entries(pending.facts ?? {}).filter(([k]) => !k.startsWith("_"));
  const [edits, setEdits] = useState<Record<string, string>>({});
  const show = (v: unknown) => (typeof v === "string" || typeof v === "number" ? String(v) : JSON.stringify(v));
  return (
    <div className="flex flex-col gap-4">
      <div className="overflow-hidden rounded-md border border-border">
        <Table>
          <tbody>
            {facts.map(([k, v]) => (
              <Tr key={k}>
                <Td className="w-48 py-2 align-top">
                  <Key>{k}</Key>
                  {flagged.has(k) && (
                    <Badge tone="warning" className="ms-2">
                      {t.h1Flagged}
                    </Badge>
                  )}
                </Td>
                <Td className="py-2">
                  {flagged.has(k) && (typeof v === "string" || typeof v === "number" || v === null) ? (
                    <Input aria-label={k} defaultValue={show(v ?? "")} onChange={(e) => setEdits((x) => ({ ...x, [k]: e.target.value }))} className="ltr-island h-8 text-start" />
                  ) : (
                    <span className="ltr-island block truncate text-[13px] text-foreground">{show(v)}</span>
                  )}
                </Td>
              </Tr>
            ))}
          </tbody>
        </Table>
      </div>
      <div>
        <Button variant="primary" loading={busy} onClick={() => onSubmit({ corrections: edits })}>
          {t.h1Confirm}
        </Button>
      </div>
    </div>
  );
}

function H2Form({ pending, onSubmit, busy }: { pending: Pending; onSubmit: (p: Record<string, unknown>) => void; busy: boolean }) {
  const { t } = useI18n();
  const [files, setFiles] = useState<EvidenceFile[]>([]);
  const ready = files.filter((f) => f.text.trim());
  return (
    <div className="flex flex-col gap-4">
      <ul className="flex list-disc flex-col gap-1 ps-5 text-sm text-foreground">
        {(pending.questions ?? []).map((q) => (
          <li key={q} dir="auto">
            {q}
          </li>
        ))}
      </ul>
      <EvidenceEditor files={files} onChange={setFiles} />
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" disabled={!ready.length} loading={busy} onClick={() => onSubmit({ files: ready })}>
          {t.h2Add}
        </Button>
        <Button disabled={busy} onClick={() => onSubmit({ files: [] })}>
          {t.h2Skip}
        </Button>
      </div>
    </div>
  );
}

function DecisionForm({
  checkpoint,
  pending,
  onSubmit,
  busy,
  blocked,
}: {
  checkpoint: "H3" | "H4";
  pending: Pending;
  onSubmit: (p: Record<string, unknown>) => void;
  busy: boolean;
  blocked?: string;
}) {
  const { t } = useI18n();
  const groupId = useId();
  const isH3 = checkpoint === "H3";
  const options = isH3
    ? [
        { value: "approve", label: t.h3Approve },
        { value: "return", label: t.h3Return },
        { value: "override", label: t.h3Override },
      ]
    : [
        { value: "confirm", label: t.h4Confirm },
        { value: "change", label: t.h4Change },
        { value: "send_back", label: t.h4SendBack },
      ];
  const [action, setAction] = useState(options[0].value);
  const [reason, setReason] = useState("");
  const [newOutcome, setNewOutcome] = useState<string | null>(null);
  const [tried, setTried] = useState(false);
  const needsReason = ["return", "override", "change", "send_back"].includes(action);
  const needsOutcome = action === "override" || action === "change";
  const valid = (!needsReason || reason.trim()) && (!needsOutcome || newOutcome);

  return (
    <div className="flex flex-col gap-4">
      {blocked && <Notice tone="warning">{blocked}</Notice>}
      <fieldset disabled={!!blocked} className="flex flex-col gap-4 disabled:opacity-60">
        <div>
          <p id={groupId} className="mb-1 text-[13px] font-medium text-foreground">
            {t.decision}
          </p>
          <RadioGroup value={action} onValueChange={setAction} options={options} labelledBy={groupId} />
        </div>
        {needsOutcome && (
          <Field id="new-outcome" label={t.newOutcome} className="max-w-xs" error={tried && !newOutcome ? t.reasonRequired : undefined}>
            <Select
              id="new-outcome"
              value={newOutcome}
              onValueChange={setNewOutcome}
              placeholder="–"
              options={OUTCOMES.filter((o) => o !== pending.outcome).map((o) => ({ value: o, label: t[o] }))}
            />
          </Field>
        )}
        {needsReason && (
          <Field id="reason" label={t.reason} error={tried && !reason.trim() ? t.reasonRequired : undefined}>
            <Textarea id="reason" dir="auto" value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} aria-invalid={tried && !reason.trim()} />
          </Field>
        )}
        <div>
          <Button
            variant="primary"
            loading={busy}
            onClick={() => {
              setTried(true);
              if (!valid) return;
              onSubmit({ action, ...(needsReason ? { reason: reason.trim() } : {}), ...(needsOutcome ? { new_outcome: newOutcome } : {}) });
            }}
          >
            {busy ? t.submitting : t.submit}
          </Button>
        </div>
      </fieldset>
    </div>
  );
}

function PendingPanel({ view, onDone }: { view: CaseView; onDone: (v: CaseView) => void }) {
  const { t } = useI18n();
  const { can, me } = useSession();
  const [busy, setBusy] = useState(false);
  const p = view.pending as Pending;
  const cp = p.checkpoint;

  const submit = async (payload: Record<string, unknown>) => {
    setBusy(true);
    try {
      const next = await api.resumeCase(view.case_id, cp, payload);
      onDone(next);
      toast.success(t.actionDone);
    } catch (e) {
      toast.error((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  const titles: Record<Checkpoint, [string, string]> = {
    H1: [t.h1Title, t.h1Body],
    H2: [t.h2Title, t.h2Body],
    H3: [t.h3Title, t.h3Body],
    H4: [t.h4Title, t.h4Body],
  };
  const who = cp === "H3" ? t.whoOfficer : cp === "H4" ? t.whoSenior : t.whoOwner;
  const allowed = can(NEEDS[cp]);
  const sameApprover = cp === "H4" && !!me && p.h3?.by === me.email;

  return (
    <section className="rounded-lg border border-primary/40 bg-panel" aria-labelledby="pending-title">
      <div className="flex flex-wrap items-center gap-3 border-b border-border px-5 py-3">
        <CheckpointBadge checkpoint={cp} />
        <h2 id="pending-title" className="text-sm font-semibold text-foreground">
          {titles[cp][0]}
        </h2>
      </div>
      <div className="flex flex-col gap-4 p-5">
        <p className="text-[13px] text-muted-foreground">{titles[cp][1]}</p>
        {p.error && <Notice tone="danger">{p.error}</Notice>}
        {cp === "H4" && (
          <DefinitionList
            items={[
              {
                label: t.signoffReasons,
                value: (
                  <ul className="flex flex-col gap-0.5">
                    {(p.reasons ?? []).map((r) => (
                      <li key={r}>
                        {r === "override"
                          ? t.reason_override
                          : r === "verification_failed"
                            ? t.reason_verification_failed
                            : r.startsWith("outcome:")
                              ? t.reason_outcome(t[r.split(":")[1] as ShipmentOutcome] ?? r)
                              : r}
                      </li>
                    ))}
                  </ul>
                ),
              },
              { label: t.approver, value: <span className="ltr-island">{p.h3?.by}</span> },
              { label: t.approverDecision, value: p.h3?.action === "override" ? <OutcomeBadge outcome={p.h3.new_outcome} /> : t.h3Approve },
            ]}
          />
        )}
        {!allowed ? (
          <Notice>{t.pendingWaiting(who)}</Notice>
        ) : cp === "H1" ? (
          <H1Form pending={p} onSubmit={submit} busy={busy} />
        ) : cp === "H2" ? (
          <H2Form pending={p} onSubmit={submit} busy={busy} />
        ) : (
          <DecisionForm checkpoint={cp} pending={p} onSubmit={submit} busy={busy} blocked={sameApprover ? t.h4SameApprover : undefined} />
        )}
      </div>
    </section>
  );
}

export function CaseDetail() {
  const { id = "" } = useParams();
  const { t, formatNumber } = useI18n();
  const [view, setView] = useState<CaseView | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let live = true;
    setError(null);
    api.getCase(id).then(
      (v) => live && setView(v),
      (e) => live && setError(e),
    );
    return () => {
      live = false;
    };
  }, [id, tick]);

  const memo = view?.final?.memo ?? view?.pending?.memo ?? null;
  const verdict = view?.verdicts?.[view.verdicts.length - 1];
  const outcome = view?.final?.outcome ?? view?.assessment?.outcome ?? null;

  return (
    <>
      <PageHeader
        title={
          <>
            {t.caseCol} <span className="ltr-island font-mono text-[17px]">{shortId(id)}</span>
          </>
        }
        meta={
          view && (
            <div className="flex items-center gap-2">
              <OutcomeBadge outcome={outcome} />
              {view.final ? <Badge>{t.caseFinal}</Badge> : view.pending ? <CheckpointBadge checkpoint={view.pending.checkpoint} /> : null}
            </div>
          )
        }
        actions={
          <Link to="/cases" className="inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-[13px] text-muted-foreground transition-colors hover:bg-neutral-soft hover:text-foreground">
            <ArrowLeft className="size-4 rtl:-scale-x-100" aria-hidden />
            {t.casesTitle}
          </Link>
        }
      />
      <div className="p-6">
        {error ? (
          <div className="rounded-lg border border-border bg-panel">
            <ErrorState error={error} onRetry={() => setTick((x) => x + 1)} />
          </div>
        ) : !view ? (
          <div className="rounded-lg border border-border bg-panel">
            <SkeletonRows rows={6} />
          </div>
        ) : (
          <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
            <div className="flex min-w-0 flex-col gap-6">
              {view.pending && <PendingPanel view={view} onDone={setView} />}
              {view.assessment && <AssessmentPanel a={view.assessment} />}
              {memo && <MemoPanel memo={memo} />}
            </div>
            <div className="flex min-w-0 flex-col gap-6">
              {view.final && (
                <Panel title={t.finalRecord}>
                  <DefinitionList
                    className="grid-cols-1 gap-y-1 [&_dd]:mb-2"
                    items={[
                      { label: t.outcome, value: <OutcomeBadge outcome={view.final.outcome} /> },
                      { label: t.outcomeSource, value: <Key>{view.final.outcome_source}</Key> },
                      { label: t.approvedBy, value: <span className="ltr-island">{view.final.approved_by}</span> },
                      ...(view.final.signed_off_by ? [{ label: t.signedOffBy, value: <span className="ltr-island">{view.final.signed_off_by}</span> }] : []),
                      { label: t.auditHash, value: <Key>{view.final.audit_hash}</Key> },
                    ]}
                  />
                </Panel>
              )}
              <Timeline actions={view.human_actions} />
              {verdict && (
                <Panel title={t.verification}>
                  <div className="flex flex-col gap-2 text-[13px]">
                    <Badge tone={verdict.passed ? "success" : "danger"} className="self-start">
                      {verdict.passed ? t.verificationPassed(verdict.round) : t.verificationFailed(verdict.round)}
                    </Badge>
                    {typeof verdict.faithfulness === "number" && (
                      <span className="text-muted-foreground">
                        {t.faithfulness} <span className="ltr-island font-mono text-foreground">{formatNumber(verdict.faithfulness, 2)}</span>
                      </span>
                    )}
                    {verdict.reasons.map((r) => (
                      <span key={r} className="text-foreground">
                        {r}
                      </span>
                    ))}
                  </div>
                </Panel>
              )}
            </div>
          </div>
        )}
      </div>
    </>
  );
}
