import { Languages, UserPlus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Brand } from "@/components/AppShell";
import { Notice } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { api, type ApiError } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** Microsoft's four-square mark, as its sign-in branding guidance asks for on the button. */
function MicrosoftMark() {
  return (
    <svg viewBox="0 0 21 21" className="size-4 shrink-0" aria-hidden>
      <rect x="1" y="1" width="9" height="9" fill="#f25022" />
      <rect x="11" y="1" width="9" height="9" fill="#7fba00" />
      <rect x="1" y="11" width="9" height="9" fill="#00a4ef" />
      <rect x="11" y="11" width="9" height="9" fill="#ffb900" />
    </svg>
  );
}

type EntraMode = "sign-in" | "sign-up";

/** Microsoft's sign-in, or its sign-up page (External ID), in a popup; then our session. */
function EntraButtons({
  clientId,
  authority,
  signUp,
  onError,
}: {
  clientId: string;
  authority: string;
  signUp: boolean;
  onError: (msg: string) => void;
}) {
  const { t } = useI18n();
  const { setMe } = useSession();
  const [busy, setBusy] = useState<EntraMode | null>(null);

  const run = async (mode: EntraMode) => {
    setBusy(mode);
    onError("");
    try {
      // Loaded on demand: MSAL is only needed on this page.
      const { PublicClientApplication } = await import("@azure/msal-browser");
      const msalAuthority = authority.replace(/\/v2\.0\/?$/, "");
      const pca = new PublicClientApplication({
        auth: {
          clientId,
          authority: msalAuthority,
          knownAuthorities: [new URL(msalAuthority).host],
          redirectUri: `${window.location.origin}/app/auth-redirect.html`,
        },
        cache: { cacheLocation: "sessionStorage" },
      });
      await pca.initialize();
      // "create" opens External ID's sign-up page; "select_account" lets people switch accounts.
      const result = await pca.loginPopup({
        scopes: ["openid", "profile", "email"],
        prompt: mode === "sign-up" ? "create" : "select_account",
      });
      setMe(await api.signInEntra(result.idToken));
    } catch (e) {
      const code = (e as { errorCode?: string }).errorCode;
      if (code === "user_cancelled") return;
      onError(code === "popup_window_error" || code === "empty_window_error" ? t.signInPopupBlocked : (e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <Button variant={signUp ? "primary" : "secondary"} loading={busy === "sign-in"} disabled={busy !== null} onClick={() => void run("sign-in")} className="h-10 w-full">
        {busy !== "sign-in" && <MicrosoftMark />}
        {t.signInMicrosoft}
      </Button>
      {signUp && (
        <>
          <div className="flex items-center gap-3 text-xs text-muted-foreground">
            <span className="h-px flex-1 bg-border" aria-hidden />
            {t.signUpOr}
            <span className="h-px flex-1 bg-border" aria-hidden />
          </div>
          <Button variant="secondary" loading={busy === "sign-up"} disabled={busy !== null} onClick={() => void run("sign-up")} className="h-10 w-full">
            <UserPlus aria-hidden />
            {t.signUp}
          </Button>
        </>
      )}
      <p className="text-xs text-muted-foreground">{signUp ? t.signInContinuesSignUp : t.signInContinues}</p>
    </div>
  );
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
              <p className="mt-1.5 text-[13px] leading-5 text-muted-foreground">{config?.sign_up ? t.signInHelpSignUp : t.signInHelp}</p>
            </div>
            {config === null ? (
              <div className="h-10 animate-pulse rounded-md bg-neutral-soft" />
            ) : config.entra ? (
              <EntraButtons clientId={config.entra.client_id} authority={config.entra.authority} signUp={!!config.sign_up} onError={setError} />
            ) : (
              <Notice>{t.signInEntraMissing}</Notice>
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
