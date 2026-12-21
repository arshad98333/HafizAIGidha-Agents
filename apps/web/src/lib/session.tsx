import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { type AuthConfig, api, type Me, setUnauthorizedHandler } from "./api";

type Session = {
  status: "loading" | "signed-out" | "signed-in";
  me: Me | null;
  config: AuthConfig | null;
  can: (permission: string) => boolean;
  setMe: (me: Me) => void;
  signOut: () => Promise<void>;
  refresh: () => Promise<void>;
};

const SessionContext = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [me, setMeState] = useState<Me | null>(null);
  const [config, setConfig] = useState<AuthConfig | null>(null);
  const [status, setStatus] = useState<Session["status"]>("loading");

  const refresh = useCallback(async () => {
    try {
      const m = await api.me();
      setMeState(m);
      setStatus("signed-in");
    } catch {
      setMeState(null);
      setStatus("signed-out");
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setMeState(null);
      setStatus("signed-out");
    });
    api.authConfig().then(setConfig, () => setConfig({ google_client_id: null, dev_sign_in: false }));
    void refresh();
  }, [refresh]);

  const value = useMemo<Session>(
    () => ({
      status,
      me,
      config,
      can: (p) => !!me?.permissions.includes(p),
      setMe: (m) => {
        setMeState(m);
        setStatus("signed-in");
      },
      signOut: async () => {
        try {
          await api.signOut();
        } finally {
          window.google?.accounts.id.disableAutoSelect();
          setMeState(null);
          setStatus("signed-out");
        }
      },
      refresh,
    }),
    [status, me, config, refresh],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession() {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession outside SessionProvider");
  return ctx;
}

// Google Identity Services (loaded on the sign-in page only)
declare global {
  interface Window {
    google?: {
      accounts: {
        id: {
          initialize: (opts: Record<string, unknown>) => void;
          renderButton: (el: HTMLElement, opts: Record<string, unknown>) => void;
          disableAutoSelect: () => void;
          cancel: () => void;
        };
      };
    };
  }
}
