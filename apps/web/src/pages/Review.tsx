import { useId, useState } from "react";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { AnswerOutcomeBadge, CheckpointBadge, ErrorState, PageHeader, Panel, SkeletonRows } from "@/components/common";
import { Button } from "@/components/ui/button";
import { RadioGroup } from "@/components/ui/choice";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Select } from "@/components/ui/select";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { type AnswerRecord, api, type ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { shortId } from "@/lib/utils";
import { useAsync } from "./Cases";

const FAILURES = ["retrieval", "hallucination", "citation", "language", "refusal", "other"] as const;

function ReviewDialog({ answer, onClose, onDone }: { answer: AnswerRecord; onClose: () => void; onDone: () => void }) {
  const { t } = useI18n();
  const verdictId = useId();
  const [verdict, setVerdict] = useState("correct");
  const [corrected, setCorrected] = useState("");
  const [citations, setCitations] = useState("");
  const [failure, setFailure] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const wrong = verdict !== "correct";

  const submit = async () => {
    setBusy(true);
    try {
      const res = (await api.reviewAnswer(answer.request_id, {
        verdict,
        corrected_answer: wrong && corrected.trim() ? corrected.trim() : null,
        correct_citations: wrong ? citations.split(",").map((c) => c.trim()).filter(Boolean) : [],
        failure_type: wrong ? failure : null,
        note: wrong && note.trim() ? note.trim() : null,
      })) as { golden_candidate: unknown };
      toast.success(t.reviewSaved, { description: res.golden_candidate ? t.goldenCandidate : undefined });
      onDone();
    } catch (e) {
      toast.error((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open
      onOpenChange={(o) => !o && onClose()}
      title={t.reviewOpen}
      closeLabel={t.cancel}
      className="max-w-2xl"
      footer={
        <>
          <Button onClick={onClose}>{t.cancel}</Button>
          <Button variant="primary" loading={busy} onClick={() => void submit()}>
            {t.save}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-5">
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">{t.question}</span>
          <p dir="auto" className="text-sm font-medium text-foreground">
            {answer.question}
          </p>
        </div>
        <div className="flex flex-col gap-1">
          <span className="text-xs font-medium text-muted-foreground">{t.answer}</span>
          <p dir="auto" className="rounded-md bg-sunken px-3 py-2.5 text-sm leading-6 whitespace-pre-wrap text-foreground">
            {answer.answer || "–"}
          </p>
        </div>
        <div>
          <p id={verdictId} className="mb-1 text-[13px] font-medium text-foreground">
            {t.reviewVerdict}
          </p>
          <RadioGroup
            value={verdict}
            onValueChange={setVerdict}
            labelledBy={verdictId}
            options={["correct", "partly_correct", "incorrect"].map((v) => ({ value: v, label: t[`verdict_${v}` as "verdict_correct"] }))}
          />
        </div>
        {wrong && (
          <>
            <Field id="rv-failure" label={t.failureType} className="max-w-xs">
              <Select id="rv-failure" value={failure} onValueChange={setFailure} placeholder="–" options={FAILURES.map((f) => ({ value: f, label: t[`failure_${f}`] }))} />
            </Field>
            <Field id="rv-corrected" label={t.correctedAnswer}>
              <Textarea id="rv-corrected" dir="auto" value={corrected} maxLength={8000} onChange={(e) => setCorrected(e.target.value)} />
            </Field>
            <Field id="rv-cites" label={t.correctCitations} help={t.correctCitationsHelp}>
              <Input id="rv-cites" value={citations} onChange={(e) => setCitations(e.target.value)} className="ltr-island font-mono text-[13px] text-start" />
            </Field>
            <Field id="rv-note" label={t.lessonNote} help={t.lessonNoteHelp}>
              <Textarea id="rv-note" dir="auto" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
            </Field>
          </>
        )}
      </div>
    </Dialog>
  );
}

export function Review() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const { data, error, loading, reload } = useAsync(api.reviewQueue);
  const [open, setOpen] = useState<AnswerRecord | null>(null);

  return (
    <>
      <PageHeader title={t.reviewTitle} />
      <div className="flex flex-col gap-6 p-6">
        <Panel title={t.reviewAnswers} bodyClassName="p-0">
          {loading ? (
            <SkeletonRows rows={3} />
          ) : error ? (
            <ErrorState error={error} onRetry={reload} />
          ) : !data?.answers.length ? (
            <p className="px-5 py-4 text-[13px] text-muted-foreground">{t.reviewAnswersEmpty}</p>
          ) : (
            <Table>
              <thead>
                <tr>
                  <Th className="w-full">{t.question}</Th>
                  <Th>{t.outcome}</Th>
                  <Th>
                    <span className="sr-only">{t.reviewOpen}</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {data.answers.map((a) => (
                  <Tr key={a.request_id}>
                    <Td dir="auto" className="max-w-0 truncate text-foreground">
                      {a.question}
                    </Td>
                    <Td>
                      <AnswerOutcomeBadge outcome={a.outcome} />
                    </Td>
                    <Td>
                      <Button size="sm" onClick={() => setOpen(a)}>
                        {t.reviewOpen}
                      </Button>
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Panel>

        <Panel title={t.reviewCases} bodyClassName="p-0">
          {loading ? (
            <SkeletonRows rows={2} />
          ) : !data?.cases.length ? (
            error ? null : <p className="px-5 py-4 text-[13px] text-muted-foreground">{t.reviewCasesEmpty}</p>
          ) : (
            <Table>
              <thead>
                <tr>
                  <Th>{t.caseCol}</Th>
                  <Th className="w-full">{t.waitingOn}</Th>
                </tr>
              </thead>
              <tbody>
                {data.cases.map((c) => (
                  <Tr key={c.case_id} className="cursor-pointer" onClick={() => navigate(`/cases/${c.case_id}`)}>
                    <Td>
                      <Link to={`/cases/${c.case_id}`} className="ltr-island font-mono text-[13px] font-medium text-primary hover:underline" onClick={(e) => e.stopPropagation()}>
                        {shortId(c.case_id)}
                      </Link>
                    </Td>
                    <Td>
                      <CheckpointBadge checkpoint={c.checkpoint} />
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </Panel>
      </div>
      {open && (
        <ReviewDialog
          answer={open}
          onClose={() => setOpen(null)}
          onDone={() => {
            setOpen(null);
            reload();
          }}
        />
      )}
    </>
  );
}
