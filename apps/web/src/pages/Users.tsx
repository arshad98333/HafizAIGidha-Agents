import { Lock, UserPlus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Avatar, EmptyState, ErrorState, Notice, PageHeader, SkeletonRows } from "@/components/common";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/choice";
import { Dialog } from "@/components/ui/dialog";
import { Field, Input } from "@/components/ui/field";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { type Account, api, type ApiError, type RoleInfo } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { useAsync } from "./Cases";

// Most to least privileged, as an administrator scans them.
const ROLE_ORDER = ["Admin", "QA.Senior", "QA.Officer", "Importer", "Trainer", "Corpus.Admin", "Platform.Engineer"];

function RolePicker({ roles, value, onChange, locked }: { roles: RoleInfo[]; value: string[]; onChange: (r: string[]) => void; locked?: string[] }) {
  const { role, roleDesc } = useI18n();
  const sorted = [...roles].sort((a, b) => ROLE_ORDER.indexOf(a.id) - ROLE_ORDER.indexOf(b.id));
  return (
    <div className="flex flex-col divide-y divide-border rounded-md border border-border px-3">
      {sorted.map((r) => (
        <Checkbox
          key={r.id}
          checked={value.includes(r.id)}
          disabled={locked?.includes(r.id)}
          onCheckedChange={(on) => onChange(on ? [...value, r.id] : value.filter((x) => x !== r.id))}
          label={role(r.id)}
          description={roleDesc(r.id)}
        />
      ))}
    </div>
  );
}

function EditDialog({ account, roles, onClose, onSaved }: { account: Account; roles: RoleInfo[]; onClose: () => void; onSaved: () => void }) {
  const { t } = useI18n();
  const { me } = useSession();
  const [value, setValue] = useState<string[]>(account.roles);
  const [disabled, setDisabled] = useState(account.disabled);
  const [busy, setBusy] = useState(false);
  const self = me?.email === account.email;
  const locked = account.config_admin || (self && account.roles.includes("Admin")) ? ["Admin"] : [];

  const save = async () => {
    setBusy(true);
    try {
      await api.updateUser(account.email, { roles: value, ...(disabled !== account.disabled ? { disabled } : {}) });
      toast.success(t.actionDone);
      onSaved();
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
      title={t.editUser}
      description={<span className="ltr-island">{account.email}</span>}
      closeLabel={t.cancel}
      footer={
        <>
          <Button onClick={onClose}>{t.cancel}</Button>
          <Button variant="primary" loading={busy} onClick={() => void save()}>
            {busy ? t.saving : t.save}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {account.config_admin && <Notice>{t.configAdmin}</Notice>}
        <div>
          <p className="mb-1.5 text-[13px] font-medium text-foreground">{t.roles}</p>
          <RolePicker roles={roles} value={value} onChange={setValue} locked={locked} />
        </div>
        {!account.config_admin && !self && (
          <div className="rounded-md border border-border px-3">
            <Checkbox checked={disabled} onCheckedChange={setDisabled} label={t.disableAccount} description={t.disableHelp} />
          </div>
        )}
      </div>
    </Dialog>
  );
}

function InviteDialog({ roles, onClose, onSaved }: { roles: RoleInfo[]; onClose: () => void; onSaved: () => void }) {
  const { t } = useI18n();
  const [email, setEmail] = useState("");
  const [value, setValue] = useState<string[]>(["QA.Officer"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.invite(email.trim(), value);
      toast.success(t.actionDone);
      onSaved();
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open
      onOpenChange={(o) => !o && onClose()}
      title={t.inviteTitle}
      description={t.inviteBody}
      closeLabel={t.cancel}
      footer={
        <>
          <Button onClick={onClose}>{t.cancel}</Button>
          <Button variant="primary" loading={busy} disabled={!email.includes("@")} onClick={() => void save()}>
            {t.inviteSend}
          </Button>
        </>
      }
    >
      <form
        className="flex flex-col gap-4"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <Field id="inv-email" label={t.email} error={error}>
          <Input id="inv-email" type="email" autoFocus required value={email} onChange={(e) => setEmail(e.target.value)} className="ltr-island text-start" />
        </Field>
        <div>
          <p className="mb-1.5 text-[13px] font-medium text-foreground">{t.roles}</p>
          <RolePicker roles={roles} value={value} onChange={setValue} />
        </div>
      </form>
    </Dialog>
  );
}

export function Users() {
  const { t, role, formatDate } = useI18n();
  const users = useAsync(api.users);
  const roles = useAsync(api.roles);
  const [editing, setEditing] = useState<Account | null>(null);
  const [inviting, setInviting] = useState(false);
  const saved = () => {
    setEditing(null);
    setInviting(false);
    users.reload();
  };

  return (
    <>
      <PageHeader
        title={t.usersTitle}
        meta={users.data && <span className="text-[13px] text-muted-foreground">{t.usersCount(users.data.length)}</span>}
        actions={
          <Button variant="primary" size="sm" onClick={() => setInviting(true)} disabled={!roles.data}>
            <UserPlus aria-hidden />
            {t.usersInvite}
          </Button>
        }
      />
      <div className="p-6">
        <div className="rounded-lg border border-border bg-panel">
          {users.loading ? (
            <SkeletonRows rows={4} />
          ) : users.error ? (
            <ErrorState error={users.error} onRetry={users.reload} />
          ) : !users.data?.length ? (
            <EmptyState title={t.none} />
          ) : (
            <Table>
              <thead>
                <tr>
                  <Th className="md:w-[40%]">{t.user}</Th>
                  <Th>{t.roles}</Th>
                  <Th className="hidden lg:table-cell">{t.lastSignIn}</Th>
                  <Th className="hidden md:table-cell">{t.status}</Th>
                  <Th>
                    <span className="sr-only">{t.edit}</span>
                  </Th>
                </tr>
              </thead>
              <tbody>
                {users.data.map((u) => (
                  <Tr key={u.email}>
                    <Td className="py-2.5">
                      <div className="flex min-w-0 items-center gap-3">
                        <Avatar name={u.name} email={u.email} picture={u.picture} size={30} />
                        <div className="min-w-0 leading-tight">
                          <div className="truncate text-sm font-medium text-foreground">{u.name || u.email.split("@")[0]}</div>
                          <div dir="ltr" className="truncate text-xs text-muted-foreground rtl:text-right">
                            {u.email}
                          </div>
                        </div>
                      </div>
                    </Td>
                    <Td>
                      <div className="flex flex-wrap gap-1">
                        {u.roles.length ? (
                          u.roles.map((r) => (
                            <Badge key={r} tone={r === "Admin" ? "primary" : "neutral"}>
                              {r === "Admin" && u.config_admin && <Lock aria-hidden />}
                              {role(r)}
                            </Badge>
                          ))
                        ) : (
                          <span className="text-[13px] text-subtle-foreground">{t.noRoles}</span>
                        )}
                      </div>
                    </Td>
                    <Td className="hidden text-[13px] whitespace-nowrap text-muted-foreground lg:table-cell">{u.last_login_at ? formatDate(u.last_login_at) : t.never}</Td>
                    <Td className="hidden md:table-cell">
                      {u.disabled ? (
                        <Badge tone="danger">{t.disabled}</Badge>
                      ) : u.last_login_at ? (
                        <Badge tone="success">{t.active}</Badge>
                      ) : (
                        <Badge>{t.invited}</Badge>
                      )}
                    </Td>
                    <Td className="text-end">
                      <Button size="sm" variant="ghost" onClick={() => setEditing(u)} disabled={!roles.data}>
                        {t.edit}
                      </Button>
                    </Td>
                  </Tr>
                ))}
              </tbody>
            </Table>
          )}
        </div>
      </div>
      {editing && roles.data && <EditDialog account={editing} roles={roles.data} onClose={() => setEditing(null)} onSaved={saved} />}
      {inviting && roles.data && <InviteDialog roles={roles.data} onClose={() => setInviting(false)} onSaved={saved} />}
    </>
  );
}
