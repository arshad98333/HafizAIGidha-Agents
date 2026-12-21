import { Dialog as D } from "@base-ui/react/dialog";
import { ClipboardCheck, FileStack, FlaskConical, Languages, LogOut, Menu, MessageSquareText, Monitor, Moon, Sun, Users, X } from "lucide-react";
import type { ReactNode } from "react";
import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { type ThemeChoice, useTheme } from "@/lib/theme";
import { cn } from "@/lib/utils";
import { Avatar } from "./common";

export type NavItem = { to: string; label: string; icon: ReactNode; permission: string };

export function useNav(): NavItem[] {
  const { t } = useI18n();
  const { can } = useSession();
  return [
    { to: "/ask", label: t.navAsk, icon: <MessageSquareText />, permission: "ask" },
    { to: "/cases", label: t.navCases, icon: <FileStack />, permission: "case:own" },
    { to: "/review", label: t.navReview, icon: <ClipboardCheck />, permission: "case:approve" },
    { to: "/simulator", label: t.navSimulator, icon: <FlaskConical />, permission: "simulate" },
    { to: "/users", label: t.navUsers, icon: <Users />, permission: "users:admin" },
  ].filter((n) => can(n.permission));
}

export function Brand() {
  const { t } = useI18n();
  return (
    <div className="flex items-center gap-2.5">
      <svg viewBox="0 0 32 32" className="size-7 shrink-0" aria-hidden>
        <rect width="32" height="32" rx="7" fill="var(--primary)" />
        <path d="M16 6v20M9 10l14 12M23 10L9 22" stroke="var(--primary-foreground)" strokeWidth="2.4" strokeLinecap="round" />
      </svg>
      <div className="min-w-0 leading-tight">
        <div className="truncate text-sm font-semibold text-foreground">{t.product}</div>
        <div className="truncate text-xs text-muted-foreground">{t.productSub}</div>
      </div>
    </div>
  );
}

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const items = useNav();
  return (
    <nav className="flex flex-col gap-0.5" aria-label="Main">
      {items.map((n) => (
        <NavLink
          key={n.to}
          to={n.to}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex h-9 items-center gap-2.5 rounded-md px-2.5 text-sm transition-colors duration-150 [&_svg]:size-4 [&_svg]:shrink-0",
              isActive
                ? "bg-panel font-medium text-foreground shadow-[inset_0_0_0_1px_var(--border)] [&_svg]:text-primary"
                : "text-muted-foreground hover:bg-neutral-soft hover:text-foreground",
            )
          }
        >
          {n.icon}
          <span className="truncate">{n.label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

function Preferences() {
  const { t, lang, setLang } = useI18n();
  const { choice, setChoice } = useTheme();
  const themes: { value: ThemeChoice; label: string; icon: ReactNode }[] = [
    { value: "system", label: t.themeSystem, icon: <Monitor /> },
    { value: "light", label: t.themeLight, icon: <Sun /> },
    { value: "dark", label: t.themeDark, icon: <Moon /> },
  ];
  return (
    <div className="flex items-center justify-between gap-2">
      <button
        type="button"
        onClick={() => setLang(lang === "en" ? "ar" : "en")}
        lang={lang === "en" ? "ar" : "en"}
        className="inline-flex h-8 items-center gap-2 rounded-md px-2 text-[13px] text-muted-foreground transition-colors hover:bg-neutral-soft hover:text-foreground [&_svg]:size-4"
        aria-label={`${t.language}: ${t.switchLanguage}`}
      >
        <Languages aria-hidden />
        {t.switchLanguage}
      </button>
      <div role="radiogroup" aria-label={t.theme} className="flex items-center rounded-md border border-border bg-panel p-0.5">
        {themes.map((th) => (
          <button
            key={th.value}
            type="button"
            role="radio"
            aria-checked={choice === th.value}
            aria-label={th.label}
            title={th.label}
            onClick={() => setChoice(th.value)}
            className={cn(
              "inline-flex size-7 items-center justify-center rounded-[5px] transition-colors [&_svg]:size-3.5",
              choice === th.value ? "bg-neutral-soft text-foreground" : "text-subtle-foreground hover:text-foreground",
            )}
          >
            {th.icon}
          </button>
        ))}
      </div>
    </div>
  );
}

function Account() {
  const { t, role } = useI18n();
  const { me, signOut } = useSession();
  if (!me) return null;
  return (
    <div className="flex items-center gap-2.5">
      <Avatar name={me.name} email={me.email} picture={me.picture} size={32} />
      <div className="min-w-0 flex-1 leading-tight">
        <div dir={me.name ? "auto" : "ltr"} className="truncate text-[13px] font-medium text-foreground rtl:text-right">
          {me.name || me.email}
        </div>
        <div className="truncate text-xs text-muted-foreground">{me.roles.map(role).join(", ") || t.noRoles}</div>
      </div>
      <button
        type="button"
        onClick={() => void signOut()}
        aria-label={t.signOut}
        title={t.signOut}
        className="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-subtle-foreground transition-colors hover:bg-neutral-soft hover:text-foreground"
      >
        <LogOut className="size-4 rtl:-scale-x-100" aria-hidden />
      </button>
    </div>
  );
}

function SidebarBody({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <div className="flex h-full flex-col">
      <div className="flex h-14 shrink-0 items-center border-b border-border px-4">
        <Brand />
      </div>
      <div className="flex-1 overflow-y-auto p-3">
        <NavList onNavigate={onNavigate} />
      </div>
      <div className="flex shrink-0 flex-col gap-3 border-t border-border p-3">
        <Preferences />
        <Account />
      </div>
    </div>
  );
}

export function AppShell() {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const location = useLocation();
  return (
    <div className="flex min-h-dvh">
      <aside className="fixed inset-y-0 start-0 z-30 hidden w-[248px] border-e border-border bg-sidebar lg:block">
        <SidebarBody />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col lg:ps-[248px]">
        <div className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b border-border bg-sidebar px-4 lg:hidden">
          <D.Root open={open} onOpenChange={setOpen}>
            <D.Trigger
              aria-label={t.navMenu}
              className="inline-flex size-9 items-center justify-center rounded-md border border-border bg-panel text-foreground"
            >
              <Menu className="size-4" aria-hidden />
            </D.Trigger>
            <D.Portal>
              <D.Backdrop className="fixed inset-0 z-40 bg-overlay transition-opacity duration-150 data-ending-style:opacity-0 data-starting-style:opacity-0" />
              <D.Popup className="fixed inset-y-0 start-0 z-50 w-[280px] max-w-[85vw] border-e border-border bg-sidebar outline-none transition-opacity duration-150 data-ending-style:opacity-0 data-starting-style:opacity-0">
                <D.Title className="sr-only">{t.navMenu}</D.Title>
                <D.Close
                  aria-label={t.navClose}
                  className="absolute end-3 top-3 z-10 inline-flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-neutral-soft"
                >
                  <X className="size-4" aria-hidden />
                </D.Close>
                <SidebarBody onNavigate={() => setOpen(false)} />
              </D.Popup>
            </D.Portal>
          </D.Root>
          <Brand />
        </div>
        <main key={location.pathname.split("/")[1]} className="flex min-w-0 flex-1 flex-col">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
