import { Languages } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Brand } from "@/components/AppShell";
import { Notice } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { api, type ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useTheme } from "@/lib/theme";

const GSI_SRC = "https://accounts.google.com/gsi/client";

function loadGsi(): Promise<void> {
  if (window.google?.accounts?.id) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(`script[src="${GSI_SRC}"]`);
    const s = existing ?? document.createElement("script");
    s.addEventListener("load", () => resolve());
    s.addEventListener("error", () => reject(new Error("gsi")));
    if (!existing) {
      s.src = GSI_SRC;
      s.async = true;
      document.head.appendChild(s);
    }
  });
}

function GoogleButton({ clientId, onError }: { clientId: string; onError: (msg: string) => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const { lang, t } = useI18n();
  const { resolved } = useTheme();
  const { setMe } = useSession();
  const [width, setWidth] = useState(320);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(Math.min(400, Math.max(200, Math.floor(el.clientWidth)))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    let cancelled = false;
    loadGsi()
      .then(() => {
        if (cancelled || !ref.current || !window.google) return;
        window.google.accounts.id.initialize({
          client_id: clientId,
          ux_mode: "popup",
          auto_select: false,
          itp_support: true,
          use_fedcm_for_button: true,
          callback: async ({ credential }: { credential: string }) => {
            try {
              setMe(await api.signInGoogle(credential));
            } catch (e) {
              onError((e as ApiError).message);
            }
          },
        });
        ref.current.innerHTML = "";
        window.google.accounts.id.renderButton(ref.current, {
          type: "standard",
          theme: resolved === "dark" ? "filled_black" : "outline",
          size: "large",
          text: "signin_with",
          shape: "rectangular",
          logo_alignment: "left",
          width,
          locale: lang,
        });
      })
      .catch(() => onError(t.signInFailed));
    return () => {
      cancelled = true;
    };
  }, [clientId, lang, resolved, width, setMe, onError, t.signInFailed]);

  return <div ref={ref} className="flex h-10 w-full justify-center" />;
}

function DevSignIn({ onError }: { onError: (msg: string) => void }) {
  const { t } = useI18n();
  const { setMe } = useSession();
  const [email, setEmail] = useState("arshad@arshadify.online");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      setMe(await api.signInDev(email, name));
    } catch (err) {
      onError((err as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <div>
        <h2 className="text-[13px] font-semibold text-foreground">{t.signInDevHeading}</h2>
        <p className="mt-0.5 text-[13px] text-muted-foreground">{t.signInDevHelp}</p>
      </div>
      <Field id="dev-email" label={t.email}>
        <Input id="dev-email" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} className="ltr-island text-start" />
      </Field>
      <Field id="dev-name" label={t.nameOptional}>
        <Input id="dev-name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Button type="submit" loading={busy} className="w-full">
        {t.signInDevSubmit}
      </Button>
    </form>
  );
}

export function SignIn() {
  const { t, lang, setLang } = useI18n();
  const { config } = useSession();
  const [error, setError] = useState<string | null>(null);

  return (
    <div className="flex min-h-dvh flex-col bg-canvas">
      <header className="flex h-14 items-center justify-between border-b border-border bg-panel px-5">
        <Brand />
        <Button variant="ghost" size="sm" onClick={() => setLang(lang === "en" ? "ar" : "en")} lang={lang === "en" ? "ar" : "en"}>
          <Languages aria-hidden />
          {t.switchLanguage}
        </Button>
      </header>
      <main className="flex flex-1 items-start justify-center px-4 py-12 sm:items-center sm:py-16">
        <div className="w-full max-w-[400px] rounded-lg border border-border bg-panel">
          <div className="flex flex-col gap-5 p-6">
            <div>
              <h1 className="text-lg font-semibold text-foreground">{t.signInTitle}</h1>
              <p className="mt-1.5 text-[13px] leading-5 text-muted-foreground">{t.signInHelp}</p>
            </div>
            {config === null ? (
              <div className="h-10 animate-pulse rounded-md bg-neutral-soft" />
            ) : config.google_client_id ? (
              <GoogleButton clientId={config.google_client_id} onError={setError} />
            ) : (
              <Notice>{t.signInGoogleMissing}</Notice>
            )}
            {error && <Notice tone="danger">{`${t.signInFailed}: ${error}`}</Notice>}
          </div>
          {config?.dev_sign_in && (
            <div className="border-t border-border p-6">
              <DevSignIn onError={setError} />
            </div>
          )}
        </div>
      </main>
    </div>
  );
}

export function NoAccess() {
  const { t } = useI18n();
  const { me, signOut } = useSession();
  return (
    <div className="flex min-h-dvh items-center justify-center bg-canvas px-4">
      <div className="w-full max-w-[420px] rounded-lg border border-border bg-panel p-6">
        <Brand />
        <h1 className="mt-6 text-lg font-semibold text-foreground">{t.noAccessTitle}</h1>
        <p className="mt-1.5 text-[13px] leading-5 text-muted-foreground">{t.noAccessBody}</p>
        <p className="mt-4 text-[13px] text-muted-foreground">
          {t.signedInAs} <span className="ltr-island font-medium text-foreground">{me?.email}</span>
        </p>
        <Button className="mt-5" onClick={() => void signOut()}>
          {t.signOut}
        </Button>
      </div>
    </div>
  );
}
