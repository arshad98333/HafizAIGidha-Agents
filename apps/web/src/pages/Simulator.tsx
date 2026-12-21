import { Play } from "lucide-react";
import { useState } from "react";
import { DefinitionList, EmptyState, ErrorState, Notice, OutcomeBadge, PageHeader, Panel } from "@/components/common";
import { TemperatureChart } from "@/components/TemperatureChart";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { Select } from "@/components/ui/select";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { api, type SimulateResult } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { FAULTS, JURISDICTIONS, useAsync } from "./Cases";

export function Simulator() {
  const { t, lang, formatDate, formatNumber } = useI18n();
  const catalog = useAsync(api.catalog);
  const [product, setProduct] = useState<string | null>(null);
  const [juris, setJuris] = useState("AE");
  const [fault, setFault] = useState("warm_excursion");
  const [seed, setSeed] = useState("42");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<SimulateResult | null>(null);
  const [error, setError] = useState<unknown>(null);

  const productId = product ?? catalog.data?.[0]?.id ?? null;
  const p = catalog.data?.find((x) => x.id === (result?.shipment.product ?? productId));
  const seedNum = Number(seed);
  const seedOk = Number.isInteger(seedNum) && seedNum >= 0 && seedNum <= 10_000_000;

  const run = async () => {
    if (!productId || !seedOk) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await api.simulate(productId, juris, fault, seedNum));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const a = result?.assessment;
  return (
    <>
      <PageHeader title={t.simTitle} />
      <div className="flex flex-col gap-6 p-6">
        <p className="text-[13px] text-muted-foreground">{t.simBody}</p>
        <form
          className="grid gap-3 rounded-lg border border-border bg-panel p-4 sm:grid-cols-2 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)_120px_auto] lg:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            void run();
          }}
        >
          <Field id="sim-product" label={t.productField}>
            <Select
              id="sim-product"
              value={productId}
              onValueChange={setProduct}
              disabled={!catalog.data}
              options={(catalog.data ?? []).map((x) => ({ value: x.id, label: lang === "ar" ? x.name_ar : x.name_en }))}
            />
          </Field>
          <Field id="sim-juris" label={t.jurisdiction}>
            <Select id="sim-juris" value={juris} onValueChange={setJuris} options={JURISDICTIONS.map((j) => ({ value: j, label: t[`jurisdiction_${j}`] }))} />
          </Field>
          <Field id="sim-fault" label={t.fault}>
            <Select id="sim-fault" value={fault} onValueChange={setFault} options={FAULTS.map((f) => ({ value: f, label: t[`fault_${f}`] }))} />
          </Field>
          <Field id="sim-seed" label={t.seed}>
            <Input id="sim-seed" inputMode="numeric" value={seed} onChange={(e) => setSeed(e.target.value.replace(/\D/g, ""))} aria-invalid={!seedOk} className="ltr-island text-start" />
          </Field>
          <Button type="submit" variant="primary" loading={busy} disabled={!productId || !seedOk} className="sm:col-span-2 lg:col-span-1">
            {!busy && <Play aria-hidden />}
            {busy ? t.running : t.run}
          </Button>
        </form>

        {error ? (
          <div className="rounded-lg border border-border bg-panel">
            <ErrorState error={error} onRetry={() => void run()} />
          </div>
        ) : !result || !a ? (
          <div className="rounded-lg border border-dashed border-border-strong">
            <EmptyState title={t.simEmpty} />
          </div>
        ) : (
          <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
            <Panel title={t.temperatureLog}>
              {p && <TemperatureChart readings={result.shipment.readings} min={p.min_c} max={p.max_c} />}
            </Panel>
            <div className="flex flex-col gap-6">
              <Panel title={t.assessment} actions={<span className="text-xs text-muted-foreground">{t.rulesEngine}</span>}>
                <DefinitionList
                  items={[
                    { label: t.outcome, value: <OutcomeBadge outcome={a.outcome} /> },
                    ...(a.peak_c !== null ? [{ label: t.peakTemp, value: <span className="ltr-island">{formatNumber(a.peak_c, 1)} °C</span> }] : []),
                    ...(a.minutes_out_of_range !== null ? [{ label: t.minutesOut, value: t.minutes(a.minutes_out_of_range) }] : []),
                    ...(a.shelf_life_fraction !== null
                      ? [{ label: t.shelfLife, value: <span className="ltr-island">{formatNumber(a.shelf_life_fraction * 100)}%</span> }]
                      : []),
                    { label: t.production, value: formatDate(result.shipment.production_date, false) },
                    { label: t.expiry, value: formatDate(result.shipment.expiry_date, false) },
                    { label: t.arrival, value: formatDate(result.shipment.arrival_date, false) },
                  ]}
                />
                {!a.thresholds_signed_off && (
                  <Notice tone="warning" className="mt-4">
                    {t.thresholdsPending}
                  </Notice>
                )}
              </Panel>
            </div>
            <Panel title={t.findings} bodyClassName="p-0" className="xl:col-span-2">
              {a.findings.length === 0 ? (
                <p className="px-5 py-4 text-[13px] text-muted-foreground">{t.findingsNone}</p>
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
                        <Td className="ltr-island font-mono text-[12.5px] whitespace-nowrap text-muted-foreground">{f.rule_id}</Td>
                        <Td>
                          <OutcomeBadge outcome={f.outcome} />
                        </Td>
                        <Td dir="auto" className="py-3 text-[13px]">
                          {f.detail}
                        </Td>
                      </Tr>
                    ))}
                  </tbody>
                </Table>
              )}
            </Panel>
          </div>
        )}
      </div>
    </>
  );
}
