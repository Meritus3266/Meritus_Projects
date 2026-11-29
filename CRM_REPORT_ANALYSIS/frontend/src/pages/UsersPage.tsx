import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '../auth/AuthProvider';
import { api, ApiError } from '../lib/api';
import { formatDay, roleLabel } from '../lib/format';
import { useUsers } from '../lib/queries';
import type { Role, UserOut, UserUpdated, UserWithPassword } from '../lib/types';
import { ConfirmButton, Field, Menu, Notice, PageHead } from '../components/ui';

interface Credential {
  kind: 'created' | 'reset';
  user: UserOut;
  password: string;
}

function CredentialCard({ credential, onDone }: { credential: Credential; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(credential.password);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }
  return (
    <section className="credential" aria-live="polite">
      <p>
        <strong>{credential.user.full_name}</strong>
        <span className="muted">
          {' '}
          {credential.kind === 'reset' ? 'must change this at next sign in. ' : ''}Shown once.
        </span>
      </p>
      <div className="secret">
        <code>{credential.password}</code>
        <button type="button" className="btn btn-quiet btn-small" onClick={() => void copy()}>
          {copied ? 'Copied' : 'Copy'}
        </button>
        <button type="button" className="btn btn-primary btn-small" onClick={onDone}>
          Done
        </button>
      </div>
    </section>
  );
}

export function UsersPage() {
  const { profile } = useAuth();
  const queryClient = useQueryClient();
  const users = useUsers();

  const [adding, setAdding] = useState(false);
  const [credential, setCredential] = useState<Credential | null>(null);
  const [note, setNote] = useState<{ ok: boolean; text: string } | null>(null);
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('agent');
  const [problem, setProblem] = useState<string | null>(null);

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['users'] });

  const create = useMutation<UserWithPassword, ApiError, { full_name: string; email: string; role: Role }>({
    mutationFn: (body) => api.createUser(body),
    onSuccess: (result) => {
      setCredential({ kind: 'created', user: result.user, password: result.temporary_password });
      setFullName('');
      setEmail('');
      setRole('agent');
      setAdding(false);
      setNote(null);
      refresh();
    },
  });

  const update = useMutation<UserUpdated, ApiError, { id: string; body: { role?: Role; status?: 'active' | 'disabled' } }>({
    mutationFn: ({ id, body }) => api.updateUser(id, body),
    onSuccess: (result) => {
      setNote(result.warnings.length ? { ok: true, text: result.warnings.join(' ') } : null);
      refresh();
    },
    onError: (error) => setNote({ ok: false, text: error.message }),
  });

  const reset = useMutation<UserWithPassword, ApiError, string>({
    mutationFn: (id) => api.resetPassword(id),
    onSuccess: (result) => {
      setCredential({ kind: 'reset', user: result.user, password: result.temporary_password });
      setNote(null);
      refresh();
    },
    onError: (error) => setNote({ ok: false, text: error.message }),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!fullName.trim()) return setProblem('Enter a name.');
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) return setProblem('Enter a valid email.');
    setProblem(null);
    create.mutate({ full_name: fullName.trim(), email: email.trim(), role });
  }

  const busy = update.isPending || reset.isPending;

  return (
    <>
      <PageHead title="Users">
        <button type="button" className="btn btn-quiet btn-small" onClick={() => setAdding((v) => !v)} aria-expanded={adding}>
          {adding ? 'Cancel' : 'Add user'}
        </button>
      </PageHead>

      {credential && <CredentialCard credential={credential} onDone={() => setCredential(null)} />}

      {adding && (
        <form className="inline-form" onSubmit={submit} noValidate>
          <Field label="Name" htmlFor="u-name">
            <input id="u-name" value={fullName} maxLength={100} onChange={(e) => setFullName(e.target.value)} autoFocus />
          </Field>
          <Field label="Email" htmlFor="u-email">
            <input id="u-email" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Field label="Role" htmlFor="u-role">
            <select id="u-role" value={role} onChange={(e) => setRole(e.target.value as Role)}>
              <option value="agent">Agent</option>
              <option value="supervisor">Supervisor</option>
            </select>
          </Field>
          <button className="btn btn-primary" disabled={create.isPending}>
            {create.isPending ? 'Creating' : 'Create'}
          </button>
        </form>
      )}
      {(problem ?? create.error?.message) && <Notice kind="error">{problem ?? create.error?.message}</Notice>}
      {note && <Notice kind={note.ok ? 'success' : 'error'}>{note.text}</Notice>}
      {users.error && <Notice kind="error">{users.error.message}</Notice>}

      {users.isPending ? (
        <p className="muted">Loading</p>
      ) : (
        <table className="users">
          <thead>
            <tr>
              <th>Name</th>
              <th>Role</th>
              <th>Added</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {users.data?.map((u) => {
              const isMe = u.id === profile?.id;
              return (
                <tr key={u.id} className={u.status === 'disabled' ? 'is-off' : ''}>
                  <td>
                    <div>
                      {u.full_name}
                      {u.status === 'disabled' && <span className="tag">Disabled</span>}
                      {u.status === 'invited' && <span className="tag">Not signed in</span>}
                    </div>
                    <div className="muted">{u.email}</div>
                  </td>
                  <td>{roleLabel(u.role)}</td>
                  <td>{formatDay(u.created_at)}</td>
                  <td className="end">
                    {!isMe && (
                      <Menu label={`Actions for ${u.full_name}`}>
                        {(close) => (
                          <>
                            <ConfirmButton menu disabled={busy} label={u.role === 'agent' ? 'Make supervisor' : 'Make agent'} confirmLabel="Confirm" onConfirm={() => { close(); update.mutate({ id: u.id, body: { role: u.role === 'agent' ? 'supervisor' : 'agent' } }); }} />
                            <ConfirmButton menu disabled={busy} label={u.status === 'disabled' ? 'Enable' : 'Disable'} confirmLabel="Confirm" onConfirm={() => { close(); update.mutate({ id: u.id, body: { status: u.status === 'disabled' ? 'active' : 'disabled' } }); }} />
                            <ConfirmButton menu disabled={busy} label="Reset password" confirmLabel="Confirm" onConfirm={() => { close(); reset.mutate(u.id); }} />
                          </>
                        )}
                      </Menu>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </>
  );
}
