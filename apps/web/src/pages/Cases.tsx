import { FileUp, FlaskConical, Plus, Trash2 } from "lucide-react";
import { type ChangeEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { CheckpointBadge, EmptyState, ErrorState, Notice, OutcomeBadge, PageHeader, Panel, SkeletonRows } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Select } from "@/components/ui/select";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { api, type ApiError, type CaseSummary, type EvidenceFile, type EvidenceKind, type Product } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { randomId, shortId } from "@/lib/utils";

export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [state, setState] = useState<{ data: T | null; error: unknown; loading: boolean }>({ data: null, error: null, loading: true });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    fn().then(
      (data) => live && setState({ data, error: null, loading: false }),
      (error) => live && setState({ data: null, error, loading: false }),
    );
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { ...state, reload: () => setTick((x) => x + 1) };
}

export function Cases() {
  const { t, formatDate } = useI18n();
  const { data, error, loading, reload } = useAsync(api.cases);
  const navigate = useNavigate();

  return (
    <>
      <PageHeader
        title={t.casesTitle}
        actions={
          <Button variant="primary" size="sm" onClick={() => navigate("/cases/new")}>
            <Plus aria-hidden />
            {t.caseNew}
          </Button>
        }
      />
      <div className="p-6">
        <div className="rounded-lg border border-border bg-panel">
          {loading ? (
            <SkeletonRows rows={5} />
          ) : error ? (
            <ErrorState error={error} onRetry={reload} />
          ) : !data?.length ? (
            <EmptyState title={t.casesEmptyTitle} body={t.casesEmptyBody} action={<Link to="/cases/new"><Button size="sm"><Plus aria-hidden />{t.caseNew}</Button></Link>} />
          ) : (
            <Table>
              <thead>
                <tr>
                  <Th>{t.caseCol}</Th>
                  <Th className="hidden md:table-cell">{t.createdBy}</Th>
                  <Th className="hidden sm:table-cell">{t.created}</Th>
                  <Th>{t.waitingOn}</Th>
                  <Th>{t.outcome}</Th>
                </tr>
              </thead>
              <tbody>
                {data.map((c: CaseSummary) => (
                  <Tr key={c.case_id} className="cursor-pointer" onClick={() => navigate(`/cases/${c.case_id}`)}>
                    <Td>
                      <Link to={`/cases/${c.case_id}`} className="ltr-island font-mono text-[13px] font-medium text-primary hover:underline" onClick={(e) => e.stopPropagation()}>
                        {shortId(c.case_id)}
                      </Link>
                    </Td>
                    <Td className="ltr-island hidden max-w-56 truncate text-muted-foreground md:table-cell">{c.created_by}</Td>
                    <Td className="hidden whitespace-nowrap text-muted-foreground sm:table-cell">{formatDate(c.created_at)}</Td>
                    <Td>{c.checkpoint ? <CheckpointBadge checkpoint={c.checkpoint} /> : c.final ? <Badge>{t.caseFinal}</Badge> : <span className="text-subtle-foreground">{t.none}</span>}</Td>
                    <Td>
                      <OutcomeBadge outcome={c.outcome} />
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>
      </div>
    </>
  );
}

const KINDS: EvidenceKind[] = ["logger_csv", "manifest", "health_certificate", "halal_certificate", "note"];

function guessKind(name: string): EvidenceKind {
  const n = name.toLowerCase();
  if (n.endsWith(".csv")) return "logger_csv";
  if (n.includes("halal")) return "halal_certificate";
  if (n.includes("health")) return "health_certificate";
  if (n.includes("manifest")) return "manifest";
  return "note";
}

export function EvidenceEditor({ files, onChange }: { files: EvidenceFile[]; onChange: (f: EvidenceFile[]) => void }) {
  const { t } = useI18n();
  const upload = useRef<HTMLInputElement>(null);
  const kinds = KINDS.map((k) => ({ value: k, label: t[k] }));
  const set = (i: number, patch: Partial<EvidenceFile>) => onChange(files.map((f, j) => (j === i ? { ...f, ...patch } : f)));

  const onUpload = async (e: ChangeEvent<HTMLInputElement>) => {
    const list = Array.from(e.target.files ?? []);
    const read = await Promise.all(list.map(async (f) => ({ name: f.name, kind: guessKind(f.name), text: await f.text() })));
    onChange([...files.filter((f) => f.text.trim()), ...read]);
    e.target.value = "";
  };

  return (
    <div className="flex flex-col gap-4">
      {files.map((f, i) => (
        <div key={i} className="rounded-md border border-border">
          <div className="grid gap-3 border-b border-border p-3 sm:grid-cols-[1fr_220px_auto] sm:items-end">
            <Field id={`f-name-${i}`} label={t.fileName}>
              <Input id={`f-name-${i}`} value={f.name} maxLength={200} onChange={(e) => set(i, { name: e.target.value })} className="ltr-island text-start" />
            </Field>
            <Field id={`f-kind-${i}`} label={t.fileKind}>
              <Select id={`f-kind-${i}`} value={f.kind} onValueChange={(v) => set(i, { kind: v as EvidenceKind })} options={kinds} />
            </Field>
            <Button variant="ghost" size="icon" aria-label={`${t.removeFile} ${f.name}`} title={t.removeFile} onClick={() => onChange(files.filter((_, j) => j !== i))} className="justify-self-end">
              <Trash2 aria-hidden />
            </Button>
          </div>
          <label className="sr-only" htmlFor={`f-text-${i}`}>
            {t.fileContent}
          </label>
          <Textarea
            id={`f-text-${i}`}
            value={f.text}
            onChange={(e) => set(i, { text: e.target.value })}
            placeholder={t.filePaste}
            dir="auto"
            spellCheck={false}
            className="min-h-28 rounded-t-none border-0 font-mono text-[12.5px] leading-5"
          />
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => onChange([...files, { name: `note-${files.length + 1}.txt`, kind: "note", text: "" }])}>
          <Plus aria-hidden />
          {t.addFile}
        </Button>
        <Button size="sm" onClick={() => upload.current?.click()}>
          <FileUp aria-hidden />
          {t.uploadFiles}
        </Button>
        <input ref={upload} type="file" multiple accept=".csv,.txt,.json,text/plain,text/csv" className="hidden" onChange={(e) => void onUpload(e)} />
      </div>
    </div>
  );
}

/** Same evidence the scenario tests build: logger CSV, manifest and required certificates. */
export async function simulatedEvidence(product: Product, jurisdiction: string, fault: string): Promise<EvidenceFile[]> {
  const { shipment } = await api.simulate(product.id, jurisdiction, fault, Math.floor(Math.random() * 100000));
  const csv = ["timestamp,temp_c", ...shipment.readings.map((r) => `${r.at},${r.temp_c ?? ""}`)].join("\n");
  const manifest = [
    `product: ${product.id}`,
    `jurisdiction: ${jurisdiction}`,
    `production_date: ${shipment.production_date}`,
    `expiry_date: ${shipment.expiry_date}`,
    `arrival_date: ${shipment.arrival_date}`,
  ].join("\n");
  const out: EvidenceFile[] = [
    { name: "logger.csv", kind: "logger_csv", text: csv },
    { name: "manifest.txt", kind: "manifest", text: manifest },
  ];
  for (const doc of product.required_evidence) {
    if (doc === "health_certificate" || doc === "halal_certificate")
      out.push({ name: `${doc}.txt`, kind: doc, text: `${doc.replace("_", " ")} issued by the exporting authority, ref ${Math.floor(Math.random() * 9000 + 1000)}` });
  }
  return out;
}

export const FAULTS = ["none", "warm_excursion", "severe_excursion", "logger_gap", "sensor_fault", "short_shelf_life", "expired"] as const;
export const JURISDICTIONS = ["AE", "SA", "QA", "KW", "OM", "BH"] as const;

function SimulatedFill({ onFill }: { onFill: (f: EvidenceFile[]) => void }) {
  const { t, lang } = useI18n();
  const { data: products } = useAsync(api.catalog);
  const [product, setProduct] = useState<string | null>(null);
  const [juris, setJuris] = useState("AE");
  const [fault, setFault] = useState("warm_excursion");
  const [busy, setBusy] = useState(false);
  const p = products?.find((x) => x.id === (product ?? products?.[0]?.id));
  return (
    <Panel title={t.simulatedLabel}>
      <div className="grid gap-3 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-end">
        <Field id="sf-product" label={t.productField}>
          <Select id="sf-product" value={p?.id ?? null} onValueChange={setProduct} options={(products ?? []).map((x) => ({ value: x.id, label: lang === "ar" ? x.name_ar : x.name_en }))} />
        </Field>
        <Field id="sf-juris" label={t.jurisdiction}>
          <Select id="sf-juris" value={juris} onValueChange={setJuris} options={JURISDICTIONS.map((j) => ({ value: j, label: t[`jurisdiction_${j}`] }))} />
        </Field>
        <Field id="sf-fault" label={t.fault}>
          <Select id="sf-fault" value={fault} onValueChange={setFault} options={FAULTS.map((f) => ({ value: f, label: t[`fault_${f}`] }))} />
        </Field>
        <Button
          loading={busy}
          disabled={!p}
          onClick={async () => {
            if (!p) return;
            setBusy(true);
            try {
              onFill(await simulatedEvidence(p, juris, fault));
            } catch (e) {
              toast.error((e as ApiError).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <FlaskConical aria-hidden />
          {t.fillSimulated}
        </Button>
      </div>
    </Panel>
  );
}

export function CaseNew() {
  const { t } = useI18n();
  const { can } = useSession();
  const navigate = useNavigate();
  const [files, setFiles] = useState<EvidenceFile[]>([{ name: "logger.csv", kind: "logger_csv", text: "" }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const key = useRef(randomId(24)); // retries of the same submission never open two cases

  const submit = async () => {
    const ready = files.filter((f) => f.text.trim());
    if (!ready.length) {
      setError(t.caseNeedsFile);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const view = await api.createCase(ready, key.current);
      navigate(`/cases/${view.case_id}`, { replace: true });
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title={t.caseNewTitle} />
      <div className="mx-auto flex w-full max-w-4xl flex-col gap-6 p-6">
        <p className="text-[13px] text-muted-foreground">{t.caseNewBody}</p>
        {can("simulate") && <SimulatedFill onFill={setFiles} />}
        <Panel title={t.evidence}>
          <EvidenceEditor files={files} onChange={setFiles} />
        </Panel>
        {error && <Notice tone="danger">{error}</Notice>}
        <div className="flex justify-end gap-2">
          <Button onClick={() => navigate("/cases")}>{t.cancel}</Button>
          <Button variant="primary" loading={busy} onClick={() => void submit()}>
            {busy ? t.opening : t.openCase}
          </Button>
        </div>
      </div>
    </>
  );
}
