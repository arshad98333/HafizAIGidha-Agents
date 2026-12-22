import { ArrowUp, ExternalLink, Loader2, Plus, Square, ThumbsDown, ThumbsUp } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { AnswerOutcomeBadge, CopyButton, Notice, PageHeader } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/field";
import { announceUsageChanged, type AnswerRecord, api, type ApiError, type Passage, streamAsk } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { cn, randomId } from "@/lib/utils";

type Turn = {
  id: string;
  question: string;
  text: string;
  passages: Passage[];
  answer: AnswerRecord | null;
  status: "searching" | "streaming" | "rewriting" | "done" | "stopped" | "error";
  error?: string;
};

const CITATION = /\[((?:[A-Z]{2}-PROFILE|RULE):[^\]\s]+)\]/g;

const EXAMPLES = [
  "What documents are needed to import chilled dairy into Saudi Arabia?",
  "ما هي غرامة بيع غذاء فاسد في الإمارات؟",
  "What temperature must frozen meat stay below when it arrives in Qatar?",
];

/** Order of first citation in the text decides the reference numbers. */
function citationOrder(text: string): string[] {
  const seen: string[] = [];
  for (const m of text.matchAll(CITATION)) if (!seen.includes(m[1])) seen.push(m[1]);
  return seen;
}

function AnswerText({
  text,
  numbers,
  titles,
  onCite,
  lang,
}: {
  text: string;
  numbers: Map<string, number>;
  titles: Map<string, string>;
  onCite: (key: string) => void;
  lang: string | null;
}) {
  const parts: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(CITATION)) {
    const idx = m.index ?? 0;
    parts.push(text.slice(last, idx));
    const key = m[1];
    const n = numbers.get(key);
    parts.push(
      <button
        key={`${idx}-${key}`}
        type="button"
        onClick={() => onCite(key)}
        title={titles.get(key) ?? key}
        className="ltr-island mx-0.5 inline-flex h-[18px] min-w-[18px] -translate-y-px items-center justify-center rounded-[4px] border border-border bg-sunken px-1 align-middle font-mono text-[11px] font-medium text-primary transition-colors hover:border-primary"
      >
        {n ?? "?"}
      </button>,
    );
    last = idx + m[0].length;
  }
  parts.push(text.slice(last));
  return (
    <p dir="auto" lang={lang ?? undefined} className="whitespace-pre-wrap text-[15px] leading-7 text-foreground">
      {parts}
    </p>
  );
}

function Feedback({ requestId }: { requestId: string }) {
  const { t } = useI18n();
  const [sent, setSent] = useState<"up" | "down" | null>(null);
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const send = async (rating: "up" | "down", why?: string) => {
    try {
      await api.feedback(requestId, rating, why);
      setSent(rating);
      setAsking(false);
      toast.success(t.feedbackThanks);
    } catch (e) {
      toast.error((e as ApiError).message);
    }
  };
  if (sent) return <span className="text-xs text-muted-foreground">{t.feedbackThanks}</span>;
  return (
    <div className="flex flex-wrap items-center gap-1">
      <Button variant="ghost" size="icon" aria-label={t.feedbackHelpful} title={t.feedbackHelpful} onClick={() => void send("up")}>
        <ThumbsUp aria-hidden />
      </Button>
      <Button
        variant="ghost"
        size="icon"
        aria-label={t.feedbackNotHelpful}
        title={t.feedbackNotHelpful}
        aria-expanded={asking}
        onClick={() => setAsking((v) => !v)}
        className={cn(asking && "bg-neutral-soft text-foreground")}
      >
        <ThumbsDown aria-hidden />
      </Button>
      {asking && (
        <form
          className="flex w-full items-center gap-2 pt-1 sm:w-auto sm:pt-0"
          onSubmit={(e) => {
            e.preventDefault();
            void send("down", reason);
          }}
        >
          <label className="sr-only" htmlFor={`fb-${requestId}`}>
            {t.feedbackReason}
          </label>
          <input
            id={`fb-${requestId}`}
            autoFocus
            dir="auto"
            value={reason}
            maxLength={1000}
            onChange={(e) => setReason(e.target.value)}
            placeholder={t.feedbackReason}
            className="h-8 min-w-0 flex-1 rounded-md border border-border-strong bg-panel px-2.5 text-[13px] sm:w-64"
          />
          <Button size="sm" type="submit">
            {t.feedbackSend}
          </Button>
        </form>
      )}
    </div>
  );
}

function noticeText(n: string, t: ReturnType<typeof useI18n>["t"]): string | null {
  if (n === "rule_pack_missing") return t.noticeRulePackMissing;
  if (n.startsWith("cache:")) return t.noticeCached;
  if (/^[a-z_]+(:[a-z_]+)?$/.test(n)) return null; // unknown machine code: not for people
  // The advisory notice is shown once under the composer; don't repeat it per answer.
  if (/^Advisory only|استشارية فقط/.test(n)) return null;
  return n;
}

function TurnView({
  turn,
  selected,
  onSelect,
  onCite,
}: {
  turn: Turn;
  selected: boolean;
  onSelect: () => void;
  onCite: (key: string) => void;
}) {
  const { t, formatNumber } = useI18n();
  const text = turn.answer?.answer ?? turn.text;
  const order = citationOrder(text);
  const numbers = new Map(order.map((k, i) => [k, i + 1]));
  const titles = new Map((turn.answer?.passages ?? turn.passages).map((p) => [p.key, p.title]));
  const notices = (turn.answer?.notices ?? []).map((n) => noticeText(n, t)).filter((n): n is string => !!n);
  const busy = turn.status === "searching" || turn.status === "streaming" || turn.status === "rewriting";

  return (
    <article
      onClick={onSelect}
      className="border-b border-border px-6 py-6 last:border-b-0"
      aria-busy={busy}
    >
      <div className={cn("mb-4 rounded-md border-s-2 bg-sunken px-3.5 py-2.5 transition-colors duration-150", selected ? "border-primary" : "border-transparent")}>
        <p dir="auto" className="text-sm font-medium whitespace-pre-wrap text-foreground">
          {turn.question}
        </p>
      </div>

      {turn.status === "searching" && (
        <div className="flex items-center gap-2 text-[13px] text-muted-foreground">
          <Loader2 className="size-4 animate-spin" aria-hidden />
          {t.askThinking}
        </div>
      )}
      {turn.status === "rewriting" && (
        <div className="mb-2 flex items-center gap-2 text-[13px] text-muted-foreground">
          <Loader2 className="size-4 animate-spin" aria-hidden />
          {t.askRewriting}
        </div>
      )}
      {text && <AnswerText text={text} numbers={numbers} titles={titles} onCite={onCite} lang={turn.answer?.language ?? null} />}
      {turn.status === "stopped" && <p className="mt-2 text-[13px] text-muted-foreground">{t.askStopped}</p>}
      {turn.status === "error" && (
        <Notice tone="danger" className="mt-2">
          {t.askError} {turn.error}
        </Notice>
      )}

      {turn.answer && (
        <>
          {notices.length > 0 && (
            <Notice className="mt-4">
              <ul className="flex flex-col gap-0.5">
                {notices.map((n) => (
                  <li key={n} dir="auto">
                    {n}
                  </li>
                ))}
              </ul>
            </Notice>
          )}
          <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2">
            <AnswerOutcomeBadge outcome={turn.answer.outcome} />
            <span className="text-xs text-subtle-foreground">{t.seconds(formatNumber(turn.answer.total_ms / 1000, 2))}</span>
            <CopyButton value={turn.answer.request_id} label={t.copyId} />
            <div className="ms-auto">
              <Feedback requestId={turn.answer.request_id} />
            </div>
          </div>
        </>
      )}
    </article>
  );
}

/** "Kingdom of Saudi Arabia (المملكة العربية السعودية) · Import clearance" -> parts. */
function splitTitle(title: string, lang: string): { section: string; country: string } {
  const [country = "", ...rest] = title.split(" · ");
  if (!rest.length) return { section: title, country: "" };
  const m = country.match(/^(.*?)\s*\((.*)\)\s*$/);
  const localized = m ? (lang === "ar" ? m[2] : m[1]) : country;
  return { section: rest.join(" › "), country: localized };
}

function SourcesPanel({ turn, focusKey }: { turn: Turn | null; focusKey: string | null }) {
  const { t, lang } = useI18n();
  const refs = useRef(new Map<string, HTMLLIElement>());
  useEffect(() => {
    if (focusKey) refs.current.get(focusKey)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [focusKey]);

  if (!turn) return <p className="px-5 py-4 text-[13px] text-muted-foreground">{t.sourcesEmpty}</p>;
  const passages = turn.answer?.passages ?? turn.passages;
  const order = citationOrder(turn.answer?.answer ?? turn.text);
  const byKey = new Map(passages.map((p) => [p.key, p]));
  const cited = order.map((k) => byKey.get(k) ?? { key: k, title: k });
  const other = passages.filter((p) => !order.includes(p.key));

  const item = (p: Passage, n?: number) => {
    const { section, country } = splitTitle(p.title, lang);
    return (
    <li
      key={p.key}
      ref={(el) => {
        if (el) refs.current.set(p.key, el);
      }}
      className={cn(
        "flex gap-3 border-b border-border px-5 py-3 transition-colors duration-150 last:border-b-0",
        focusKey === p.key && "bg-primary-soft",
      )}
    >
      <span
        className={cn(
          "ltr-island mt-0.5 inline-flex h-[18px] min-w-[18px] shrink-0 items-center justify-center rounded-[4px] border px-1 font-mono text-[11px] font-medium",
          n ? "border-border bg-sunken text-primary" : "border-transparent",
        )}
        aria-hidden={!n}
      >
        {n ?? ""}
      </span>
      <div className="min-w-0 flex-1">
        <p dir="auto" className="text-[13px] leading-5 font-medium text-foreground first-letter:uppercase">
          {section}
        </p>
        {country && <p className="text-xs leading-5 text-muted-foreground">{country}</p>}
        <p className="ltr-island mt-0.5 truncate font-mono text-[11px] text-subtle-foreground" title={p.key}>
          {p.key}
        </p>
        {p.url && (
          <a
            href={p.url}
            target="_blank"
            rel="noreferrer noopener"
            className="mt-1 inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
          >
            {t.openSource}
            <ExternalLink className="size-3 rtl:-scale-x-100" aria-hidden />
          </a>
        )}
      </div>
    </li>
    );
  };

  return (
    <div>
      {cited.length > 0 && (
        <>
          <h3 className="px-5 pt-4 pb-1 text-xs font-medium text-muted-foreground">{t.sourcesCited}</h3>
          <ul>{cited.map((p, i) => item(p, i + 1))}</ul>
        </>
      )}
      {other.length > 0 && (
        <>
          <h3 className="border-t border-border px-5 pt-4 pb-1 text-xs font-medium text-muted-foreground">{t.sourcesAlso}</h3>
          <ul>{other.map((p) => item(p))}</ul>
        </>
      )}
      {cited.length === 0 && other.length === 0 && <p className="px-5 py-4 text-[13px] text-muted-foreground">{t.sourcesEmpty}</p>}
    </div>
  );
}

export function Ask() {
  const { t, formatDate } = useI18n();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [focusKey, setFocusKey] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const sessionId = useRef(randomId());
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  const busy = turns.some((x) => x.status === "searching" || x.status === "streaming" || x.status === "rewriting");
  const selected = useMemo(() => turns.find((x) => x.id === selectedId) ?? turns[turns.length - 1] ?? null, [turns, selectedId]);

  const update = useCallback((id: string, fn: (t: Turn) => Turn) => setTurns((all) => all.map((x) => (x.id === id ? fn(x) : x))), []);

  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [turns.length]);

  // autosize the composer between 1 and 6 lines
  useEffect(() => {
    const el = input.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 6 * 24 + 20)}px`;
  }, [draft]);

  const ask = async (question: string) => {
    const q = question.trim();
    if (q.length < 2 || busy) return;
    const id = randomId(8);
    setTurns((all) => [...all, { id, question: q, text: "", passages: [], answer: null, status: "searching" }]);
    setSelectedId(id);
    setFocusKey(null);
    setDraft("");
    const ctrl = new AbortController();
    abort.current = ctrl;
    try {
      await streamAsk(
        q,
        sessionId.current,
        (e) => {
          switch (e.event) {
            case "passages":
              update(id, (x) => ({ ...x, passages: e.data.passages }));
              break;
            case "token":
              update(id, (x) => ({ ...x, text: x.text + e.data.text, status: "streaming" }));
              break;
            case "reset":
              update(id, (x) => ({ ...x, text: "", status: "rewriting" }));
              break;
            case "answer":
              update(id, (x) => ({ ...x, answer: e.data, text: e.data.answer, status: "done" }));
              break;
          }
        },
        ctrl.signal,
      );
      update(id, (x) => (x.status === "done" ? x : { ...x, status: "error", error: "" }));
    } catch (err) {
      const e = err as ApiError;
      const message =
        e.code === "token_limit"
          ? t.tokenLimitReached(String(e.details.period ?? "daily"), formatDate(Number(e.details.resets_at)))
          : e.message;
      if (ctrl.signal.aborted) update(id, (x) => ({ ...x, status: "stopped" }));
      else update(id, (x) => ({ ...x, status: "error", error: message }));
    } finally {
      announceUsageChanged(); // the meter in the sidebar shows what this answer cost
      abort.current = null;
      input.current?.focus();
    }
  };

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void ask(draft);
    }
  };

  const newThread = () => {
    abort.current?.abort();
    setTurns([]);
    setSelectedId(null);
    setFocusKey(null);
    sessionId.current = randomId();
    input.current?.focus();
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col lg:h-dvh">
      <PageHeader
        title={t.askTitle}
        actions={
          turns.length > 0 && (
            <Button size="sm" onClick={newThread}>
              <Plus aria-hidden />
              {t.askNew}
            </Button>
          )
        }
      />
      <div className="flex min-h-0 flex-1 flex-col xl:flex-row">
        <section className="flex min-h-0 min-w-0 flex-1 flex-col bg-panel">
          <div className="min-h-0 flex-1 overflow-y-auto">
            {turns.length === 0 ? (
              <div className="mx-auto flex max-w-2xl flex-col gap-1.5 px-6 pt-12 pb-8">
                <h2 className="text-base font-semibold text-foreground">{t.askEmptyTitle}</h2>
                <p className="text-[13px] text-muted-foreground">{t.askEmptyBody}</p>
                <h3 className="mt-6 mb-1 text-xs font-medium text-muted-foreground">{t.askExamples}</h3>
                <ul className="flex flex-col overflow-hidden rounded-lg border border-border bg-panel">
                  {EXAMPLES.map((ex) => (
                    <li key={ex} className="border-b border-border last:border-b-0">
                      <button
                        type="button"
                        dir="auto"
                        onClick={() => void ask(ex)}
                        className="w-full px-4 py-3 text-start text-sm text-foreground transition-colors duration-150 hover:bg-sunken"
                      >
                        {ex}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <div className="mx-auto max-w-3xl">
                {turns.map((turn) => (
                  <TurnView
                    key={turn.id}
                    turn={turn}
                    selected={selected?.id === turn.id}
                    onSelect={() => setSelectedId(turn.id)}
                    onCite={(key) => {
                      setSelectedId(turn.id);
                      setFocusKey(key);
                    }}
                  />
                ))}
                <div ref={bottom} />
              </div>
            )}
          </div>

          <div className="shrink-0 border-t border-border bg-panel px-4 pt-3 pb-3 sm:px-6">
            <form
              className="mx-auto max-w-3xl"
              onSubmit={(e) => {
                e.preventDefault();
                void ask(draft);
              }}
            >
              <label htmlFor="ask-input" className="sr-only">
                {t.askLabel}
              </label>
              <div className="flex items-end gap-2 rounded-lg border border-border-strong bg-panel p-1.5 ps-3 focus-within:outline-2 focus-within:outline-ring">
                <Textarea
                  id="ask-input"
                  ref={input}
                  rows={1}
                  dir="auto"
                  value={draft}
                  maxLength={4000}
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={onKey}
                  placeholder={t.askPlaceholder}
                  className="max-h-[164px] min-h-0 resize-none border-0 bg-transparent px-0 py-1.5 text-[15px] leading-6 focus-visible:outline-none"
                />
                {busy ? (
                  <Button variant="secondary" onClick={() => abort.current?.abort()} aria-label={t.askStop}>
                    <Square className="size-3.5 fill-current" aria-hidden />
                    <span className="hidden sm:inline">{t.askStop}</span>
                  </Button>
                ) : (
                  <Button type="submit" variant="primary" disabled={draft.trim().length < 2} aria-label={t.askSend}>
                    <ArrowUp aria-hidden />
                    <span className="hidden sm:inline">{t.askSend}</span>
                  </Button>
                )}
              </div>
              <div className="mt-2 flex flex-wrap justify-between gap-x-4 gap-y-1 text-xs text-subtle-foreground">
                <span>{t.askAdvisory}</span>
                <span className="hidden sm:inline">{t.askShortcut}</span>
              </div>
            </form>
          </div>
        </section>

        <aside
          className={cn(
            "min-h-0 shrink-0 border-t border-border bg-panel xl:block xl:w-[340px] xl:overflow-y-auto xl:border-t-0 xl:border-s",
            turns.length === 0 && "hidden",
          )}
          aria-label={t.sources}
        >
          <div className="sticky top-0 z-10 flex h-11 items-center border-b border-border bg-panel px-5">
            <h2 className="text-sm font-semibold text-foreground">{t.sources}</h2>
          </div>
          <SourcesPanel turn={selected} focusKey={focusKey} />
        </aside>
      </div>
    </div>
  );
}
