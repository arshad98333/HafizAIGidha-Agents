import type { ReactNode } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router";
import { Toaster } from "sonner";
import { AppShell, Brand, useNav } from "@/components/AppShell";
import { PageHeader } from "@/components/common";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useTheme } from "@/lib/theme";
import { Ask } from "@/pages/Ask";
import { CaseDetail } from "@/pages/CaseDetail";
import { CaseNew, Cases } from "@/pages/Cases";
import { Review } from "@/pages/Review";
import { NoAccess, SignIn } from "@/pages/SignIn";
import { Simulator } from "@/pages/Simulator";
import { Users } from "@/pages/Users";

function Guard({ permission, children }: { permission: string; children: ReactNode }) {
  const { can } = useSession();
  const { t } = useI18n();
  if (can(permission)) return <>{children}</>;
  return (
    <>
      <PageHeader title={t.forbidden} />
      <p className="p-6 text-[13px] text-muted-foreground">
        <Link to="/" className="text-primary hover:underline">
          {t.back}
        </Link>
      </p>
    </>
  );
}

function Home() {
  const nav = useNav();
  return <Navigate to={nav[0]?.to ?? "/ask"} replace />;
}

function NotFound() {
  const { t } = useI18n();
  return (
    <>
      <PageHeader title={t.notFound} />
      <p className="p-6 text-[13px]">
        <Link to="/" className="text-primary hover:underline">
          {t.back}
        </Link>
      </p>
    </>
  );
}

function Routed() {
  const { status, me } = useSession();
  if (status === "loading")
    return (
      <div className="flex min-h-dvh items-center justify-center" aria-busy="true">
        <div className="opacity-60">
          <Brand />
        </div>
      </div>
    );
  if (status === "signed-out" || !me) return <SignIn />;
  if (me.permissions.length === 0) return <NoAccess />;
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<Home />} />
        <Route path="ask" element={<Guard permission="ask"><Ask /></Guard>} />
        <Route path="cases" element={<Guard permission="case:own"><Cases /></Guard>} />
        <Route path="cases/new" element={<Guard permission="case:own"><CaseNew /></Guard>} />
        <Route path="cases/:id" element={<Guard permission="case:own"><CaseDetail /></Guard>} />
        <Route path="review" element={<Guard permission="case:approve"><Review /></Guard>} />
        <Route path="simulator" element={<Guard permission="simulate"><Simulator /></Guard>} />
        <Route path="users" element={<Guard permission="users:admin"><Users /></Guard>} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}

export function App() {
  const { dir } = useI18n();
  const { resolved } = useTheme();
  return (
    <BrowserRouter basename="/app">
      <Routed />
      <Toaster
        theme={resolved}
        dir={dir}
        position={dir === "rtl" ? "bottom-left" : "bottom-right"}
        toastOptions={{
          classNames: {
            toast: "!rounded-lg !border !border-border !bg-panel !text-foreground !shadow-popover !font-sans",
            description: "!text-muted-foreground",
          },
        }}
      />
    </BrowserRouter>
  );
}
