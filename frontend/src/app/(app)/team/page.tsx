"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogOut, MailPlus, RefreshCw, Trash2, UserMinus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Alert, Badge, Button, Card, Field, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDate } from "@/lib/format";
import type { Invitation, Role, TeamMember } from "@/lib/types";

const ROLE_HELP: Record<Role, string> = {
  owner: "Everything, including managing owners",
  admin: "Manage data, connections, reports, alerts and members",
  member: "Ask questions, use the dashboard",
};

function InviteForm() {
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"member" | "admin">("member");
  const invite = useMutation({
    mutationFn: () => api<Invitation>("/team/invitations", { json: { email: email.trim(), role } }),
    onSuccess: () => {
      setEmail("");
      queryClient.invalidateQueries({ queryKey: ["invitations"] });
    },
  });

  return (
    <Card className="mb-6">
      <h2 className="font-medium">Invite people</h2>
      <p className="mt-1 mb-4 text-sm text-text-secondary">
        They get an email with a link (valid 7 days) to join with an existing account or create one.
      </p>
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          invite.mutate();
        }}
      >
        <div className="min-w-64 flex-1">
          <Field label="Email" type="email" placeholder="colleague@company.com" value={email}
            onChange={(e) => setEmail(e.target.value)} required />
        </div>
        <label className="block space-y-1.5">
          <span className="block text-sm font-medium">Role</span>
          <select value={role} onChange={(e) => setRole(e.target.value as "member" | "admin")}
            className="w-40 rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent">
            <option value="member">Member</option>
            <option value="admin">Admin</option>
          </select>
        </label>
        <Button type="submit" loading={invite.isPending} disabled={!email.trim()}>
          {!invite.isPending && <MailPlus className="size-4" aria-hidden />} Send invitation
        </Button>
      </form>
      {invite.isError && <div className="mt-3"><Alert>{invite.error.message}</Alert></div>}
      {invite.isSuccess && <p className="mt-3 text-sm text-success">Invitation sent to {invite.data.email}.</p>}
    </Card>
  );
}

function Invitations() {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["invitations"] });
  const invitations = useQuery({ queryKey: ["invitations"], queryFn: () => api<Invitation[]>("/team/invitations") });
  const resend = useMutation({
    mutationFn: (id: string) => api(`/team/invitations/${id}/resend`, { method: "POST" }),
    onSuccess: refresh,
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api(`/team/invitations/${id}`, { method: "DELETE" }),
    onSuccess: refresh,
  });
  if (!invitations.data?.length) return null;

  return (
    <div className="mt-8">
      <h2 className="mb-3 font-medium">Pending invitations</h2>
      <div className="overflow-x-auto rounded-xl border border-border bg-surface">
        <table className="w-full text-sm">
          <tbody>
            {invitations.data.map((i) => (
              <tr key={i.id} className="border-t border-border first:border-t-0">
                <td className="px-4 py-3">
                  <p className="font-medium">{i.email}</p>
                  <p className="text-xs text-text-muted">
                    Invited {i.invited_by ? `by ${i.invited_by} ` : ""}{formatDate(i.sent_at)}
                  </p>
                </td>
                <td className="px-4 py-3 capitalize">{i.role}</td>
                <td className="px-4 py-3">
                  {i.expired ? <Badge tone="warning">Expired</Badge> : <span className="text-xs text-text-muted">Expires {formatDate(i.expires_at)}</span>}
                </td>
                <td className="px-4 py-3 text-right whitespace-nowrap">
                  <Button variant="ghost" title="Send a new link" aria-label={`Resend invitation to ${i.email}`}
                    loading={resend.isPending && resend.variables === i.id} onClick={() => resend.mutate(i.id)}>
                    <RefreshCw className="size-4" aria-hidden />
                  </Button>
                  <Button variant="ghost" title="Revoke" aria-label={`Revoke invitation to ${i.email}`}
                    loading={revoke.isPending && revoke.variables === i.id}
                    onClick={() => confirm(`Revoke the invitation to ${i.email}? The link will stop working.`) && revoke.mutate(i.id)}>
                    <Trash2 className="size-4" aria-hidden />
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {(resend.error ?? revoke.error) && <p className="mt-2 text-sm text-danger">{(resend.error ?? revoke.error)?.message}</p>}
      {resend.isSuccess && <p className="mt-2 text-sm text-success">A new link was sent; the old one no longer works.</p>}
    </div>
  );
}

export default function TeamPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { currentOrg, me, switchOrg } = useAuth();
  const myRole = currentOrg?.role;
  const canManage = myRole === "owner" || myRole === "admin";
  const members = useQuery({ queryKey: ["team"], queryFn: () => api<TeamMember[]>("/team/members") });

  const changeRole = useMutation({
    mutationFn: ({ id, role }: { id: string; role: Role }) => api(`/team/members/${id}`, { method: "PATCH", json: { role } }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["team"] });
      queryClient.invalidateQueries({ queryKey: ["me"] }); // my own role may have changed
    },
  });
  const remove = useMutation({
    mutationFn: (m: TeamMember) => api(`/team/members/${m.id}`, { method: "DELETE" }),
    onSuccess: (_, m) => {
      if (m.is_you) {
        // Left the organization: continue in another one, if any.
        const other = me?.organizations.find((o) => o.id !== currentOrg?.id);
        queryClient.invalidateQueries({ queryKey: ["me"] });
        if (other) switchOrg(other.id);
        router.replace("/ask");
      } else {
        queryClient.invalidateQueries({ queryKey: ["team"] });
      }
    },
  });

  /** Mirrors the backend rules so the page only offers what is allowed. */
  const canEdit = (m: TeamMember) => canManage && (myRole === "owner" || m.role !== "owner");
  const roleOptions: Role[] = myRole === "owner" ? ["owner", "admin", "member"] : ["admin", "member"];

  return (
    <>
      <PageHeader title="Team" description={`People in ${currentOrg?.name ?? "your organization"} and what they can do.`} />
      {canManage && <InviteForm />}

      {members.isLoading && <Spinner label="Loading team…" />}
      {members.error && <Alert>{members.error.message}</Alert>}
      {(changeRole.error ?? remove.error) && (
        <div className="mb-3"><Alert>{(changeRole.error ?? remove.error)?.message}</Alert></div>
      )}

      {members.data && (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-sm">
            <thead className="bg-background text-left text-text-secondary">
              <tr>
                <th scope="col" className="px-4 py-2.5 font-medium">Name</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Role</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Joined</th>
                <th scope="col" className="px-4 py-2.5"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {members.data.map((m) => (
                <tr key={m.id} className="border-t border-border">
                  <td className="px-4 py-3">
                    <p className="font-medium">{m.full_name}{m.is_you && <span className="ml-1.5 text-xs text-text-muted">(you)</span>}</p>
                    <p className="text-xs text-text-muted">{m.email}</p>
                  </td>
                  <td className="px-4 py-3">
                    {canEdit(m) ? (
                      <select
                        aria-label={`Role of ${m.full_name}`}
                        value={m.role}
                        disabled={changeRole.isPending}
                        onChange={(e) => changeRole.mutate({ id: m.id, role: e.target.value as Role })}
                        className="rounded-lg border border-border bg-surface px-2 py-1 text-sm capitalize outline-none focus:border-accent"
                      >
                        {[...new Set([...roleOptions, m.role])].map((r) => <option key={r} value={r}>{r}</option>)}
                      </select>
                    ) : (
                      <span className="capitalize">{m.role}</span>
                    )}
                    <p className="mt-0.5 text-xs text-text-muted">{ROLE_HELP[m.role]}</p>
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap text-text-secondary">{formatDate(m.joined_at)}</td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    {m.is_you ? (
                      <Button variant="ghost" loading={remove.isPending && remove.variables?.id === m.id}
                        onClick={() => confirm(`Leave ${currentOrg?.name}? You'll lose access to its data.`) && remove.mutate(m)}>
                        <LogOut className="size-4" aria-hidden /> Leave
                      </Button>
                    ) : canEdit(m) ? (
                      <Button variant="ghost" aria-label={`Remove ${m.full_name}`} title="Remove from organization"
                        loading={remove.isPending && remove.variables?.id === m.id}
                        onClick={() => confirm(`Remove ${m.full_name} from ${currentOrg?.name}? They lose access immediately.`) && remove.mutate(m)}>
                        <UserMinus className="size-4" aria-hidden />
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {canManage && <Invitations />}
    </>
  );
}
